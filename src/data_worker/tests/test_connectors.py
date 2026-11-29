"""Uji unit konektor sumber sekunder TI-SE-02 dengan respons rekaman (tanpa jaringan).

Setiap sumber diuji untuk respons valid, respons kosong, format berubah,
timeout, dan data duplikat (acceptance criteria #2). Respons rekaman ada di
``tests/fixtures/sources``; granule HDF5 dibuat sintetis karena ukurannya
puluhan MB.
"""

from __future__ import annotations

import datetime as dt
import io
import json
import logging
import pathlib
import re

import numpy as np
import pandas as pd
import pytest
import requests

from connectors import geoscf, landsat, open_meteo, sentinel5p, stac, viirs
from connectors.http import FormatError, HttpClient, Policy, RangeFile, SourceError, safe_url

FIX = pathlib.Path(__file__).resolve().parent / "fixtures" / "sources"
UTC = dt.timezone.utc


def fixture_text(name: str) -> str:
    return (FIX / name).read_text(encoding="utf-8")


def fixture_json(name: str):
    return json.loads(fixture_text(name))


class FakeResponse:
    def __init__(self, status=200, body=b"", headers=None, url="https://example.invalid/"):
        self.status_code = status
        self.content = body if isinstance(body, bytes) else body.encode()
        self.headers = headers or {}
        self.url = url

    @property
    def text(self):
        return self.content.decode()

    def json(self):
        return json.loads(self.content)

    def iter_content(self, size):
        for i in range(0, len(self.content), size):
            yield self.content[i:i + size]

    def close(self):
        pass


class FakeSession:
    """``requests.Session`` tiruan: rute (metode, potongan URL) → respons, galat, urutan, atau fungsi."""

    def __init__(self, routes):
        self.routes = routes
        self.headers = {}
        self.calls = []

    def request(self, method, url, **kwargs):
        self.calls.append((method, url, kwargs))
        for m, part, answer in self.routes:
            if m == method and part in url:
                if isinstance(answer, list):
                    answer = answer.pop(0) if len(answer) > 1 else answer[0]
                if callable(answer) and not isinstance(answer, FakeResponse):
                    answer = answer(url, kwargs)
                if isinstance(answer, BaseException):
                    raise answer
                if answer.url == "https://example.invalid/":
                    answer.url = url
                return answer
        return FakeResponse(404, b"tidak ada rute")


def client(routes, source="uji", policy=Policy(timeout_s=1, tries=3, backoff_s=0)):
    return HttpClient(source, policy, session=FakeSession(routes), sleep=lambda s: None)


# HTTP: coba ulang, timeout, gagal permanen -------------------------------------
def test_gagal_sementara_lalu_berhasil_dihitung_sebagai_coba_ulang(caplog):
    c = client([("GET", "/a", [FakeResponse(503), FakeResponse(200, b"ok")])])
    with caplog.at_level(logging.INFO):
        assert c.get("https://x.test/a").text == "ok"
    assert c.counts() == {"requests": 1, "retried_requests": 1, "failed_requests": 0}
    assert "gagal pada percobaan 1/3" in caplog.text and "berhasil pada percobaan 2" in caplog.text


def test_timeout_permanen_menjadi_source_error_dan_tercatat(caplog):
    c = client([("GET", "/a", requests.Timeout("lambat"))])
    with caplog.at_level(logging.WARNING), pytest.raises(SourceError, match="Timeout"):
        c.get("https://x.test/a?token=RAHASIA")
    assert c.counts()["failed_requests"] == 1 and len(c.session.calls) == 3
    assert "tetap gagal" in caplog.text
    assert "RAHASIA" not in caplog.text, "query (token) tidak boleh masuk log"


def test_http_404_tidak_dicoba_ulang():
    c = client([("GET", "/a", FakeResponse(404))])
    with pytest.raises(SourceError, match="HTTP 404"):
        c.get("https://x.test/a")
    assert len(c.session.calls) == 1


def test_http_429_mematuhi_retry_after():
    waits = []
    c = HttpClient("uji", Policy(timeout_s=1, tries=2, backoff_s=0), sleep=waits.append,
                   session=FakeSession([("GET", "/a", [FakeResponse(429, headers={"Retry-After": "7"}),
                                                       FakeResponse(200, b"ok")])]))
    assert c.get("https://x.test/a").text == "ok"
    assert waits == [7.0]


def test_header_kredensial_tidak_dikirim_ke_url_hasil_pengalihan():
    session = FakeSession([("GET", "laads", FakeResponse(206, headers={"Content-Range": "bytes 0-0/10"},
                                                        url="https://bucket.s3.test/f.h5?X-Amz=sig")),
                           ("GET", "bucket", FakeResponse(206, b"0123456789"))])
    c = HttpClient("viirs", Policy(1, 1), session=session, headers={"Authorization": "Bearer t"})
    remote = RangeFile(c, "https://laads.test/f.h5", block_size=10)
    assert remote.read(4) == b"0123"
    assert "Authorization" in session.calls[0][2]["headers"]
    assert "Authorization" not in session.calls[1][2]["headers"]


def test_safe_url_membuang_query():
    assert safe_url("https://a.test/p/f.nc?st=1&sig=abc") == "https://a.test/p/f.nc"


# Open-Meteo -------------------------------------------------------------------
def test_open_meteo_respons_valid():
    frame, quality = open_meteo.parse(fixture_json("open_meteo_forecast.json"))
    assert len(frame) == 96 and frame.time_utc.is_monotonic_increasing
    assert str(frame.time_utc.dt.tz) == "UTC" and frame.time_utc.dt.minute.eq(0).all()
    assert quality["duplicate_hours"] == 0 and frame[open_meteo.WEATHER].notna().all().all()


