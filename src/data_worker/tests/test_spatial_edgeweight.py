"""Uji estimasi grid sampai EdgeWeight (TI-AI-05).

Tabel 5.7: UT-SDM-01 (run_downscale_inference), UT-SDM-06 (estimate_confidence),
UT-SDM-07 (aggregate_grid_to_edges). Tabel 5.10: UT-OPS-01
(read_pollution_weight) dan UT-OPS-02 (write_pollution_weight), dijalankan
terhadap PostgreSQL + PostGIS sungguhan pada skema sementara yang dibuat dari
model SQLAlchemy ``database/models.py`` (Tabel 3.17).
"""

import datetime as dt
import uuid

import numpy as np
import pandas as pd
import pytest

from contracts import BBox, EdgeWeight, TimeWindow
from spatial_model.inference.aggregate import aggregate_grid_to_edges, edge_cell_pieces
from spatial_model.inference.confidence import estimate_confidence, grid_confidence, load_policy, score_from_error
from spatial_model.data.grid import GridSpec, to_grid_xy, to_lonlat
from spatial_model.models.idw import NoGroundTruthError
from spatial_model.inference import load_idw_settings, make_run_id, run_downscale_inference, to_edge_weights

UTC = dt.timezone.utc
WINDOW = TimeWindow.starting_at(dt.datetime(2026, 10, 2, 4, tzinfo=UTC))
# Grid 3 × 1 sel 100 m di Jakarta (EPSG:32748).
X0, Y0 = 700_000.0, 9_310_000.0
SPEC = GridSpec(x0=X0, y0=Y0, nx=3, ny=1, cell_m=100.0)


def _edges(*lines_m):
    """Ruas dari titik-titik dalam meter relatif terhadap (X0, Y0); dikembalikan dalam lon/lat."""
    coords, index = [], []
    for i, line in enumerate(lines_m):
        pts = np.asarray(line, dtype=float)
        lon, lat = to_lonlat(X0 + pts[:, 0], Y0 + pts[:, 1])
        coords.append(np.column_stack([lon, lat]))
        index += [i] * len(pts)
    return np.arange(1, len(lines_m) + 1), np.vstack(coords), np.asarray(index)


def _aggregate(cells, *lines_m):
    grid = pd.DataFrame({"cell_id": np.arange(SPEC.n_cells), **cells})
    pieces, edges = edge_cell_pieces(*_edges(*lines_m), SPEC)
    weights, missing = aggregate_grid_to_edges(grid, pieces, edges)
    return weights.set_index("edge_id"), missing, pieces


# UT-SDM-07 -----------------------------------------------------------------
def test_ut_sdm_07a_ruas_dalam_satu_sel():
    w, _, _ = _aggregate({"pm25_ugm3": [30.0, 0, 0], "no2_ugm3": [50.0, 0, 0]}, [[10, 50], [90, 50]])
    assert w.loc[1, "pm25_ugm3"] == pytest.approx(30.0, abs=1e-6)
    assert w.loc[1, "no2_ugm3"] == pytest.approx(50.0, abs=1e-6)
    assert w.loc[1, "exposure_index"] == pytest.approx(0.5 * (30 / 15 + 50 / 25))


def test_ut_sdm_07b_rata_rata_berbobot_panjang():
    # 60 m di sel bernilai 10, 40 m di sel bernilai 20; ruas bertekuk di sel pertama.
    w, _, pieces = _aggregate({"pm25_ugm3": [10.0, 20.0, 0], "no2_ugm3": [np.nan] * 3},
                              [[40, 50], [70, 50], [140, 50]])
    assert w.loc[1, "pm25_ugm3"] == pytest.approx(14.0, abs=1e-4)
    # Jejak sel sumber: dua potongan 60 m dan 40 m.
    assert sorted(pieces["length_m"].round(3)) == [40.0, 60.0]


def test_ut_sdm_07c_hanya_pm25():
    w, _, _ = _aggregate({"pm25_ugm3": [30.0] * 3, "no2_ugm3": [np.nan] * 3}, [[10, 50], [90, 50]])
    assert np.isnan(w.loc[1, "no2_ugm3"])
    assert w.loc[1, "exposure_index"] == pytest.approx(30.0 / 15)


def test_ut_sdm_07d_hanya_no2():
    w, _, _ = _aggregate({"pm25_ugm3": [np.nan] * 3, "no2_ugm3": [50.0] * 3}, [[10, 50], [90, 50]])
    assert np.isnan(w.loc[1, "pm25_ugm3"])
    assert w.loc[1, "exposure_index"] == pytest.approx(2.0)