def test_open_meteo_respons_kosong():
    payload = fixture_json("open_meteo_forecast.json")
    payload["hourly"] = {k: [] for k in payload["hourly"]}
    frame, quality = open_meteo.parse(payload)
    assert frame.empty and quality["hours"] == 0


@pytest.mark.parametrize("change, message", [
    (lambda p: p["hourly"].pop("boundary_layer_height"), "variabel hilang"),
    (lambda p: p["hourly_units"].update(wind_speed_10m="m/s"), "satuan berubah"),
    (lambda p: p.update(utc_offset_seconds=25200), "bukan UTC"),
    (lambda p: p["hourly"]["precipitation"].pop(), "panjang larik"),
    (lambda p: p.pop("hourly"), "tanpa objek"),
])
def test_open_meteo_format_berubah(change, message):
    payload = fixture_json("open_meteo_forecast.json")
    change(payload)
    with pytest.raises(FormatError, match=message):
        open_meteo.parse(payload)


def test_open_meteo_jam_ganda_dan_nilai_di_luar_rentang():
    payload = fixture_json("open_meteo_forecast.json")
    hourly = payload["hourly"]
    for key in hourly:
        hourly[key].append(hourly[key][-1])          # jam terakhir terkirim dua kali
    hourly["relative_humidity_2m"][0] = 140.0
    hourly["temperature_2m"][1] = None
    frame, quality = open_meteo.parse(payload)
    assert len(frame) == 96 and quality["duplicate_hours"] == 1
    assert np.isnan(frame.relative_humidity_2m.iloc[0]) and frame.relative_humidity_2m_qc.iloc[0]
    assert quality["out_of_range"] == {"relative_humidity_2m": 1}
    assert np.isnan(frame.temperature_2m.iloc[1]) and quality["missing"]["temperature_2m"] == 1


def test_open_meteo_timeout_dicoba_tiga_kali():
    c = client([("GET", "open-meteo", requests.Timeout())], source="open_meteo", policy=open_meteo.POLICY)
    c.sleep = lambda s: None
    with pytest.raises(SourceError):
        open_meteo.fetch(c)
    assert len(c.session.calls) == 3 and c.session.calls[0][2]["timeout"] == 30


# GEOS-CF ----------------------------------------------------------------------
ANA_HOURS = list(pd.date_range("2026-09-30 20:00", periods=3, freq="h", tz="UTC"))
ANA_FIRST_INDEX = 10139     # indeks ANA_HOURS[0] pada kueri rekaman (geoscf_ana_meta.json)


def _ana_subset_text(i0, i1):
    """Rekaman subset ana yang dipotong ke indeks [i0, i1], seperti jawaban server untuk kueri itu."""
    lo, hi = i0 - ANA_FIRST_INDEX, i1 - ANA_FIRST_INDEX + 1
    assert 0 <= lo < hi <= len(ANA_HOURS), (i0, i1)
    lines, out = fixture_text("geoscf_ana_subset.ascii").split("\n"), []
    for k, line in enumerate(lines):
        if line.startswith("["):
            hour, rest = line[1:].split("]", 1)
            if lo <= int(hour) < hi:
                out.append(f"[{int(hour) - lo}]{rest}")
            continue
        if k and lines[k - 1].startswith("time, ["):
            line = ", ".join(line.split(", ")[lo:hi])
        out.append(line.replace("[3][1][3][3]", f"[{hi - lo}][1][3][3]").replace("time, [3]", f"time, [{hi - lo}]"))
    return "\n".join(out)


def _ana_subset(url, kwargs):
    i0, i1 = map(int, re.search(r"time\[(\d+):(\d+)\]", url).groups())
    return FakeResponse(200, _ana_subset_text(i0, i1))


def _ana_published():
    meta = fixture_json("geoscf_ana_meta.json")
    return {pd.Timestamp(k): geoscf._http_time(v) for k, v in meta["last_modified"].items()}


def test_geoscf_ana_subset_valid():
    frame, quality = geoscf.parse_ana(fixture_text("geoscf_ana_subset.ascii"), _ana_published(), ANA_HOURS[0])
    assert len(frame) == 27 and set(frame.cell_id) == set(range(9))
    assert list(frame.time_window_start.unique()) == ANA_HOURS
    assert frame.available_at_utc.notna().all() and (frame.latency_hours > 6).all()
    np.testing.assert_allclose(frame.no2_ugm3, frame.no2_ppb * np.float32(geoscf.UGM3_PER_PPB), rtol=1e-6)
    assert quality["duplicate_rows"] == 0 and quality["time_mismatch_hours"] == 0


def test_geoscf_ana_waktu_ascii_rusak_mengikuti_sumbu_das():
    """27 November 2026: indeks pertama agregasi kadang terbaca 10807.3958 (tahun 30, bulan dan jam
    benar) alih-alih 2025; jam setiap nilai tetap mengikuti sumbu DAS, dan ketidaksesuaiannya
    hanya dihitung."""
    text = fixture_text("geoscf_ana_subset.ascii").replace("739890.8541666666, 739890.8958333334",
                                                           "10807.395833333334, 739890.8958333334")
    expected, _ = geoscf.parse_ana(fixture_text("geoscf_ana_subset.ascii"), _ana_published(), ANA_HOURS[0])
    frame, quality = geoscf.parse_ana(text, _ana_published(), ANA_HOURS[0])
    pd.testing.assert_frame_equal(frame, expected)
    assert quality["time_mismatch_hours"] == 1


def _ana_time_changed(*numbers):
    return fixture_text("geoscf_ana_subset.ascii").replace(
        "739890.8541666666, 739890.8958333334, 739890.9375", ", ".join(numbers))


def test_geoscf_ana_waktu_rusak_pada_jam_yang_tidak_disimpan_tidak_dihitung():
    published = _ana_published()
    published.pop(ANA_HOURS[1])
    _, quality = geoscf.parse_ana(_ana_time_changed("739890.8541666666", "10807.395833333334", "739890.9375"),
                                  published, ANA_HOURS[0])
    assert quality["time_mismatch_hours"] == 0


@pytest.mark.parametrize("offset_h", [1, -1, 24])
def test_geoscf_ana_larik_time_bergeser_seragam_ditolak(offset_h):
    """Seluruh angka time selisih N jam dari sumbu DAS: DAS dan subset tidak sepadan, jadi nilai
    akan tersimpan pada jam yang salah."""
    numbers = [repr(days + offset_h / 24) for days in (739890.8541666666, 739890.8958333334, 739890.9375)]
    with pytest.raises(FormatError, match="larik time bergeser"):
        geoscf.parse_ana(_ana_time_changed(*numbers), _ana_published(), ANA_HOURS[0])


def test_geoscf_fetch_ana_das_bergeser_dari_subset_ditolak():
    """DAS yang dibaca menyatakan awal agregasi satu jam lebih lambat daripada sumbu yang dipakai
    server untuk subset (mis. DAS lama dari cache): indeks yang diminta jatuh satu jam lebih awal,
    dan server menjawab angka time jam-jam itu."""
    routes = _ana_routes()
    das = fixture_text("geoscf_ana.das").replace('"09:30z04aug2025"', '"10:30z04aug2025"')
    earlier = [repr(days - 1 / 24) for days in (739890.8541666666, 739890.8958333334, 739890.9375)]
    routes[1:] = [("GET", ".das", FakeResponse(200, das)),
                  ("GET", "pm25_rh35", FakeResponse(200, _ana_time_changed(*earlier)))]
    with pytest.raises(FormatError, match="larik time bergeser"):
        geoscf.fetch_ana(client(routes), dt.datetime(2026, 10, 1, 5, 15, tzinfo=UTC), stored=set())


def test_geoscf_ana_satu_jam_dengan_tahun_kurang_satu_diterima():
    """Fetch ana satu jam (keadaan biasa tiap siklus) dengan tahun salah tepat satu: kesalahan server,
    bukan pergeseran sumbu; nilai tetap tersimpan pada jam sumbu DAS."""
    clean = _ana_subset_text(ANA_FIRST_INDEX, ANA_FIRST_INDEX)
    year_minus_one = 739890.8541666666 - 365                       # 2025-09-30 20:30Z
    assert geoscf.fcst_script._grads_time([year_minus_one])[0] == pd.Timestamp("2025-09-30 20:30", tz="UTC")
    text = clean.replace("time, [1]\n739890.8541666666", f"time, [1]\n{year_minus_one!r}")
    assert text != clean
    expected, _ = geoscf.parse_ana(clean, _ana_published(), ANA_HOURS[0])
    frame, quality = geoscf.parse_ana(text, _ana_published(), ANA_HOURS[0])
    pd.testing.assert_frame_equal(frame, expected)
    assert len(frame) == 9 and quality["time_mismatch_hours"] == 1


def test_geoscf_ana_start_kebalikan_ana_index():
    first = pd.Timestamp("2025-08-04 09:30", tz="UTC")
    assert geoscf.ana_start(first, ANA_FIRST_INDEX) == ANA_HOURS[0]
    assert geoscf.ana_start(first, geoscf.ana_index(first, ANA_HOURS[2])) == ANA_HOURS[2]


def test_geoscf_ana_hanya_jam_yang_sudah_terbit():
    published = _ana_published()
    published.pop(ANA_HOURS[-1])
    frame, _ = geoscf.parse_ana(fixture_text("geoscf_ana_subset.ascii"), published, ANA_HOURS[0])
    assert ANA_HOURS[-1] not in set(frame.time_window_start) and len(frame) == 18


def test_geoscf_ana_format_berubah():
    text = fixture_text("geoscf_ana_subset.ascii").replace("lat, [3]", "latitude, [3]")
    with pytest.raises(FormatError):
        geoscf.parse_ana(text, _ana_published(), ANA_HOURS[0])


def test_geoscf_ana_kandidat_melewati_jam_tersimpan():
    now = dt.datetime(2026, 10, 27, 5, 15, tzinfo=UTC)
    stored = {pd.Timestamp("2026-10-26 20:00", tz="UTC")}
    pending = geoscf.ana_candidates(now, stored)
    assert pending[-1] == pd.Timestamp("2026-10-26 22:00", tz="UTC")   # latensi minimum 6 jam
    assert stored.isdisjoint(pending) and len(pending) == geoscf.ANA_LOOKBACK_HOURS - 1


def _ana_routes(head_status=200, opendap_hours=None):
    """Rekaman ana; ``opendap_hours`` memendekkan sumbu agregasi OPeNDAP (agregasi tertinggal)."""
    meta = fixture_json("geoscf_ana_meta.json")
    das = fixture_text("geoscf_ana.das")
    if opendap_hours is not None:
        das = das.replace('grads_size "11496"', f'grads_size "{opendap_hours}"')
    by_name = {geoscf.ana_file_url(pd.Timestamp(k)).rsplit("/", 1)[1]: v for k, v in meta["last_modified"].items()}

    def head(url, kwargs):
        name = url.rsplit("/", 1)[1]
        if name in by_name:
            return FakeResponse(head_status, headers={"Last-Modified": by_name[name]})
        return FakeResponse(404)
    return [("HEAD", "datashare", head),
            ("GET", ".das", FakeResponse(200, das)),
            ("GET", "pm25_rh35", _ana_subset)]