def test_ut_sdm_07e_ruas_di_luar_grid_tanpa_estimasi():
    w, missing, _ = _aggregate({"pm25_ugm3": [10.0, 20.0, 30.0], "no2_ugm3": [1.0] * 3},
                               [[500, 500], [600, 500]],          # di luar grid
                               [[0, 0], [300, 100]],              # diagonal melintasi tiga sel
                               [[250, 50], [350, 50]])            # separuh di luar grid
    assert 1 not in w.index and missing["edge_id"].tolist() == [1]
    assert w.loc[2, "pm25_ugm3"] == pytest.approx(20.0, abs=1e-4)
    assert w.loc[2, "n_cells"] == 3
    assert w.loc[3, "pm25_ugm3"] == pytest.approx(30.0, abs=1e-6)


# UT-SDM-06 -----------------------------------------------------------------
SOURCES = {"pm25": ("idw_p2_k8", "idw_p1_all", "idw_stgnn_residual"),
           "no2": ("idw_p2_k8", "idw_xgboost_residual", "lightgbm")}
DEFAULT_IDW = {"power": 2.0, "neighbors": 8}


def test_ut_sdm_06a_rentang_dan_monoton_terhadap_jarak():
    rng = np.random.default_rng(42)
    d = np.sort(rng.uniform(0, 50_000, 2_000))
    for pollutant, sources in SOURCES.items():
        for source in sources:
            c = estimate_confidence(pollutant, source, d)
            assert ((c >= 0) & (c <= 1)).all()
            assert (np.diff(c) <= 1e-12).all()


def test_ut_sdm_06b_confidence_mengikuti_galat_bukan_metode():
    # NO2: IDW galatnya lebih besar daripada XGBoost + IDW corr, jadi skornya lebih rendah.
    d = [2000.0]
    assert estimate_confidence("no2", "idw_p2_k8", d)[0] < estimate_confidence("no2", "idw_xgboost_residual", d)[0]
    # PM2.5: IDW p=1 all tidak dibatasi 0,39; skornya tepat skor galat LOSO-nya (ambang apa pun yang dipilih tim).
    policy = load_policy()
    item = policy["pollutants"]["pm25"]
    rmse = item["sources"]["idw_p1_all"][0]["rmse"]
    expected = score_from_error(rmse / item["mean_observed"], policy["thresholds"])
    assert estimate_confidence("pm25", "idw_p1_all", [500.0])[0] == pytest.approx(float(expected))
    assert estimate_confidence("pm25", "idw_p1_all", [500.0])[0] >= estimate_confidence("pm25", "idw_p2_k8", [500.0])[0]


def test_ut_sdm_06c_batas_kategori_tepat_pada_ambang():
    t = load_policy()["thresholds"]
    s = score_from_error([0.0, t["high_max"], t["low_min"], t["zero_at"], 9.0, np.nan], t)
    assert s == pytest.approx([1.0, 0.7, 0.4, 0.0, 0.0, 0.0])


def test_ut_sdm_06d_tanpa_sensor_nol_dan_sumber_tak_dikenal_terburuk():
    assert estimate_confidence("pm25", "idw_p1_all", [np.nan, np.inf]).tolist() == [0.0, 0.0]
    worst = min(estimate_confidence("no2", s, [1000.0])[0] for s in SOURCES["no2"])
    assert estimate_confidence("no2", "lidar", [1000.0])[0] == pytest.approx(worst)
    with pytest.raises(ValueError):
        estimate_confidence("so2", "idw_p2_k8", [0.0])


def test_ut_sdm_06e_skor_sel_minimum_antarpolutan():
    grid = pd.DataFrame(dict(pm25_ugm3=[10.0, 10.0, np.nan], no2_ugm3=[20.0, np.nan, np.nan],
                             pm25_source="idw_p1_all", no2_source="idw",
                             pm25_nearest_station_m=500.0, no2_nearest_station_m=500.0, nearest_station_m=500.0))
    s = grid_confidence(grid, DEFAULT_IDW)
    assert s["combined"][0] == pytest.approx(min(s["pm25"][0], s["no2"][0]))
    assert s["combined"][1] == pytest.approx(s["pm25"][1])          # NO2 kosong tidak menurunkan skor
    assert s["combined"][2] == 0.0


def test_ut_sdm_06f_fallback_idw_dinilai_dengan_kalibrasi_parameternya():
    grid = pd.DataFrame(dict(pm25_ugm3=[10.0], no2_ugm3=[20.0], pm25_source="idw", no2_source="idw",
                             pm25_nearest_station_m=500.0, no2_nearest_station_m=500.0, nearest_station_m=500.0))
    default = grid_confidence(grid, DEFAULT_IDW)
    assert default["pm25"][0] == pytest.approx(estimate_confidence("pm25", "idw_p2_k8", [500.0])[0])
    # p=1 seluruh stasiun terkalibrasi tersendiri; p=3 k=4 tidak, jadi diperlakukan sebagai sumber tak dikenal.
    p1_all = grid_confidence(grid, {"power": 1.0, "neighbors": 0})
    assert p1_all["pm25"][0] == pytest.approx(estimate_confidence("pm25", "idw_p1_all", [500.0])[0])
    other = grid_confidence(grid, {"power": 3.0, "neighbors": 4})
    for pollutant in ("pm25", "no2"):
        assert other[pollutant][0] == pytest.approx(estimate_confidence(pollutant, "uncalibrated", [500.0])[0])
    assert other["pm25"][0] < default["pm25"][0]


# Fixture inferensi ------------------------------------------------------------
STATIONS = pd.DataFrame({
    "station_id": ["A", "B", "C"],
    "x": [X0 + 50, X0 + 150, X0 + 250],
    "pm25": [10.0, 20.0, 30.0],
    "no2": [25.0, np.nan, 75.0],
})


def _ground_truth():
    lon, lat = to_lonlat(STATIONS["x"], np.full(3, Y0 + 50))
    rows = []
    for i, s in STATIONS.iterrows():
        for p in ("pm25", "no2"):
            if np.isfinite(s[p]):
                rows.append({"station_id": s.station_id, "lon": lon[i], "lat": lat[i], "pollutant": p, "value": s[p]})
    return pd.DataFrame(rows)


EDGE_LINES = ([[10, 50], [90, 50]], [[40, 20], [70, 20], [140, 20]], [[0, 0], [300, 100]], [[500, 500], [600, 500]])


def _run(**kwargs):
    return run_downscale_inference(WINDOW, ground_truth=_ground_truth(), edges=_edges(*EDGE_LINES),
                                   graph_version="g-test", grid_spec=SPEC, **kwargs)


# UT-SDM-01 -----------------------------------------------------------------
def test_ut_sdm_01a_c_tanpa_model_jatuh_ke_idw_dan_runsummary_lengkap(tmp_path):
    summary = _run(artifact_dir=tmp_path)
    settings = load_idw_settings()
    assert summary.status == "complete"
    assert summary.estimation_source == "idw"
    assert summary.model_version.startswith("spatial-")
    assert summary.model_metadata["pm25"]["source"] == "idw_p1_all"     # PM2.5 produksi: IDW p=1 all
    assert summary.model_metadata["pm25"]["model_version"] == "idw-p1-k0"
    assert "fallback_reason" not in summary.model_metadata["pm25"]
    assert summary.model_metadata["no2"]["source"] == "idw"
    assert summary.fallback_reason
    assert summary.coverage_ratio == pytest.approx(3 / 4)          # satu ruas di luar grid
    dist = summary.confidence_distribution
    # NO2 jatuh ke IDW, jadi skor ruas = skor NO2 IDW (lebih rendah daripada PM2.5 IDW p=1 all).
    no2_idw = estimate_confidence("no2", "idw_p2_k8", [0.0])[0]
    assert dist["n"] == 3 and dist["max"] <= no2_idw + 1e-9
    run_dir = tmp_path / summary.run_id
    for name in ("grid_prediction.parquet", "edge_cell_pieces.parquet", "edge_weights.parquet",
                 "ground_truth.parquet", "edges_without_estimate.parquet", "run_manifest.json"):
        assert (run_dir / name).exists()


def test_ut_sdm_01b_run_id_deterministik():
    assert make_run_id(WINDOW, "idw-p2-k8") == make_run_id(WINDOW, "idw-p2-k8")
    assert make_run_id(WINDOW, "idw-p2-k8") != make_run_id(WINDOW, "idw-p1-k8")
    assert _run().run_id == _run().run_id


def test_ut_sdm_08d_tanpa_ground_truth_tidak_ada_keluaran():
    with pytest.raises(NoGroundTruthError):
        run_downscale_inference(WINDOW, ground_truth=_ground_truth().iloc[0:0], edges=_edges(*EDGE_LINES),
                                graph_version="g-test", grid_spec=SPEC)