def test_geoscf_fetch_ana_dari_rekaman():
    now = dt.datetime(2026, 10, 1, 5, 15, tzinfo=UTC)
    frame, info = geoscf.fetch_ana(client(_ana_routes()), now, stored=set())
    assert info["published_hours"] == 3 and len(frame) == 27


def test_geoscf_fetch_ana_tanpa_jam_baru_tidak_meminta_subset():
    c = client(_ana_routes())
    now = dt.datetime(2026, 10, 1, 5, 15, tzinfo=UTC)
    frame, info = geoscf.fetch_ana(c, now, stored=set(ANA_HOURS))
    assert frame.empty and info["published_hours"] == 0
    assert not any("pm25_rh35" in url for _, url, _ in c.session.calls)


def test_geoscf_ana_sumbu_dari_das():
    first, length = geoscf.ana_axis(client(_ana_routes()))
    assert (first, length) == (pd.Timestamp("2025-08-04 09:30", tz="UTC"), 11496)
    assert geoscf.ana_index(first, ANA_HOURS[0]) == ANA_FIRST_INDEX


def test_geoscf_rekaman_subset_ana_dipotong_sesuai_kueri():
    frame, quality = geoscf.parse_ana(_ana_subset_text(ANA_FIRST_INDEX + 1, ANA_FIRST_INDEX + 2), _ana_published(),
                                      ANA_HOURS[1])
    full, _ = geoscf.parse_ana(fixture_text("geoscf_ana_subset.ascii"), _ana_published(), ANA_HOURS[0])
    pd.testing.assert_frame_equal(frame, full[full.time_window_start >= ANA_HOURS[1]].reset_index(drop=True))
    assert quality["time_mismatch_hours"] == 0


@pytest.mark.parametrize("change", [('"09:30z04aug2025"', '"09:00z04aug2025"'),
                                    ('grads_step "60mn"', 'grads_step "180mn"'),
                                    ('String grads_mapping "linear";\n        String grads_size "11496"',
                                     'String grads_mapping "levels";\n        String grads_size "11496"')],
                         ids=["bukan_menit_30", "bukan_per_jam", "tidak_linear"])
def test_geoscf_ana_sumbu_das_berubah_ditolak(change):
    das = fixture_text("geoscf_ana.das")
    assert change[0] in das
    with pytest.raises(FormatError, match="geoscf_ana: sumbu waktu DAS"):
        geoscf.ana_axis(client([("GET", ".das", FakeResponse(200, das.replace(*change)))]))


def _ana_axis_index(hour):
    first, _ = geoscf.ana_axis(client(_ana_routes()))
    return geoscf.ana_index(first, hour)


def test_geoscf_fetch_ana_jam_di_luar_agregasi_ditunda():
    # Berkas jam terakhir sudah ada di datashare, tetapi agregasi OPeNDAP belum memuatnya.
    c = client(_ana_routes(opendap_hours=_ana_axis_index(ANA_HOURS[-1])))
    frame, info = geoscf.fetch_ana(c, dt.datetime(2026, 10, 1, 5, 15, tzinfo=UTC), stored=set())
    assert set(frame.time_window_start) == set(ANA_HOURS[:-1]) and len(frame) == 18
    assert info["published_hours"] == 2 and info["waiting_hours"] == 1
    subset = [url for _, url, _ in c.session.calls if "pm25_rh35" in url]
    last = _ana_axis_index(ANA_HOURS[-2])
    assert len(subset) == 1 and f"[{last - 1}:{last}]" in subset[0]


def test_geoscf_fetch_ana_seluruh_jam_di_luar_agregasi_tanpa_subset():
    c = client(_ana_routes(opendap_hours=_ana_axis_index(ANA_HOURS[0])))
    frame, info = geoscf.fetch_ana(c, dt.datetime(2026, 10, 1, 5, 15, tzinfo=UTC), stored=set())
    assert frame.empty and info["published_hours"] == 0 and info["waiting_hours"] == 3
    assert not any("pm25_rh35" in url for _, url, _ in c.session.calls)


def test_geoscf_fetch_ana_jam_menunggu_dekat_batas_jendela_diperingatkan():
    # 3 Oktober 20.15Z: jendela pemeriksaan mulai 30 September 14.00Z, jadi jam 20.00–22.00Z
    # keluar dari jendela dalam kurang dari 12 jam.
    c = client(_ana_routes(opendap_hours=_ana_axis_index(ANA_HOURS[0])))
    frame, info = geoscf.fetch_ana(c, dt.datetime(2026, 10, 3, 20, 15, tzinfo=UTC), stored=set())
    assert frame.empty and info["waiting_hours"] == 3
    assert info["expiring_hours"] == [f"{h:%Y-%m-%dT%H:%MZ}" for h in ANA_HOURS]
    _, later = geoscf.fetch_ana(client(_ana_routes(opendap_hours=_ana_axis_index(ANA_HOURS[0]))),
                                dt.datetime(2026, 10, 1, 5, 15, tzinfo=UTC), stored=set())
    assert "expiring_hours" not in later


def test_geoscf_timeout_portal_menjadi_source_error():
    c = client([("HEAD", "datashare", requests.Timeout())], policy=geoscf.POLICY)
    c.sleep = lambda s: None
    with pytest.raises(SourceError):
        geoscf.fetch_ana(c, dt.datetime(2026, 10, 1, 5, 15, tzinfo=UTC), stored=set())