def test_edge_weight_sesuai_kontrak_tabel_3_3():
    summary_weights = to_edge_weights(
        pd.DataFrame({"edge_id": [7], "pm25_ugm3": [12.5], "no2_ugm3": [np.nan], "exposure_index": [12.5 / 15],
                      "confidence_score": [0.2], "background_source": [None], "estimation_source": ["idw"]}),
        WINDOW)
    w = summary_weights[0]
    assert isinstance(w, EdgeWeight)
    assert w.no2_ugm3 is None and w.time_window_start == WINDOW.start and w.estimation_source == "idw"


# Basis data: UT-OPS-01, UT-OPS-02, kompatibilitas cache --------------------------
@pytest.fixture
def cache_db(pg_dsn):
    """Skema pollution dan osm sementara, dibuat dari model SQLAlchemy Tabel 3.17."""
    import psycopg
    from sqlalchemy import create_engine, text

    from database.models import OsmBase, PollutionBase

    suffix = uuid.uuid4().hex[:10]
    schemas = {"pollution": f"p_{suffix}", "osm": f"o_{suffix}"}
    url = pg_dsn.replace("postgresql://", "postgresql+psycopg2://", 1)
    engine = create_engine(url)
    with engine.begin() as conn:
        conn.execute(text("CREATE EXTENSION IF NOT EXISTS postgis"))
        for s in schemas.values():
            conn.execute(text(f'CREATE SCHEMA "{s}"'))
    mapped = engine.execution_options(schema_translate_map=schemas)
    PollutionBase.metadata.create_all(mapped)
    OsmBase.metadata.create_all(mapped)
    conn = psycopg.connect(pg_dsn, autocommit=True)
    # Ruas uji di osm.road_edge, graf berstatus active.
    edge_ids, coords, index = _edges(*EDGE_LINES)
    with conn.transaction():
        for eid in edge_ids:
            pts = coords[index == eid - 1]
            wkt = "LINESTRING(" + ", ".join(f"{x} {y}" for x, y in pts) + ")"
            conn.execute(f'INSERT INTO "{schemas["osm"]}".road_edge (edge_id, graph_version, u, v, length_m, geom) '
                         "VALUES (%s, 'g-test', 0, 0, 0, ST_GeomFromText(%s, 4326))", (int(eid), wkt))
        conn.execute(f'INSERT INTO "{schemas["osm"]}".graph_version (version, status) VALUES (\'g-test\', \'active\')')
    yield conn, schemas
    conn.close()
    with engine.begin() as c:
        for s in schemas.values():
            c.execute(text(f'DROP SCHEMA IF EXISTS "{s}" CASCADE'))
    engine.dispose()


def _synthetic_weights(n, start_id=1_000_000, value=20.0):
    return pd.DataFrame({
        "edge_id": np.arange(start_id, start_id + n), "pm25_ugm3": value, "no2_ugm3": 40.0,
        "exposure_index": 0.5 * (value / 15 + 40 / 25), "confidence_score": 0.3,
        "background_source": None, "estimation_source": "idw",
    })



def _synthetic_trace(weights, window):
    import hashlib
    from spatial_model.inference.provenance import InferenceTrace
    spec = GridSpec(x0=X0, y0=Y0, nx=len(weights), ny=1)
    x, y = spec.cell_centers()
    grid = weights[["pm25_ugm3", "no2_ugm3", "confidence_score"]].copy().reset_index(drop=True)
    grid["cell_id"], grid["x"], grid["y"] = np.arange(len(grid)), x, y
    grid["pm25_source"] = grid["no2_source"] = "idw"
    pieces = pd.DataFrame(dict(edge_id=weights.edge_id.to_numpy(), cell_id=np.arange(len(grid)), length_m=100.))
    fingerprint = hashlib.sha256(weights.to_json().encode()).hexdigest()
    return InferenceTrace(f"fixture-{window.start.isoformat()}-{fingerprint}", grid, pieces, spec.as_dict(), fingerprint, {}, {})


def _write_cache(conn, weights, window, graph, model, **kwargs):
    from spatial_model.inference.cache import write_pollution_weight
    return write_pollution_weight(conn, weights, window, graph, model,
                                  trace=_synthetic_trace(weights, window), **kwargs)

def test_ut_ops_02a_b_tulis_1000_baris_dan_ulang_tanpa_duplikat(cache_db):
    from spatial_model.inference import cache

    conn, s = cache_db
    n = _write_cache(conn, _synthetic_weights(1000), WINDOW, "g-test", "idw-p2-k8",
                                     coverage_ratio=1.0, pollution_schema=s["pollution"], osm_schema=s["osm"])
    assert n == 1000
    assert cache.window_record(conn, WINDOW.start, s["pollution"])["status"] == "complete"
    _write_cache(conn, _synthetic_weights(1000, value=25.0), WINDOW, "g-test", "idw-p2-k8",
                                 pollution_schema=s["pollution"], osm_schema=s["osm"])
    count, distinct, pm25 = conn.execute(
        f'SELECT count(*), count(DISTINCT edge_id), max(pm25_ugm3) FROM "{s["pollution"]}".edge_pollution'
    ).fetchone()
    assert (count, distinct) == (1000, 1000) and pm25 == pytest.approx(25.0)


def test_ut_ops_02c_galat_di_tengah_transaksi_tidak_meninggalkan_apa_pun(cache_db):
    from spatial_model.inference import cache

    conn, s = cache_db
    previous = TimeWindow.starting_at(WINDOW.start - dt.timedelta(hours=1))
    _write_cache(conn, _synthetic_weights(10), previous, "g-test", "idw-p2-k8",
                                 pollution_schema=s["pollution"], osm_schema=s["osm"])

    def boom():
        raise RuntimeError("galat disuntikkan")

    with pytest.raises(RuntimeError):
        _write_cache(conn, _synthetic_weights(1000), WINDOW, "g-test", "idw-p2-k8",
                                     pollution_schema=s["pollution"], osm_schema=s["osm"], before_commit=boom)
    rows = conn.execute(f'SELECT count(*) FROM "{s["pollution"]}".edge_pollution WHERE time_window_start = %s',
                        (WINDOW.start,)).fetchone()[0]
    assert rows == 0
    assert cache.window_record(conn, WINDOW.start, s["pollution"]) is None
    assert cache.latest_complete_window(conn, s["pollution"]) == previous.start


def test_ut_ops_01_baca_time_window_complete_terakhir_dan_bbox(cache_db):
    from spatial_model.inference import cache

    conn, s = cache_db
    # (c) belum ada time window complete
    assert cache.read_pollution_weight(conn, BBox(106, -7, 107, -6), pollution_schema=s["pollution"]) == ([], None)
    _run(conn=conn, pollution_schema=s["pollution"], osm_schema=s["osm"])
    # (a) 05.00 berstatus writing tidak terbaca
    later = TimeWindow.starting_at(WINDOW.start + dt.timedelta(hours=1))
    conn.execute(f'INSERT INTO "{s["pollution"]}".pollution_window (time_window_start, status) VALUES (%s, %s)',
                 (later.start, "writing"))
    weights, window_start = cache.read_pollution_weight(conn, BBox(106, -7, 107, -6), pollution_schema=s["pollution"])
    assert window_start == WINDOW.start
    assert sorted(w.edge_id for w in weights) == [1, 2, 3]
    # (b) bbox memotong sebagian ruas: hanya sekitar ruas 1 (x 10–90 m dari X0)
    lon0, lat0 = to_lonlat(X0 + 5, Y0 + 45)
    lon1, lat1 = to_lonlat(X0 + 30, Y0 + 55)
    part, _ = cache.read_pollution_weight(conn, BBox(float(lon0), float(lat0), float(lon1), float(lat1)),
                                          pollution_schema=s["pollution"])
    assert [w.edge_id for w in part] == [1]