def test_geoscf_fcst_run_dari_rekaman():
    heads = fixture_json("geoscf_fcst_meta.json")
    init = pd.Timestamp("2026-09-30 09:00", tz="UTC")
    times = geoscf.fcst_script.run_times(init)
    first, last = (geoscf.fcst_script._lead_url(init, t).rsplit("/", 1)[1] for t in (times[0], times[-1]))
    c = _fcst_client(fixture_text("geoscf_fcst_20260930_09z.ascii"), init)
    frame, quality = geoscf.fetch_fcst(c, init)
    assert len(frame) == 1080 and quality["pm25_missing"] == 0 and quality["time_mismatch_leads"] == []
    assert frame.lead_hours.min() == 0 and frame.lead_hours.max() == 119
    assert (frame.available_at_utc == geoscf._http_time(heads["last"])).all()
    reference = pd.read_parquet(pathlib.Path(__file__).resolve().parents[1]
                                / "dataset_processed/geos-cf/geoscf_fcst_cell_hourly.parquet",
                                filters=[("init_utc", "==", init)])
    np.testing.assert_array_equal(frame.pm25_ugm3.to_numpy(), reference.pm25_ugm3.to_numpy())


def _fcst_client(texts, init, das=None):
    """Rekaman run fcst; ``texts`` satu respons ASCII atau daftar respons untuk permintaan berturut-turut."""
    heads = fixture_json("geoscf_fcst_meta.json")
    times = geoscf.fcst_script.run_times(init)
    first, last = (geoscf.fcst_script._lead_url(init, t).rsplit("/", 1)[1] for t in (times[0], times[-1]))
    texts = [texts] if isinstance(texts, str) else texts
    das = fixture_text("geoscf_fcst_20260930_09z.das") if das is None else das
    return client([("GET", ".das", FakeResponse(200, das)),
                   ("GET", "ascii?pm25_rh35", [FakeResponse(200, t) for t in texts]),
                   ("HEAD", first, FakeResponse(200, headers={"Last-Modified": heads["first"]})),
                   ("HEAD", last, FakeResponse(200, headers={"Last-Modified": heads["last"]}))])


def _fcst_time_changed(changes):
    """Rekaman run 2026-09-30 09z dengan angka lead tertentu pada larik ``time`` ASCII diganti.

    ``changes`` memetakan lead ke angka pengganti, atau ke fungsi dari angka asli.
    """
    text = fixture_text("geoscf_fcst_20260930_09z.ascii")
    start = text.index("time, [120]\n") + len("time, [120]\n")
    end = text.index("\n", start)
    numbers = text[start:end].split(", ")
    for lead, change in changes.items():
        numbers[lead] = repr(change(float(numbers[lead]))) if callable(change) else change
    return text[:start] + ", ".join(numbers) + text[end:]


RUSAK_20261101 = {67: "2133.1875", 86: lambda days: days - 20 / 1440, 109: lambda days: days - 29 / 1440}
#: Run 2026-11-26 09z (permintaan 27 November 2026): tujuh angka time salah, termasuk lead 1.
RUSAK_20261126 = {1: "737025.4375", 7: lambda days: days + 0.0083, 13: "3616.9375", 18: lambda days: days + 84.4,
                  23: "10922.3542", 24: "330.3958", 32: "7400552998.7292"}
#: Lead pertama dan terakhir salah (kode lama menolak run seperti ini): lead 0 tidak terbaca (tahun 6,
#: NaT) dan lead 119 selisih satu jam.
RUSAK_LEAD_PERTAMA = {0: "2133.1875", 119: lambda days: days + 1 / 24}
#: Dua lead dengan selisih satu jam yang sama, tersebar di antara 118 lead yang selaras.
RUSAK_SATU_JAM_TERSEBAR = {5: lambda days: days + 1 / 24, 50: lambda days: days + 1 / 24}


@pytest.mark.parametrize("changes", [RUSAK_20261101, RUSAK_20261126, RUSAK_LEAD_PERTAMA, RUSAK_SATU_JAM_TERSEBAR],
                         ids=["20261101", "20261126", "lead_pertama_dan_terakhir", "satu_jam_tersebar"])
def test_geoscf_fcst_waktu_ascii_rusak_mengikuti_sumbu_das(changes):
    """Angka time pada subset salah di sisi server (nilai polutannya identik antarpermintaan); jam
    setiap lead mengikuti sumbu DAS, run tersimpan dari satu permintaan, dan lead yang salah dicatat."""
    init = pd.Timestamp("2026-09-30 09:00", tz="UTC")
    c = _fcst_client(_fcst_time_changed(changes), init)
    frame, quality = geoscf.fetch_fcst(c, init)
    expected, _ = geoscf.fetch_fcst(_fcst_client(fixture_text("geoscf_fcst_20260930_09z.ascii"), init), init)
    pd.testing.assert_frame_equal(frame, expected)
    assert quality["time_mismatch_leads"] == sorted(changes)
    assert sum("ascii?pm25_rh35" in url for _, url, _ in c.session.calls) == 1


@pytest.mark.parametrize("changes", [{lead: lambda days: days + 1 / 24 for lead in range(geoscf.fcst_script.LEADS)},
                                     {lead: lambda days: days - 3 / 24 for lead in range(80)}],
                         ids=["seluruh_lead", "sebagian_besar_lead"])
def test_geoscf_fcst_larik_time_bergeser_seragam_ditolak(changes):
    init = pd.Timestamp("2026-09-30 09:00", tz="UTC")
    with pytest.raises(FormatError, match="larik time bergeser"):
        geoscf.fetch_fcst(_fcst_client(_fcst_time_changed(changes), init), init)


@pytest.mark.parametrize(("decoded", "shift_h"), [
    (["2026-11-26 10:30"], 1),                                          # satu posisi, selisih satu jam
    (["2018-11-26 09:30"], None),                                       # satu posisi, tahun salah
    (["2026-11-26 09:42"], None),                                       # satu posisi, menit salah
    ([None], None),                                                     # satu posisi, tidak terbaca
    (["2026-11-26 10:30", "2026-11-26 11:30"], 1),                      # seluruhnya bergeser
    (["2026-11-26 09:30", "2026-11-26 11:30"], None),                   # satu selaras, satu salah
    (["2018-11-26 09:30", "2018-11-26 10:30"], None),                   # tahun salah pada seluruhnya
    (["2025-11-26 09:30"], None),                                       # satu posisi, tahun − 1 (−365 hari)
    (["2027-11-26 09:30"], None),                                       # satu posisi, tahun + 1 (+365 hari)
    (["2025-11-26 09:30", "2025-11-26 10:30"], None),                   # tahun − 1 pada seluruhnya
])
def test_geoscf_axis_shift(decoded, shift_h):
    expected = pd.date_range("2026-11-26 09:30", periods=len(decoded), freq="h", tz="UTC")
    shift = geoscf.fcst_script.axis_shift(pd.DatetimeIndex(decoded, tz="UTC"), expected)
    assert shift == (None if shift_h is None else pd.Timedelta(hours=shift_h))


@pytest.mark.parametrize("change", [('"09:30z30sep2026"', '"10:30z30sep2026"'),   # sumbu bergeser satu jam
                                    ('grads_size "120"', 'grads_size "96"'),        # run tidak lengkap
                                    ('grads_step "60mn"', 'grads_step "3hr"')],
                         ids=["bergeser", "panjang", "langkah"])
def test_geoscf_fcst_sumbu_das_tidak_sesuai_ditolak(change):
    init = pd.Timestamp("2026-09-30 09:00", tz="UTC")
    das = fixture_text("geoscf_fcst_20260930_09z.das")
    assert change[0] in das
    c = _fcst_client(fixture_text("geoscf_fcst_20260930_09z.ascii"), init, das=das.replace(*change))
    with pytest.raises(FormatError, match="waktu run tidak sesuai DAS"):
        geoscf.fetch_fcst(c, init)
    assert not any("ascii?pm25_rh35" in url for _, url, _ in c.session.calls)


def test_geoscf_fcst_das_tanpa_sumbu_waktu_ditolak():
    init = pd.Timestamp("2026-09-30 09:00", tz="UTC")
    das = fixture_text("geoscf_fcst_20260930_09z.das").replace("    time {", "    waktu {")
    with pytest.raises(FormatError, match="blok time tidak ada"):
        geoscf.fetch_fcst(_fcst_client(fixture_text("geoscf_fcst_20260930_09z.ascii"), init, das=das), init)


def test_geoscf_waktu_grads_di_luar_rentang_menjadi_nat():
    decoded = geoscf.fcst_script._grads_time(np.array([739922.3958333334, 2133.1875]))
    assert decoded[0] == pd.Timestamp("2026-11-01 09:30", tz="UTC") and pd.isna(decoded[1])


def test_geoscf_fcst_inits_terbaru_dulu():
    assert geoscf.fcst_inits(dt.datetime(2026, 10, 27, 5, tzinfo=UTC)) == [
        pd.Timestamp("2026-10-26 09:00", tz="UTC"), pd.Timestamp("2026-10-25 09:00", tz="UTC")]


# STAC (Landsat, Sentinel-5P) ---------------------------------------------------
def test_stac_respons_valid_landsat_dan_filter_lc08_lc09():
    page = fixture_json("stac_landsat.json")
    page["features"].append(dict(page["features"][0], id="LE07_L2SP_122064_20260925_02_T1"))
    c = client([("POST", "/search", FakeResponse(200, json.dumps(page)))])
    items = landsat.search(c, dt.datetime(2026, 10, 10, tzinfo=UTC))
    assert items and all(i["id"].startswith(("LC08_", "LC09_")) for i in items)
    assert [i["properties"]["datetime"] for i in items] == sorted(i["properties"]["datetime"] for i in items)
    body = c.session.calls[0][2]["json"]
    assert body["collections"] == ["landsat-c2-l2"] and body["query"] == landsat.QUERY


def test_stac_respons_kosong():
    c = client([("POST", "/search", FakeResponse(200, json.dumps({"features": [], "links": []})))])
    assert sentinel5p.search(c, dt.datetime(2026, 10, 1, tzinfo=UTC)) == []


def test_stac_halaman_berikutnya_diikuti():
    page = fixture_json("stac_sentinel5p.json")
    first = dict(page, features=page["features"][:1],
                 links=[{"rel": "next", "href": "https://stac.test/search?page=2", "method": "GET"}])
    second = dict(page, features=page["features"][1:2], links=[])
    c = client([("POST", "/search", FakeResponse(200, json.dumps(first))),
                ("GET", "page=2", FakeResponse(200, json.dumps(second)))])
    assert len(sentinel5p.search(c, dt.datetime(2026, 10, 1, tzinfo=UTC))) == 2


@pytest.mark.parametrize("body", [b"<html>pemeliharaan</html>", json.dumps({"type": "FeatureCollection"}).encode(),
                                  json.dumps({"features": [{"id": "x", "properties": {}}]}).encode()])
def test_stac_format_berubah(body):
    c = client([("POST", "/search", FakeResponse(200, body))])
    with pytest.raises(FormatError):
        sentinel5p.search(c, dt.datetime(2026, 10, 1, tzinfo=UTC))


def test_token_sas_tanpa_kunci_token():
    c = client([("GET", "/sas/", FakeResponse(200, json.dumps({"msft:expiry": "x"})))])
    with pytest.raises(FormatError):
        stac.sas_token(c, "landsat-c2-l2")