def test_kompatibilitas_cache_tulis_baca_ulang_dan_idempoten(cache_db, tmp_path):
    from spatial_model.inference import cache

    conn, s = cache_db
    first = _run(conn=conn, artifact_dir=tmp_path, pollution_schema=s["pollution"], osm_schema=s["osm"])
    assert first.status == "complete" and first.rows_written == 3
    record = cache.window_record(conn, WINDOW.start, s["pollution"])
    assert record["status"] == "complete" and record["model_version"] == first.model_version
    assert record["coverage_ratio"] == pytest.approx(0.75)
    # Nilai yang dibaca Backend sama dengan EdgeWeight yang dihitung (REAL ≈ float32).
    computed = pd.read_parquet(tmp_path / first.run_id / "edge_weights.parquet").set_index("edge_id")
    weights, _ = cache.read_pollution_weight(conn, BBox(106, -7, 107, -6), WINDOW, pollution_schema=s["pollution"])
    for w in weights:
        row = computed.loc[w.edge_id]
        assert w.pm25_ugm3 == pytest.approx(row.pm25_ugm3, rel=1e-6)
        assert w.exposure_index == pytest.approx(row.exposure_index, rel=1e-6)
        assert w.confidence_score == pytest.approx(row.confidence_score, rel=1e-6)
        assert w.estimation_source == "idw" and w.background_source is None
    # Ruas 1 hanya di sel stasiun A (PM2.5 10, NO2 25) dan bertetangga; NO2 B kosong tidak membuat NO2 ruas kosong.
    assert all(w.no2_ugm3 is not None for w in weights)
    # graph_version, model_version, dan geometri ikut tersimpan.
    gv, mv, has_geom = conn.execute(
        f'SELECT min(graph_version), min(model_version), bool_and(geom IS NOT NULL) FROM "{s["pollution"]}".edge_pollution'
    ).fetchone()
    assert (gv, mv, has_geom) == ("g-test", first.model_version, True)
    # (UT-SDM-01b) pemanggilan kedua: tidak ada eksekusi ganda, run_id sama.
    second = _run(conn=conn, pollution_schema=s["pollution"], osm_schema=s["osm"])
    assert second.status == "skipped" and second.run_id == first.run_id


def test_retensi_cache_hanya_menyimpan_time_window_terakhir(cache_db):
    from spatial_model.inference import cache

    conn, s = cache_db
    starts = [WINDOW.start + dt.timedelta(hours=h) for h in range(4)]
    for start in starts:
        _write_cache(conn, _synthetic_weights(5), TimeWindow.starting_at(start), "g-test",
                                     "idw-p2-k8", pollution_schema=s["pollution"], osm_schema=s["osm"])
    writing = WINDOW.start + dt.timedelta(hours=10)
    conn.execute(f'INSERT INTO "{s["pollution"]}".pollution_window (time_window_start, status) VALUES (%s, %s)',
                 (writing, "writing"))
    assert cache.prune_pollution_windows(conn, keep_windows=2, pollution_schema=s["pollution"]) == 2
    kept = [r[0] for r in conn.execute(
        f'SELECT DISTINCT time_window_start FROM "{s["pollution"]}".edge_pollution ORDER BY 1').fetchall()]
    assert kept == starts[2:]
    assert cache.window_record(conn, writing, s["pollution"])["status"] == "writing"
    with pytest.raises(ValueError):
        cache.prune_pollution_windows(conn, keep_windows=0, pollution_schema=s["pollution"])
    traced = conn.execute(f'SELECT DISTINCT time_window_start FROM "{s["pollution"]}".inference_run ORDER BY 1').fetchall()
    assert [r[0] for r in traced] == starts[2:]
    # All four runs had the same road-cell pieces: one stored copy, kept while a run uses it.
    count = lambda table: conn.execute(f'SELECT count(*) FROM "{s["pollution"]}".{table}').fetchone()[0]
    assert (count("edge_cell_set"), count("edge_cell_piece"), count("edge_cell")) == (1, 5, 0)
    assert cache.prune_pollution_windows(conn, keep_windows=1, pollution_schema=s["pollution"]) == 1
    assert (count("edge_cell_set"), count("edge_cell_piece")) == (1, 5)
    # Once no remaining run uses the pieces, pruning removes them too.
    conn.execute(f'UPDATE "{s["pollution"]}".pollution_window SET status = %s WHERE time_window_start = %s',
                 ("complete", writing))
    assert cache.prune_pollution_windows(conn, keep_windows=1, pollution_schema=s["pollution"]) == 1
    assert (count("inference_run"), count("edge_cell_set"), count("edge_cell_piece")) == (0, 0, 0)


def test_model_metadata_disimpan_sekali_per_nilai_dan_terbaca_per_ruas(cache_db):
    """Ruas yang melintasi sel bersumber lain punya model_metadata sendiri; nilainya tetap per ruas."""
    from spatial_model.inference import cache

    conn, s = cache_db
    p = s["pollution"]
    weights = _synthetic_weights(3, start_id=1)
    model = {"source": "idw", "model_version": "m-1", "fallback_reason": "resolve_registry:LookupError"}
    weights["model_metadata"] = [{"pm25": {**model, "cell_sources": ["idw"]}},
                                 {"pm25": {**model, "source": "mixed", "cell_sources": ["idw", "stgnn"]}},
                                 {"pm25": {**model, "cell_sources": ["idw"]}}]
    for _ in range(2):  # Menulis ulang time window yang sama memakai nilai tersimpan run itu.
        _write_cache(conn, weights, WINDOW, "g-test", "idw-p2-k8", pollution_schema=p, osm_schema=s["osm"])
        assert conn.execute(f'SELECT count(*) FROM "{p}".edge_metadata').fetchone()[0] == 2
    assert conn.execute(f"""SELECT bool_and(model_metadata = '{{}}'::jsonb AND metadata_id IS NOT NULL)
                            FROM "{p}".edge_pollution""").fetchone()[0]
    read, _ = cache.read_pollution_weight(conn, BBox(106, -7, 107, -6), WINDOW, pollution_schema=p)
    assert [w.edge_id for w in read] == [1, 2, 3]
    assert [w.model_metadata for w in read] == list(weights.model_metadata)