# Sentinel-5P: granule sintetis -------------------------------------------------
def _s5p_granule(lat, lon, qa, no2):
    import h5py

    buffer = io.BytesIO()
    with h5py.File(buffer, "w") as f:
        f.attrs["date_created"] = "2026-09-30T07:47:38Z"
        f.attrs["time_coverage_start"] = "2026-09-30T07:04:07Z"
        f.attrs["time_coverage_end"] = "2026-09-30T07:09:07Z"
        p = f.create_group("PRODUCT")
        shape = (1, *lat.shape)
        p["latitude"], p["longitude"] = lat.reshape(shape), lon.reshape(shape)
        p["qa_value"] = qa.reshape(shape).astype("uint8")
        p["nitrogendioxide_tropospheric_column"] = no2.reshape(shape).astype("float32")
        p["nitrogendioxide_tropospheric_column_precision"] = np.full(shape, 1e-6, "float32")
        p["time_utc"] = np.array([[f"2026-09-30T07:04:{10 + i:02d}.000000Z".encode() for i in range(lat.shape[0])]])
    buffer.seek(0)
    return h5py.File(buffer, "r")


def test_sentinel5p_qa_dan_median_per_sel():
    lat = np.array([[-6.20, -6.201], [-6.202, -7.5]])            # satu piksel di luar bbox
    lon = np.array([[106.80, 106.801], [106.802, 106.8]])
    qa = np.array([[100, 50], [80, 100]])                         # 50 < 0,75 gagal QA
    no2 = np.array([[1e-4, 9e-4], [3e-4, 5e-4]])
    pixels, record = sentinel5p.read_granule(_s5p_granule(lat, lon, qa, no2), "S5P_UJI")
    assert len(pixels) == 3 and record["valid_pixels"] == 2
    obs = sentinel5p.observations(pixels)
    assert len(obs) == 1 and obs.n_valid_pixels.iloc[0] == 2 and obs.available.iloc[0]
    assert obs.no2_mol_m2.iloc[0] == pytest.approx(np.median([1e-4, 3e-4]), rel=1e-6)


def test_sentinel5p_lintasan_di_luar_bbox_kosong():
    lat = np.full((2, 2), -8.0)
    pixels, record = sentinel5p.read_granule(_s5p_granule(lat, np.full((2, 2), 110.0), np.full((2, 2), 100),
                                                          np.full((2, 2), 1e-4)), "S5P_JAUH")
    assert pixels.empty and record["source_pixels"] == 0 and sentinel5p.observations(pixels).empty


def test_sentinel5p_nilai_isian_menjadi_kosong():
    lat, lon = np.array([[-6.2]]), np.array([[106.8]])
    pixels, _ = sentinel5p.read_granule(_s5p_granule(lat, lon, np.array([[100]]), np.array([[9.96921e36]])), "S")
    obs = sentinel5p.observations(pixels)
    assert not obs.available.iloc[0] and np.isnan(obs.no2_mol_m2.iloc[0])


def test_sentinel5p_format_berubah():
    import h5py

    buffer = io.BytesIO()
    with h5py.File(buffer, "w") as f:
        f.create_group("PRODUCT")["lat"] = np.zeros((1, 1, 1))
    buffer.seek(0)
    with pytest.raises(FormatError, match="tidak memuat"):
        sentinel5p.read_granule(h5py.File(buffer, "r"), "S5P_RUSAK")


# VIIRS -------------------------------------------------------------------------
def test_viirs_cmr_valid_hanya_tile_h28v09():
    payload = fixture_json("cmr_viirs.json")
    c = client([("GET", "cmr.earthdata", FakeResponse(200, json.dumps(payload)))])
    granules = viirs.search(c, dt.datetime(2026, 9, 21, tzinfo=UTC), days=3)
    assert granules and all(".h28v09." in g["id"] for g in granules)
    assert all(g["href"].startswith(viirs.LAADS_PREFIX) for g in granules)
    assert granules == sorted(granules, key=lambda g: (g["observation_date"], g["produced_at"]))


def test_viirs_cmr_kosong_dan_format_berubah():
    c = client([("GET", "cmr.earthdata", FakeResponse(200, json.dumps({"feed": {"entry": []}})))])
    assert viirs.search(c, dt.datetime(2026, 9, 21, tzinfo=UTC)) == []
    c = client([("GET", "cmr.earthdata", FakeResponse(200, json.dumps({"items": []})))])
    with pytest.raises(FormatError):
        viirs.search(c, dt.datetime(2026, 9, 21, tzinfo=UTC))


def test_viirs_token_ditolak_menjadi_source_error():
    c = client([("GET", "laads", FakeResponse(401))])
    with pytest.raises(SourceError, match="HTTP 401"):
        c.download("https://data.laadsdaac.earthdatacloud.nasa.gov/x.h5", 1 << 20)


def _viirs_granule(shift_lat=0.0):
    import h5py

    rows, cols = np.arange(2400), np.arange(2400)
    buffer = io.BytesIO()
    with h5py.File(buffer, "w") as f:
        g = f.create_group(viirs.GROUP)
        g["lat"] = 0 - rows * viirs.CELL_DEG + shift_lat           # tile h28v09: tepi utara 0°, barat 100° BT
        g["lon"] = 100 + cols * viirs.CELL_DEG
        g["DNB_BRDF-Corrected_NTL"] = np.full((2400, 2400), 12.5, "float32")
        g["Gap_Filled_DNB_BRDF-Corrected_NTL"] = np.full((2400, 2400), 11.0, "float32")
        g["Mandatory_Quality_Flag"] = np.zeros((2400, 2400), "uint8")
        cloud = np.full((2400, 2400), (3 << 4), "uint16")          # malam, mutu tinggi, pasti cerah
        cloud[1441, 1585] |= 1 << 9                                # sirus pada sel pertama
        g["QF_Cloud_Mask"] = cloud
        g["Snow_Flag"] = np.zeros((2400, 2400), "uint8")
        g["Latest_High_Quality_Retrieval"] = np.full((2400, 2400), 255, "uint8")
        g["DNB_Lunar_Irradiance"] = np.full((2400, 2400), 65535, "uint16")
    buffer.seek(0)
    return h5py.File(buffer, "r")


def test_viirs_granule_qa_dan_sel_data_latih():
    layers, record = viirs.read_granule(_viirs_granule(), "VNP46A2.A2026263.h28v09.002.2026273184043.h5")
    assert record["cells"] == 9216 and record["valid_cells"] == 9215
    assert np.isnan(layers["ntl"][0]) and layers["ntl"][1] == np.float32(12.5)
    assert np.isnan(layers["lunar_irradiance"]).all() and np.isnan(layers["latest_high_quality_age_days"]).all()
    frame = viirs.daily_frame(layers, record)
    training = pd.read_parquet(pathlib.Path(__file__).resolve().parents[1] / "dataset_processed/viirs/daily.parquet",
                               columns=["viirs_cell_id"], filters=[("observation_date_utc", "==",
                                                                    pd.Timestamp("2026-09-20", tz="UTC"))])
    assert set(frame.viirs_cell_id) == set(training.viirs_cell_id)
    assert record["produced_at"] == pd.Timestamp("2026-09-30T18:40:43Z")


def test_viirs_koordinat_berubah_ditolak():
    with pytest.raises(FormatError, match="koordinat"):
        viirs.read_granule(_viirs_granule(shift_lat=0.5), "VNP46A2.A2026263.h28v09.002.2026273184043.h5")


def test_viirs_nama_granule_tidak_dikenal():
    with pytest.raises(FormatError):
        viirs.parse_name("VNP46A1.A2026263.h28v09.002.x.h5")


# Landsat ----------------------------------------------------------------------
def test_landsat_ambang_fraksi_valid():
    arrays = {f: np.full((445, 445), 0.3) for f in landsat.FEATURES}
    arrays.update({f + "_fraction": np.full((445, 445), 0.6) for f in landsat.FEATURES})
    arrays["ndbi_fraction"][0, 0] = 0.49
    layers, valid = landsat.cell_layers(arrays, np.array([0, 1]), np.array([0, 0]))
    assert np.isnan(layers["ndbi"][0]) and layers["ndbi"][1] == np.float32(0.3)
    assert valid == {"ndvi": 2, "ndbi": 1, "lst_c": 2}
    assert layers["ndbi_valid_fraction"][0] == np.float32(0.49)


def test_landsat_item_tanpa_aset_mtl_format_berubah():
    item = fixture_json("stac_landsat.json")["features"][0]
    item["assets"].pop("mtl.json")
    with pytest.raises(FormatError, match="mtl.json"):
        landsat.produced_at(client([]), item, "token")


# Respons Range pendek dan URL bertanda tangan pada galat (tinjauan PR #63) ------
def _range_file(blocks):
    """RangeFile 100 byte; ``blocks`` memetakan header Range → isi respons 206."""
    def answer(url, kwargs):
        return FakeResponse(206, blocks.get(kwargs["headers"]["Range"], b"x"), headers={"Content-Range": "bytes 0-0/100"})
    return RangeFile(HttpClient("uji", Policy(1, 1), session=FakeSession([("GET", "f.nc", answer)])),
                     "https://a.test/f.nc", block_size=50)


def _within(seconds, fn):
    """Jalankan ``fn`` di thread daemon; gagal (tanpa menggantung pytest) bila melewati ``seconds``."""
    import threading

    outcome = {}

    def run():
        try:
            outcome["value"] = fn()
        except BaseException as exc:  # noqa: BLE001 - diteruskan ke thread uji
            outcome["error"] = exc

    worker = threading.Thread(target=run, daemon=True)
    worker.start()
    worker.join(seconds)
    if worker.is_alive():
        pytest.fail(f"tidak selesai dalam {seconds} detik (berputar tanpa maju)")
    if "error" in outcome:
        raise outcome["error"]
    return outcome.get("value")


@pytest.mark.parametrize("body", [b"", b"0123456789"], ids=["kosong", "pendek"])
def test_respons_range_pendek_menjadi_source_error_bukan_putaran_tanpa_akhir(body):
    remote = _range_file({"bytes=0-49": body})

    def read():
        with pytest.raises(SourceError, match="respons Range 0-49"):
            remote.read(10)
        return remote.error
    assert isinstance(_within(5, read), SourceError)


def test_respons_range_lengkap_tetap_terbaca():
    remote = _range_file({"bytes=0-49": bytes(range(50)), "bytes=50-99": bytes(range(50, 100))})
    remote.seek(45)
    assert _within(5, lambda: remote.read(10)) == bytes(range(45, 55))


def test_scrub_membuang_query_url():
    from connectors.http import scrub

    text = "'/vsicurl/https://pc.test/x.tif?st=2026&sig=RAHASIA' not recognized; lihat http://b.test/q?k=1"
    assert "RAHASIA" not in scrub(text) and "k=1" not in scrub(text)
    assert "https://pc.test/x.tif" in scrub(text) and scrub("tanpa url") == "tanpa url"


def test_log_gdal_lewat_rasterio_tanpa_token_sas(caplog):
    import connectors  # noqa: F401 - memasang filter logger pustaka

    with caplog.at_level(logging.INFO):
        logging.getLogger("rasterio._env").info(
            "GDAL signalled an error: msg=\"`/vsicurl/https://pc.test/x.tif?st=2026&sig=RAHASIA' not recognized\"")
    assert "RAHASIA" not in caplog.text and "https://pc.test/x.tif" in caplog.text