def test_baris_dan_run_lama_tetap_terbaca(cache_db):
    """Run sebelum penyimpanan bersama: model_metadata per baris dan potongan di edge_cell."""
    from spatial_model.inference import cache
    from spatial_model.inference.provenance import read_edge_trace

    conn, s = cache_db
    p = s["pollution"]
    _run(conn=conn, pollution_schema=p, osm_schema=s["osm"])
    box = BBox(106, -7, 107, -6)
    before, _ = cache.read_pollution_weight(conn, box, WINDOW, pollution_schema=p)
    traces = {w.edge_id: read_edge_trace(conn, w.edge_id, WINDOW.start, p) for w in before}
    assert all(w.model_metadata for w in before) and all(t["cells"] for t in traces.values())
    with conn.transaction():
        conn.execute(f"""INSERT INTO "{p}".edge_cell (run_id, edge_id, cell_id, length_m)
                         SELECT r.run_id, c.edge_id, c.cell_id, c.length_m FROM "{p}".inference_run r
                         JOIN "{p}".edge_cell_piece c ON c.set_id = r.edge_cell_set_id""")
        conn.execute(f'UPDATE "{p}".inference_run SET edge_cell_set_id = NULL')
        conn.execute(f'DELETE FROM "{p}".edge_cell_set')
        conn.execute(f"""UPDATE "{p}".edge_pollution e SET model_metadata = m.model_metadata, metadata_id = NULL
                         FROM "{p}".edge_metadata m WHERE m.metadata_id = e.metadata_id""")
        conn.execute(f'DELETE FROM "{p}".edge_metadata')
    assert conn.execute(f'SELECT count(*) FROM "{p}".edge_cell_piece').fetchone()[0] == 0
    after, _ = cache.read_pollution_weight(conn, box, WINDOW, pollution_schema=p)
    assert after == before
    assert {w.edge_id: read_edge_trace(conn, w.edge_id, WINDOW.start, p) for w in after} == traces


def test_potongan_ruas_sel_dengan_hash_sama_harus_sama_jumlahnya(cache_db):
    conn, s = cache_db
    weights = _synthetic_weights(2)
    trace = _synthetic_trace(weights, WINDOW)
    digest = trace.prepare(weights.assign(model_metadata=[{}, {}]))[2]["pieces_sha256"]
    conn.execute(f'INSERT INTO "{s["pollution"]}".edge_cell_set (pieces_sha256, piece_count) VALUES (%s, 3)',
                 (digest,))
    with pytest.raises(ValueError, match="different row count"):
        _write_cache(conn, weights, WINDOW, "g-test", "idw-p2-k8", pollution_schema=s["pollution"],
                     osm_schema=s["osm"])


def test_cache_writer_requires_trace_and_rejects_inconsistent_values():
    from spatial_model.inference import cache
    weights = _synthetic_weights(2)
    with pytest.raises(ValueError, match="require source-cell"):
        cache.write_pollution_weight(None, weights, WINDOW, "g", "m")
    trace = _synthetic_trace(weights, WINDOW)
    trace.grid.loc[0, "pm25_ugm3"] += 10
    with pytest.raises(ValueError, match="cannot be reconstructed"):
        cache.write_pollution_weight(None, weights, WINDOW, "g", "m", trace=trace)


def test_trace_reconstructs_cache_without_optional_artifacts(cache_db):
    from spatial_model.inference import cache
    from spatial_model.inference.provenance import read_edge_trace
    conn, s = cache_db
    first = _run(conn=conn, pollution_schema=s["pollution"], osm_schema=s["osm"])
    assert first.artifacts == {}
    weights, _ = cache.read_pollution_weight(conn, BBox(106, -7, 107, -6), WINDOW, pollution_schema=s["pollution"])
    assert all(w.trace_run_id == first.run_id for w in weights)
    for weight in weights:
        trace = read_edge_trace(conn, weight.edge_id, WINDOW.start, s["pollution"])
        assert trace["manifest"]["input_fingerprint"] == first.input_fingerprint
        assert trace["manifest"]["time_window_end"] == WINDOW.end.isoformat()
        assert trace["manifest"]["model_metadata"] == first.model_metadata
        cells = pd.DataFrame(trace["cells"])
        reconstructed, _ = aggregate_grid_to_edges(cells.drop(columns=["edge_id", "length_m"]),
                                                  cells[["edge_id", "cell_id", "length_m"]])
        for column in ("pm25_ugm3", "no2_ugm3", "exposure_index", "confidence_score"):
            assert getattr(weight, column) == pytest.approx(reconstructed[column].iloc[0], rel=1e-6)
    multi = read_edge_trace(conn, 2, WINDOW.start, s["pollution"])
    assert len(multi["cells"]) > 1
    repeat = _run(conn=conn, force=True, pollution_schema=s["pollution"], osm_schema=s["osm"])
    assert repeat.run_id == first.run_id
    assert conn.execute(f'SELECT count(*) FROM "{s["pollution"]}".inference_run').fetchone()[0] == 1


def test_trace_and_cache_replacement_roll_back_together(cache_db):
    from spatial_model.inference import cache
    conn, s = cache_db
    _write_cache(conn, _synthetic_weights(2), WINDOW, "g-test", "idw-p2-k8",
                 pollution_schema=s["pollution"], osm_schema=s["osm"])
    def fail():
        assert conn.execute(f'SELECT count(*) FROM "{s["pollution"]}".inference_run').fetchone()[0] == 2
        raise RuntimeError("rollback lineage")
    with pytest.raises(RuntimeError, match="rollback lineage"):
        _write_cache(conn, _synthetic_weights(2, value=30), WINDOW, "g-test", "idw-p2-k8",
                     pollution_schema=s["pollution"], osm_schema=s["osm"], before_commit=fail)
    assert conn.execute(f'SELECT max(pm25_ugm3) FROM "{s["pollution"]}".edge_pollution').fetchone()[0] == 20
    assert conn.execute(f'SELECT count(*) FROM "{s["pollution"]}".inference_run').fetchone()[0] == 1
    assert conn.execute(f'SELECT count(*) FROM "{s["pollution"]}".grid_prediction').fetchone()[0] == 2


def test_trace_run_cannot_be_reused_for_different_cells(cache_db):
    from spatial_model.inference import cache
    conn, s = cache_db
    weights = _synthetic_weights(2)
    trace = _synthetic_trace(weights, WINDOW)
    cache.write_pollution_weight(conn, weights, WINDOW, "g-test", "idw-p2-k8", trace=trace,
                                 pollution_schema=s["pollution"], osm_schema=s["osm"])
    trace.pieces.loc[0, "length_m"] *= 2  # One-cell averages agree, but lineage changed.
    with pytest.raises(ValueError, match="Immutable"):
        cache.write_pollution_weight(conn, weights, WINDOW, "g-test", "idw-p2-k8", trace=trace,
                                     pollution_schema=s["pollution"], osm_schema=s["osm"])


def test_pipeline_backfills_legacy_trace_instead_of_skipping(cache_db):
    conn, s = cache_db
    kwargs = dict(conn=conn, pollution_schema=s["pollution"], osm_schema=s["osm"])
    first = _run(**kwargs)
    conn.execute(f'UPDATE "{s["pollution"]}".edge_pollution SET trace_run_id = NULL')
    restored = _run(**kwargs)
    assert restored.status == "complete" and restored.run_id == first.run_id
    assert conn.execute(f'SELECT bool_and(trace_run_id IS NOT NULL) FROM "{s["pollution"]}".edge_pollution').fetchone()[0]
    assert _run(**kwargs).status == "skipped"


def test_trace_format_change_invalidates_completed_cache(cache_db, monkeypatch):
    from spatial_model.inference import provenance
    conn, s = cache_db
    kwargs = dict(conn=conn, pollution_schema=s["pollution"], osm_schema=s["osm"])
    first = _run(**kwargs)
    monkeypatch.setattr(provenance, "TRACE_VERSION", 2)
    second = _run(**kwargs)
    assert second.status == "complete" and second.run_id != first.run_id
    assert conn.execute(f'SELECT count(*) FROM "{s["pollution"]}".inference_run').fetchone()[0] == 2
