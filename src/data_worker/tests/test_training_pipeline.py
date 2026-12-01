"""Pelatihan terjadwal NO2 (spatial_model.pipeline): konfigurasi, jeda, gerbang, orkestrasi, kunci, larangan promosi,
ekspor ground truth. Langkah eksternal (Cloud SQL, backfill, snapshot, XGBoost, MLflow) di-mock; ekspor memakai
PostgreSQL sungguhan (fixture ``db``)."""
from __future__ import annotations

import ast
import datetime as dt
import json
import pathlib
import sys

import numpy as np
import pandas as pd
import pytest

ROOT = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from spatial_model.pipeline import assets, config_gen, gates, loso, report as report_mod, run, steps, storage  # noqa: E402
from spatial_model.pipeline.config_gen import InsufficientData, Scope  # noqa: E402
from spatial_model.pipeline.gaps import detect_gaps, gap_exclude_windows, hours_with_data, merge_windows  # noqa: E402

UTC = dt.timezone.utc
T = lambda s: (pd.Timestamp(s) if pd.Timestamp(s).tzinfo else pd.Timestamp(s, tz="UTC"))  # noqa: E731
TEMPLATE = config_gen.TEMPLATE


# --- config_gen (T5 a-d) -------------------------------------------------------------------------
def _generate(scope, gaps=(), **kw):
    return config_gen.generate_config(TEMPLATE, run_id="r1", scope=scope, gap_windows=list(gaps), **kw)


def test_dengan_p1_aturan_non_blok_sama_dengan_ds_v040():
    template, _ = config_gen.load_template()
    s = template["scope"]
    scope = Scope(T(s["first_window"]), T(s["end_window"]), True, [(T(a), T(b)) for a, b in s["exclude_windows"]])
    text, info = _generate(scope)
    import tomllib
    parsed = tomllib.loads(text)
    assert parsed["version"] == "ds-auto-20261119"
    assert parsed["scope"] == template["scope"]          # first/end/readings_until/exclude_windows/targets
    for key in ("features", "labels", "groups", "station_split", "evaluation", "seed"):
        assert parsed[key] == template[key]
    assert parsed["blocks"]["min_gap_hours"] == template["blocks"]["min_gap_hours"]
    assert text.startswith("# Dibangkitkan otomatis oleh spatial_model.pipeline")


def test_tanpa_p1_first_window_observasi_pertama_plus_24_jam_dan_jendela_templat_dibuang():
    template, _ = config_gen.load_template()
    scope = config_gen.plan_scope(template, run_time=T("2027-01-02T19:40"), first_obs=T("2026-11-15T06:30"),
                                  last_obs=T("2027-01-02T10:00"), railway_base=False)
    assert scope.first_window == T("2026-11-16T07:00")
    assert scope.end_window == T("2026-12-30T00:00")     # floor_day(run) - 3 hari
    assert scope.template_excludes == []                  # jendela Railway di luar rentang
    text, info = _generate(scope)
    assert info["exclude_windows"] == []
    assert info["blocks"]["test"] == ["2026-12-16T00:00:00Z", "2026-12-30T00:00:00Z"]
    assert info["blocks"]["val"] == ["2026-12-08T00:00:00Z", "2026-12-15T00:00:00Z"]
    assert info["blocks"]["train"] == ["2026-11-16T07:00:00Z", "2026-12-07T00:00:00Z"]


def test_end_window_tidak_melebihi_ground_truth_terakhir():
    template, _ = config_gen.load_template()
    scope = config_gen.plan_scope(template, run_time=T("2027-01-02T19:40"), first_obs=T("2026-11-15T06:30"),
                                  last_obs=T("2026-12-20T05:45"), railway_base=False)
    assert scope.end_window == T("2026-12-20T05:00")


def test_jeda_baru_menjadi_jendela_eksklusi_digabung_dengan_templat():
    template, _ = config_gen.load_template()
    scope = config_gen.plan_scope(template, run_time=T("2027-01-02T19:40"), first_obs=T("2026-11-15T06:30"),
                                  last_obs=T("2027-01-02T10:00"), railway_base=False)
    gap = gap_exclude_windows([(T("2026-12-01T00:00"), T("2026-12-01T05:00"))])
    _, info = _generate(scope, gap)
    assert info["exclude_windows"] == [["2026-12-01T00:00:00Z", "2026-12-02T05:00:00Z"]]


def test_rentang_pendek_insufficient_data_dengan_perkiraan_tanggal():
    template, _ = config_gen.load_template()
    scope = config_gen.plan_scope(template, run_time=T("2026-12-02T19:40"), first_obs=T("2026-11-15T06:30"),
                                  last_obs=T("2026-12-02T10:00"), railway_base=False)
    with pytest.raises(InsufficientData) as exc:
        _generate(scope)
    info = exc.value.info
    assert info["required_days"] == 37 and info["available_days"] < 37
    assert info["estimated_enough_from"] == "2026-12-26T07:00:00Z"
    assert info["next_scheduled_run"] == "2027-01-01T19:40:00Z"   # cron 40 19 1 * * = tanggal 2 WIB


def test_blok_pendek_untuk_uji_cukup_dengan_12_hari():
    template, _ = config_gen.load_template()
    scope = config_gen.plan_scope(template, run_time=T("2026-12-02T19:40"), first_obs=T("2026-11-15T06:30"),
                                  last_obs=T("2026-12-02T10:00"), railway_base=False)
    _, info = _generate(scope, test_days=3, val_days=2, min_train_days=5)
    assert info["block_days"] == {"test": 3, "val": 2, "min_train": 5}


def test_blok_tanpa_label_cukup_insufficient():
    scope = Scope(T("2026-11-16T07:00"), T("2026-12-30T00:00"), False, [])
    wipe = [(T("2026-12-16T00:00"), T("2026-12-29T12:00"))]   # test block almost entirely excluded
    with pytest.raises(InsufficientData) as exc:
        _generate(scope, wipe)
    assert exc.value.info["block"] == "test"


# --- gaps ----------------------------------------------------------------------------------------
def _obs(hours):
    return pd.DataFrame({"metric": "PM25", "ts_utc": [T(h) + pd.Timedelta(minutes=30) for h in hours]})


def test_gaps_deret_tanpa_jeda_dan_jeda_pendek_bukan_jeda():
    start, end = T("2026-12-01T00:00"), T("2026-12-01T12:00")
    full = pd.date_range(start, end, freq="h", inclusive="left")
    assert detect_gaps(hours_with_data(_obs(full)), start, end) == []
    short = [h for h in full if h.hour not in (4, 5)]                       # 2 jam: bukan jeda
    assert detect_gaps(hours_with_data(_obs(short)), start, end) == []


def test_gaps_jeda_5_jam_dan_dua_jeda_berdekatan_digabung():
    start, end = T("2026-12-01T00:00"), T("2026-12-02T00:00")
    full = pd.date_range(start, end, freq="h", inclusive="left")
    one = [h for h in full if not 4 <= h.hour < 9]
    assert detect_gaps(hours_with_data(_obs(one)), start, end) == [(T("2026-12-01T04:00"), T("2026-12-01T09:00"))]
    two = [h for h in full if not (4 <= h.hour < 7 or 10 <= h.hour < 13)]
    gaps = detect_gaps(hours_with_data(_obs(two)), start, end)
    assert gaps == [(T("2026-12-01T04:00"), T("2026-12-01T07:00")), (T("2026-12-01T10:00"), T("2026-12-01T13:00"))]
    merged = merge_windows(gap_exclude_windows(gaps))
    assert merged == [(T("2026-12-01T04:00"), T("2026-12-02T13:00"))]   # [a, b+24h] overlap -> satu jendela


def test_gaps_hanya_metrik_pm25_no2_dan_jeda_di_ujung_rentang():
    start, end = T("2026-12-01T00:00"), T("2026-12-01T08:00")
    frame = pd.concat([_obs(pd.date_range(start, periods=4, freq="h")).assign(metric="PM25"),
                       _obs(pd.date_range(start + pd.Timedelta(hours=4), periods=4, freq="h")).assign(metric="TEMP")])
    assert detect_gaps(hours_with_data(frame), start, end) == [(T("2026-12-01T04:00"), end)]


# --- gates (T8) ----------------------------------------------------------------------------------
def _loso(cand_val=30.0, idw_val=40.0, folds=14, test_n=2000, cand_test=35.0, idw_test=40.0):
    return {"candidate": {"val": {"rmse": cand_val, "n": 1500}, "test": {"rmse": cand_test, "n": test_n}},
            "idw_p1_all": {"val": {"rmse": idw_val, "n": 1500}, "test": {"rmse": idw_test, "n": test_n}},
            "folds": {"with_labels": folds, "total": 14, "unevaluable": []}}


def test_gerbang_lolos_semua():
    g = gates.evaluate_gates(leakage_passed=True, loso=_loso())
    assert all(g[k]["pass"] for k in ("G1", "G2", "G3")) and g["G4"]["pass"] is None
    assert gates.decide(g) == "register_candidate"


def test_gerbang_g2_gagal_pada_rasio_095_dan_batas_090_lolos():
    g = gates.evaluate_gates(leakage_passed=True, loso=_loso(cand_val=38.0, idw_val=40.0))
    assert g["G2"]["pass"] is False and gates.decide(g) == "no_candidate"
    ok = gates.evaluate_gates(leakage_passed=True, loso=_loso(cand_val=36.0, idw_val=40.0))
    assert ok["G2"]["pass"] is True


def test_gerbang_g3_gagal_11_fold_atau_test_kurang_1000_baris():
    assert gates.evaluate_gates(leakage_passed=True, loso=_loso(folds=11))["G3"]["pass"] is False
    assert gates.evaluate_gates(leakage_passed=True, loso=_loso(test_n=999))["G3"]["pass"] is False


def test_gerbang_g1_dan_g4_dan_nan():
    assert gates.decide(gates.evaluate_gates(leakage_passed=False, loso=_loso())) == "no_candidate"
    g = gates.evaluate_gates(leakage_passed=True, loso=_loso(), package_valid=False)
    assert gates.decide(g) == "no_candidate"
    nan = gates.evaluate_gates(leakage_passed=True, loso=_loso(cand_val=float("nan")))
    assert nan["G2"]["pass"] is False


def test_test_rmse_bukan_gerbang_tetapi_memberi_peringatan():
    loso_ = _loso(cand_test=41.0, idw_test=40.0)
    assert gates.decide(gates.evaluate_gates(leakage_passed=True, loso=loso_)) == "register_candidate"
    assert "PERINGATAN" in gates.test_warnings(loso_)[0]
    assert gates.test_warnings(_loso()) == []


# --- orkestrasi (T11.4, 5, 5b, 5c) ---------------------------------------------------------------
RUN_TIME = dt.datetime(2027, 1, 2, 19, 40, tzinfo=UTC)


class Fake:
    """Pasang langkah palsu pada ``steps`` dan catat panggilannya."""

    def __init__(self, monkeypatch, tmp_path, *, first_obs="2026-11-15T06:30", last_obs="2027-01-02T10:00",
                 loso_summary=None, package_valid=True):
        self.calls, self.tmp = [], tmp_path
        self.summary = loso_summary or self.default_summary()
        first, last = T(first_obs), T(last_obs)
        hours = set(pd.date_range(first.floor("h"), last.floor("h"), freq="h"))

        def record(name, result=None):
            def fn(*a, **k):
                self.calls.append(name)
                return result(*a, **k) if callable(result) else result
            return fn

        monkeypatch.setattr(steps, "ground_truth", record("ground_truth", {"rows": {"station": 5, "observation": 9},
                                                                           "railway_base": False}))
        monkeypatch.setattr(steps, "observation_range", lambda *_: (first, last, hours))

        def backfill(paths, scope, base, state, *, skip):
            self.calls.append("backfill")
            self.scope = scope
            dest = paths.sub("dataset_processed")
            dest.mkdir(parents=True)
            return {"dataset_dir": dest, "seconds": 1.0, "seconds_by_source": {}, "overlap_identical": None,
                    "merged": False, "warnings": []}

        monkeypatch.setattr(steps, "run_backfill", backfill)
        monkeypatch.setattr(steps, "snapshot", record("snapshot", lambda paths, *_: {
            "counts": {"labels": 1}, "leakage_passed": True, "checksums_sha256": "abc",
            "path": str(paths.sub("snapshot"))}))
        monkeypatch.setattr(steps, "candidate_loso", record("candidate_loso", lambda *a, **k: self.summary))
        monkeypatch.setattr(steps, "pm25_report", record("pm25_report", {
            "idw_p1_all": {"val": {"rmse": 10.0}, "test": {"rmse": 10.0}},
            "idw_p2_k8": {"val": {"rmse": 9.0}, "test": {"rmse": 9.0}}, "note": "tinjau pilihan PM2.5"}))
        monkeypatch.setattr(steps, "build_package", record("build_package", {
            "valid": package_valid, "bundle": str(tmp_path / "bundle"), "model_version": "ds-auto-20261230-abc",
            "error": None if package_valid else "bad hash"}))
        monkeypatch.setattr(steps, "stage_bundle", record("stage_bundle", "incoming/spatial/no2/ds-auto-20261230-abc/"))
        monkeypatch.setattr(steps, "register", record("register", {
            "status": "registered", "name": "spatial-downscaling-no2", "version": "3", "aliases": ["candidate"]}))

    @staticmethod
    def default_summary():
        s = _loso()
        s["candidate_all_rows"] = s["candidate"]
        return s


def _opts(tmp_path, **kw):
    return run.Options(root=str(tmp_path / "training"), mlflow_root=str(tmp_path / "mlflow"), **kw)


def _state(tmp_path):
    p = tmp_path / "training" / "state.json"
    return json.loads(p.read_text()) if p.exists() else None


def test_dry_run_urutan_laporan_valid_state_tak_berubah_lock_terhapus(monkeypatch, tmp_path):
    fake = Fake(monkeypatch, tmp_path)
    report, code = run.run_training_job(_opts(tmp_path, run_id="r-dry", dry_run=True), now=RUN_TIME)
    assert code == 0 and report["status"] == "ok" and report["decision"] == "register_candidate"
    assert fake.calls == ["ground_truth", "backfill", "snapshot", "candidate_loso", "pm25_report"]
    assert "build_package" not in fake.calls and "register" not in fake.calls
    assert [s["step"] for s in report["steps"]] == ["S0", "S1-S2", "S3-S4", "S5", "S6", "S7", "S8", "S9", "S10"]
    assert report["steps"][-1]["status"] == "skipped"
    assert report_mod.validate_report(report) == []
    assert _state(tmp_path) is None
    assert not (tmp_path / "training" / "LOCK").exists()
    saved = json.loads((tmp_path / "training/runs/r-dry/report.json").read_text())
    assert saved["dataset_version"] == "ds-auto-20261230" and saved["railway_base"] is False
    assert (tmp_path / "training/runs/r-dry/config.toml").read_text().startswith("# Dibangkitkan otomatis")
    assert "tinjau pilihan PM2.5" in saved["warnings"]


def test_no_register_memperbarui_state_tanpa_registrasi(monkeypatch, tmp_path):
    fake = Fake(monkeypatch, tmp_path)
    report, _ = run.run_training_job(_opts(tmp_path, run_id="r-nr", no_register=True), now=RUN_TIME)
    assert report["status"] == "ok" and "register" not in fake.calls
    state = _state(tmp_path)
    assert state["last_success_run_id"] == "r-nr"
    assert state["dataset_processed"] == "runs/r-nr/dataset_processed"
    assert state["data_end_utc"] == "2026-12-30T00:00:00Z"


def test_registrasi_candidate_dan_perintah_promosi_hanya_di_laporan(monkeypatch, tmp_path):
    fake = Fake(monkeypatch, tmp_path)
    report, code = run.run_training_job(_opts(tmp_path, run_id="r-reg"), now=RUN_TIME)
    assert code == 0 and fake.calls[-3:] == ["build_package", "stage_bundle", "register"]
    assert report["registration"] == {"name": "spatial-downscaling-no2", "version": "3", "aliases": ["candidate"],
                                      "model_version": "ds-auto-20261230-abc", "status": "registered"}
    md = (tmp_path / "training/runs/r-reg/report.md").read_text(encoding="utf-8")
    assert "PROMOTE=no2:3" in md and "Promosi adalah keputusan tim" in md


def test_g4_gagal_bukan_kegagalan_job_dan_tidak_terdaftar(monkeypatch, tmp_path):
    fake = Fake(monkeypatch, tmp_path, package_valid=False)
    report, code = run.run_training_job(_opts(tmp_path, run_id="r-g4"), now=RUN_TIME)
    assert code == 0 and report["status"] == "ok" and report["decision"] == "no_candidate"
    assert report["gates"]["G4"]["pass"] is False and "register" not in fake.calls
    assert report["registration"] is None


def test_no_candidate_bukan_kegagalan(monkeypatch, tmp_path):
    summary = Fake.default_summary()
    summary["candidate"]["val"]["rmse"] = 39.0
    fake = Fake(monkeypatch, tmp_path, loso_summary=summary)
    report, code = run.run_training_job(_opts(tmp_path, run_id="r-nc"), now=RUN_TIME)
    assert code == 0 and report["status"] == "ok" and report["decision"] == "no_candidate"
    assert "build_package" not in fake.calls
    assert not (tmp_path / "training/runs/r-nc/report.md").read_text(encoding="utf-8").count("PROMOTE=")


def test_langkah_gagal_lock_terhapus_dan_kredensial_tidak_bocor(monkeypatch, tmp_path):
    Fake(monkeypatch, tmp_path)

    def boom(*_):
        raise RuntimeError("could not connect postgres://app:hunter2secret@10.0.0.5/db?sslmode=require")

    monkeypatch.setattr(steps, "ground_truth", boom)
    report, code = run.run_training_job(_opts(tmp_path, run_id="r-fail"), now=RUN_TIME)
    assert code == 1 and report["status"] == "failed" and report["failed_step"] == "S1-S2"
    assert "hunter2secret" not in json.dumps(report) and "hunter2secret" not in (
        tmp_path / "training/runs/r-fail/report.json").read_text()
    assert not (tmp_path / "training/LOCK").exists()
    assert _state(tmp_path) is None


def test_run_id_yang_sudah_ada_gagal_dan_laporan_lama_tak_ditimpa(monkeypatch, tmp_path):
    Fake(monkeypatch, tmp_path)
    old = tmp_path / "training/runs/r-old"
    old.mkdir(parents=True)
    (old / "report.json").write_text("{\"old\": true}")
    report, code = run.run_training_job(_opts(tmp_path, run_id="r-old"), now=RUN_TIME)
    assert code == 1 and report["failed_step"] == "S0"
    assert (old / "report.json").read_text() == "{\"old\": true}"
    assert not (tmp_path / "training/LOCK").exists()


def test_galat_di_luar_langkah_setelah_s0_tetap_menulis_laporan(monkeypatch, tmp_path):
    Fake(monkeypatch, tmp_path)
    root = tmp_path / "training"
    root.mkdir()
    (root / "state.json").write_text("{half")
    report, code = run.run_training_job(_opts(tmp_path, run_id="r-corrupt"), now=RUN_TIME)
    assert code == 1 and report["failed_step"] == "orchestration"
    assert json.loads((root / "runs/r-corrupt/report.json").read_text())["status"] == "failed"
    assert not (root / "LOCK").exists()


def test_backfill_dilewati_tidak_memajukan_data_end(monkeypatch, tmp_path):
    fake = Fake(monkeypatch, tmp_path)
    base = tmp_path / "training/base/dataset_processed"
    base.mkdir(parents=True)
    (base / "x").write_text("x")
    monkeypatch.setattr(steps, "run_backfill", lambda *a, **k: {
        "dataset_dir": base, "seconds": 0, "seconds_by_source": {}, "overlap_identical": None, "skipped": True,
        "warnings": []})
    report, _ = run.run_training_job(_opts(tmp_path, run_id="r-skip", no_register=True, skip_backfill=True), now=RUN_TIME)
    state = _state(tmp_path)
    assert report["status"] == "ok" and state["data_end_utc"] is None
    assert state["dataset_processed"] == "base/dataset_processed"
    # state basis gone, fallback to base/: the old end time must not be kept either
    (tmp_path / "training/state.json").write_text(json.dumps({"dataset_processed": "runs/gone/dataset_processed",
                                                              "data_end_utc": "2026-12-01T00:00:00Z",
                                                              "railway_base": False}))
    run.run_training_job(_opts(tmp_path, run_id="r-skip2", no_register=True, skip_backfill=True), now=RUN_TIME)
    assert _state(tmp_path)["data_end_utc"] is None


def test_perubahan_railway_base_mengabaikan_basis_state(monkeypatch, tmp_path):
    Fake(monkeypatch, tmp_path)
    root = tmp_path / "training"
    (root / "runs/old/dataset_processed").mkdir(parents=True)
    (root / "state.json").write_text(json.dumps({"dataset_processed": "runs/old/dataset_processed",
                                                 "data_end_utc": "2026-12-01T00:00:00Z", "railway_base": True}))
    seen = {}
    original = steps.run_backfill

    def spy(paths, scope, base, state, *, skip):
        seen["base"], seen["state"] = base, state
        return original(paths, scope, base, state, skip=skip)

    monkeypatch.setattr(steps, "run_backfill", spy)
    report, _ = run.run_training_job(_opts(tmp_path, run_id="r-rw", dry_run=True), now=RUN_TIME)
    assert seen == {"base": None, "state": None}
    assert any("railway_base berubah" in w for w in report["warnings"])


def test_run_id_tidak_aman_ditolak(tmp_path):
    with pytest.raises(SystemExit):
        run.run_training_job(_opts(tmp_path, run_id="../x"), now=RUN_TIME)


def test_kunci_aktif_skipped_locked_exit_0(monkeypatch, tmp_path):
    fake = Fake(monkeypatch, tmp_path)
    lock = tmp_path / "training/LOCK"
    lock.parent.mkdir(parents=True)
    started = RUN_TIME - dt.timedelta(hours=1)
    lock.write_text(json.dumps({"run_id": "other", "started_utc": started.isoformat()}))
    report, code = run.run_training_job(_opts(tmp_path, run_id="r-lk"), now=RUN_TIME)
    assert code == 0 and report["status"] == "skipped_locked" and fake.calls == []
    assert lock.exists() and json.loads(lock.read_text())["run_id"] == "other"
    assert not (tmp_path / "training/runs").exists()


def test_kunci_basi_12_jam_ditimpa_dengan_peringatan(monkeypatch, tmp_path):
    Fake(monkeypatch, tmp_path)
    lock = tmp_path / "training/LOCK"
    lock.parent.mkdir(parents=True)
    lock.write_text(json.dumps({"run_id": "old", "started_utc": (RUN_TIME - dt.timedelta(hours=12)).isoformat()}))
    report, code = run.run_training_job(_opts(tmp_path, run_id="r-st", dry_run=True), now=RUN_TIME)
    assert code == 0 and report["status"] == "ok"
    assert any("kunci lama" in w for w in report["warnings"])
    assert not lock.exists()


def test_acquire_lock_oserror_tanpa_lock_gagal_keras_dan_dengan_lock_locked(tmp_path, monkeypatch):
    import builtins

    paths = storage.RunPaths(tmp_path, "a")
    real_open = builtins.open

    def boom(file, mode="r", *a, **k):
        if str(file).endswith("LOCK") and "x" in mode:
            raise OSError("read-only file system")
        return real_open(file, mode, *a, **k)

    monkeypatch.setattr(builtins, "open", boom)
    with pytest.raises(OSError):                       # mount rusak: bukan balapan
        storage.acquire_lock(paths, RUN_TIME)
    paths.lock.write_text(json.dumps({"run_id": "other", "started_utc": RUN_TIME.isoformat()}))
    assert storage.acquire_lock(paths, RUN_TIME + dt.timedelta(hours=1)) == "locked"   # balapan sungguhan


def test_mount_rusak_menggagalkan_run_dan_mengirim_metrik(monkeypatch, tmp_path):
    Fake(monkeypatch, tmp_path)
    sent = []
    import metrics_push
    monkeypatch.setattr(metrics_push, "push_training", lambda **k: sent.append(k["status"]))
    monkeypatch.setattr(storage, "acquire_lock", lambda *a: (_ for _ in ()).throw(OSError("read-only file system")))
    report, code = run.run_training_job(_opts(tmp_path, run_id="r-ro"), now=RUN_TIME)
    assert code == 1 and report["status"] == "failed" and sent == ["failed"]


def test_lock_diganti_run_lain_state_tidak_ditulis(monkeypatch, tmp_path):
    Fake(monkeypatch, tmp_path)
    orig = steps.candidate_loso

    def steal(paths, *a, **k):
        paths.lock.write_text(json.dumps({"run_id": "intruder", "started_utc": RUN_TIME.isoformat()}))
        return orig(paths, *a, **k)

    monkeypatch.setattr(steps, "candidate_loso", steal)
    report, _ = run.run_training_job(_opts(tmp_path, run_id="r-steal", no_register=True), now=RUN_TIME)
    assert _state(tmp_path) is None and any("LOCK bukan milik" in w for w in report["warnings"])


def test_state_hanya_dipakai_backfill_bila_basis_dari_state(monkeypatch, tmp_path):
    Fake(monkeypatch, tmp_path)
    root = tmp_path / "training"
    (root / "base/dataset_processed").mkdir(parents=True)
    (root / "base/dataset_processed/x").write_text("x")
    (root / "state.json").write_text(json.dumps({"dataset_processed": "runs/gone/dataset_processed",
                                                 "data_end_utc": "2027-01-29T00:00:00Z", "railway_base": False}))
    seen = {}
    monkeypatch.setattr(steps, "run_backfill", lambda paths, scope, base, state, *, skip: seen.update(
        base=base, state=state) or {"dataset_dir": base, "seconds": 0, "seconds_by_source": {},
                                    "overlap_identical": None, "skipped": True, "warnings": []})
    run.run_training_job(_opts(tmp_path, run_id="r-fb", dry_run=True), now=RUN_TIME)
    assert seen["base"] == root / "base/dataset_processed" and seen["state"] is None


def test_acquire_lock_hasil(tmp_path):
    paths = storage.RunPaths(tmp_path, "a")
    assert storage.acquire_lock(paths, RUN_TIME) == "acquired"
    assert storage.acquire_lock(storage.RunPaths(tmp_path, "b"), RUN_TIME + dt.timedelta(hours=11)) == "locked"
    assert storage.acquire_lock(storage.RunPaths(tmp_path, "b"), RUN_TIME + dt.timedelta(hours=12)) == "stale_replaced"
    storage.release_lock(paths)                      # milik run lain: tidak dihapus
    assert paths.lock.exists()
    storage.release_lock(storage.RunPaths(tmp_path, "b"))
    assert not paths.lock.exists()


def test_insufficient_data_exit_0_laporan_state_terisi_snapshot_dilewati(monkeypatch, tmp_path):
    fake = Fake(monkeypatch, tmp_path, last_obs="2026-12-02T10:00")
    now = dt.datetime(2026, 12, 2, 19, 40, tzinfo=UTC)
    report, code = run.run_training_job(_opts(tmp_path, run_id="r-ins"), now=now)
    assert code == 0 and report["status"] == "insufficient_data"
    assert fake.calls == ["ground_truth", "backfill"]
    assert report["insufficient_data"]["required_days"] == 37
    assert "Data belum cukup" in (tmp_path / "training/runs/r-ins/report.md").read_text(encoding="utf-8")
    state = _state(tmp_path)
    assert state["dataset_processed"] == "runs/r-ins/dataset_processed" and state["data_end_utc"]
    assert not (tmp_path / "training/LOCK").exists()


def test_ground_truth_tidak_mutakhir_gagal(monkeypatch, tmp_path):
    Fake(monkeypatch, tmp_path, last_obs="2026-12-20T00:00")
    report, code = run.run_training_job(_opts(tmp_path, run_id="r-old-gt"), now=RUN_TIME)
    assert code == 1 and report["failed_step"] == "S2" and "tidak mutakhir" in report["error"]


def test_force_register_melewati_gerbang_dan_memakai_register_directory(monkeypatch, tmp_path):
    summary = Fake.default_summary()
    summary["candidate"]["val"]["rmse"] = 39.0          # G2 gagal
    fake = Fake(monkeypatch, tmp_path, loso_summary=summary)
    monkeypatch.setenv("MLFLOW_TRACKING_URI", "http://localhost:5000")
    monkeypatch.setattr(steps, "register_local_directory", lambda bundle: fake.calls.append("register_dir") or {
        "status": "registered", "name": "spatial-downscaling-no2", "version": "1", "aliases": ["candidate"]})
    report, code = run.run_training_job(_opts(tmp_path, run_id="r-force", force_register_for_test=True), now=RUN_TIME)
    assert code == 0 and report["decision"] == "register_candidate"
    assert "register_dir" in fake.calls and "stage_bundle" not in fake.calls and "register" not in fake.calls
    assert any("--force-register-for-test" in w for w in report["warnings"])


def test_work_dir_menjadi_tempdir(monkeypatch, tmp_path):
    import tempfile

    Fake(monkeypatch, tmp_path)
    monkeypatch.setattr(tempfile, "tempdir", None)
    run.run_training_job(_opts(tmp_path, run_id="r-wd", dry_run=True, work_dir=str(tmp_path / "work")), now=RUN_TIME)
    assert tempfile.tempdir == str(tmp_path / "work") and (tmp_path / "work").is_dir()


def test_force_register_hanya_untuk_localhost(monkeypatch, tmp_path):
    monkeypatch.setenv("MLFLOW_TRACKING_URI", "https://model-registry-1.asia-southeast2.run.app")
    with pytest.raises(SystemExit):
        run.run_training_job(_opts(tmp_path, force_register_for_test=True), now=RUN_TIME)
    monkeypatch.setenv("MLFLOW_TRACKING_URI", "http://localhost:5000")
    assert steps.tracking_is_localhost()
    monkeypatch.setenv("MLFLOW_TRACKING_URI", "http://model-registry.localhost.evil.com:5000")
    assert not steps.tracking_is_localhost()


# --- run tanpa basis / dengan P1 (T11.5b) ---------------------------------------------------------
def test_tanpa_basis_backfill_dengan_lookback_per_sumber_tanpa_merge(monkeypatch, tmp_path):
    calls = []
    monkeypatch.setattr(steps, "_backfill_main", lambda argv: calls.append(argv) or 0)
    monkeypatch.setattr(steps.assets, "write_static_assets", lambda dest: ["static"])
    monkeypatch.setattr(steps.assets, "load_script", lambda *_: pytest.fail("merge tidak boleh dipanggil"))
    paths = storage.RunPaths(tmp_path, "r1")
    scope = Scope(T("2026-11-16T07:00"), T("2026-12-30T00:00"), False, [])
    out = steps.run_backfill(paths, scope, None, None, skip=False)
    by_source = {a[a.index("--only") + 1]: a for a in calls}
    start = lambda src: by_source[src][by_source[src].index("--start") + 1]  # noqa: E731
    assert start("geoscf_ana") == "2026-11-13T07:00Z" and start("open_meteo") == "2026-11-13T07:00Z"
    assert start("sentinel5p") == "2026-11-06T07:00Z"
    assert start("landsat") == (T("2026-11-16T07:00") - pd.Timedelta(days=200)).strftime("%Y-%m-%dT%H:%MZ")
    assert by_source["landsat"][by_source["landsat"].index("--group") + 1] == "3"
    assert out["dataset_dir"] == paths.sub("dataset_processed") and out["merged"] is False
    assert out["static_assets"] == ["static"]


def test_dengan_basis_backfill_tumpang_tindih_3_hari_lalu_merge(monkeypatch, tmp_path):
    calls, merged = [], []
    monkeypatch.setattr(steps, "_backfill_main", lambda argv: calls.append(argv) or 0)
    def merge_main(orig, back, out):
        merged.append((orig, back, out))
        out.mkdir(parents=True)
        (out / "BACKFILL_MANIFEST.json").write_text(json.dumps({"files": {
            "geos-cf/geoscf_cell_hourly.parquet": {"overlap_rows": 5, "pm25_ugm3": {"max_abs_diff": 0.0,
                                                                                  "mismatched_nan": 0}},
            "open_meteo/hourly.parquet": {"overlap_rows": 5, "temperature_2m": {"max_abs_diff": 0.4,
                                                                               "mismatched_nan": 0}}}}))

    fake_merge = type("M", (), {"main": staticmethod(merge_main)})
    monkeypatch.setattr(steps.assets, "load_script", lambda name: fake_merge)
    base = tmp_path / "base" / "dataset_processed"
    base.mkdir(parents=True)
    paths = storage.RunPaths(tmp_path, "r2")
    state = {"data_end_utc": "2026-12-20T00:00:00Z"}
    scope = Scope(T("2026-11-16T07:00"), T("2027-01-10T00:00"), False, [])
    out = steps.run_backfill(paths, scope, base, state, skip=False)
    assert calls[0][calls[0].index("--start") + 1] == "2026-12-17T00:00Z" and "--all" in calls[0]
    assert merged == [(base, paths.sub("backfill"), paths.sub("dataset_processed"))]
    assert out["overlap_identical"]["geoscf_ana"] is True and out["overlap_identical"]["open_meteo"] is False
    assert any("open_meteo" in w for w in out["warnings"])


def test_skip_backfill_butuh_basis(tmp_path):
    with pytest.raises(RuntimeError, match="basis"):
        steps.run_backfill(storage.RunPaths(tmp_path, "r"), Scope(T("2026-11-16"), T("2026-12-30"), False, []),
                           None, None, skip=True)


def test_basis_dipilih_dari_state_lalu_p2_lalu_tanpa(tmp_path):
    paths = storage.RunPaths(tmp_path, "r")
    assert storage.base_dataset(paths, None) == (None, "none")
    (tmp_path / "base/dataset_processed").mkdir(parents=True)
    (tmp_path / "base/dataset_processed/x").write_text("x")
    assert storage.base_dataset(paths, None)[1] == "base"
    (tmp_path / "runs/old/dataset_processed").mkdir(parents=True)
    got = storage.base_dataset(paths, {"dataset_processed": "runs/old/dataset_processed"})
    assert got == (tmp_path / "runs/old/dataset_processed", "state")
    assert storage.railway_csv(paths) is None
    (tmp_path / "base/railway-ground-truth-csv").mkdir(parents=True)
    for n in ("station.csv.gz", "observation.csv.gz"):
        (tmp_path / "base/railway-ground-truth-csv" / n).write_bytes(b"")
    assert storage.railway_csv(paths) == tmp_path / "base/railway-ground-truth-csv"


def test_konverter_dipanggil_dengan_dua_folder_bila_p1_ada(monkeypatch, tmp_path):
    from spatial_model.pipeline import ground_truth_export as gte

    seen = {}
    monkeypatch.setattr(gte, "export_tables", lambda dsn, out, schema: seen.setdefault("schema", schema) and {
        "station": 2, "observation": 4})

    def main(out, sources):
        seen["sources"] = sources
        out.mkdir(parents=True)
        pd.DataFrame({"ts_utc": pd.to_datetime(["2026-12-01", "2026-12-02"], utc=True)}).to_parquet(
            out / "observation.parquet")

    monkeypatch.setattr(gte, "converter", lambda: type("C", (), {"main": staticmethod(main)}))
    p1 = tmp_path / "p1"
    info = gte.export_and_convert("postgresql://x", tmp_path / "csv", tmp_path / "pq", p1)
    assert seen["sources"] == [p1, tmp_path / "csv"] and info["railway_base"] is True
    gte.export_and_convert("postgresql://x", tmp_path / "csv2", tmp_path / "pq2", None)
    assert seen["sources"] == [tmp_path / "csv2"]


# --- larangan promosi (T9.5) ---------------------------------------------------------------------
FORBIDDEN_NAMES = {"promote", "promote_candidate", "promote_route"}


def test_pipeline_tidak_mengimpor_atau_memanggil_promosi():
    for path in sorted((ROOT / "spatial_model" / "pipeline").glob("*.py")):
        tree = ast.parse(path.read_text(encoding="utf-8"))
        for node in ast.walk(tree):
            if isinstance(node, (ast.Import, ast.ImportFrom)):
                names = {a.name.split(".")[-1] for a in node.names} | {a.asname for a in node.names if a.asname}
                assert not names & FORBIDDEN_NAMES, f"{path.name} mengimpor {names & FORBIDDEN_NAMES}"
            if isinstance(node, ast.Name):
                assert node.id not in FORBIDDEN_NAMES, f"{path.name}: {node.id}"
            if isinstance(node, ast.Attribute):
                assert node.attr not in FORBIDDEN_NAMES | {"set_registered_model_alias"}, f"{path.name}: {node.attr}"
            if isinstance(node, ast.Constant) and isinstance(node.value, str) and node.value == "production":
                pytest.fail(f"{path.name}: alias 'production' tidak boleh muncul di pipeline")


# --- bagian lain ---------------------------------------------------------------------------------
class FakePanel:
    """Panel mini: 6 stasiun (3 grup), 4 jam; hanya atribut yang dipakai ``spatial_features``."""

    def __init__(self):
        rng = np.random.default_rng(0)
        n, h = 6, 4
        self.target = "no2"
        self.xy = rng.uniform(0, 8000, (n, 2))
        self.D = np.sqrt(((self.xy[:, None] - self.xy[None]) ** 2).sum(-1))
        self.group = np.array(["g1", "g1", "g2", "g3", "g3", "g3"])
        self.gcode = pd.factorize(self.group)[0]
        self.same_group = self.gcode[:, None] == self.gcode[None, :]
        self.Y = rng.uniform(10, 80, (h, n))
        self.Y[1, 2] = np.nan
        self.period = np.array(["train", "val", "val", "test"], dtype=object)
        self.is_ref = np.array([True, False, False, True, False, False])
        self.G = {"geoscf_fcst_no2_ugm3": rng.uniform(10, 60, (h, n))}
        self.stations = pd.DataFrame({"kode": [f"S{i}" for i in range(n)]})

    def source_mask(self, allowed):
        return np.isfinite(self.Y) & allowed[None, :]


def test_baseline_satu_hitungan_sama_dengan_hitungan_per_fold():
    from spatial_model.data.features import spatial_features

    p = FakePanel()
    tables = loso.idw_baseline_tables(None, "no2", ["g1", "g2", "g3"], panel=p)
    for group in ("g1", "g2", "g3"):
        allowed = p.group != group
        F = spatial_features(p, allowed)
        for split, table in tables.items():
            rows = (p.period == split)[:, None] & np.isfinite(p.Y) & (p.group == group)[None, :]
            h, i = np.nonzero(rows)
            got = table[table.station.isin(p.stations.kode[i])].set_index(["hour", "station"]).idw_p1_all
            exp = pd.Series(F["idw_p1_all"][h, i], index=pd.MultiIndex.from_arrays([h, p.stations.kode.to_numpy()[i]]))
            pd.testing.assert_series_equal(got.sort_index(), exp.sort_index(), check_names=False)


def test_paired_summary_memakai_baris_sama_dan_run_loso_dengan_train_palsu(tmp_path):
    folds = pd.DataFrame({"target": ["no2"] * 3, "fold": [0, 1, 2], "group_id": ["g1", "g2", "g3"]})
    snap = tmp_path / "snap"
    (snap / "splits").mkdir(parents=True)
    folds.to_parquet(snap / "splits/loso_folds.parquet")

    def baseline(snapshot, target, groups):
        rows = [(h, f"s{f}{s}", o, v) for f in (0, 1) for s in ("val", "test") for h, o, v in
                [(0, 10.0, 14.0), (1, 20.0, np.nan)]]
        t = pd.DataFrame(rows, columns=["hour", "station", "observed", "idw_p1_all"])
        t["idw_p2_k8"] = t.idw_p1_all
        return {"val": t, "test": t}

    # kunci (hour, station) tiap fold sengaja cocok dengan baris baseline
    def fake_train(snapshot, dest, **kw):
        dest.mkdir(parents=True)
        if kw["fold"] != 2:
            for split in ("val", "test"):
                pd.DataFrame({"hour": [0, 1], "station": [f"s{kw['fold']}{split}"] * 2, "observed": [10.0, 20.0],
                              "predicted": [11.0, 18.0]}).to_parquet(dest / f"{split}_predictions.parquet")

    summary = loso.run_candidate_loso(snap, tmp_path / "loso", train_fn=fake_train, baseline_fn=baseline)
    assert summary["folds"]["with_labels"] == 2 and summary["folds"]["unevaluable"] == [2]
    # baris hour=1 punya baseline NaN: dibuang dari kedua sisi; kandidat semua baris tetap 4 baris per split
    assert summary["candidate"]["val"]["n"] == 2 and summary["idw_p1_all"]["val"]["n"] == 2
    assert summary["candidate_all_rows"]["val"]["n"] == 4
    assert summary["candidate"]["val"]["rmse"] == pytest.approx(1.0)
    assert summary["idw_p1_all"]["val"]["rmse"] == pytest.approx(4.0)
    assert json.loads((tmp_path / "loso/summary.json").read_text())["folds"]["total"] == 3
    assert (tmp_path / "loso/idw_p1_all/val_predictions.parquet").is_file()


def test_pm25_report_catatan_bila_p2k8_menang(tmp_path):
    t = pd.DataFrame({"hour": [0, 1, 2], "station": list("abc"), "observed": [10.0, 20.0, 30.0],
                      "idw_p1_all": [15.0, 25.0, 35.0], "idw_p2_k8": [11.0, 21.0, 31.0]})
    snap = tmp_path / "s"
    (snap / "splits").mkdir(parents=True)
    pd.DataFrame({"target": ["pm25"], "fold": [0], "group_id": ["g"]}).to_parquet(snap / "splits/loso_folds.parquet")
    rep = loso.run_pm25_idw_report(snap, tmp_path / "out", baseline_fn=lambda *_: {"val": t, "test": t})
    assert "tinjau pilihan PM2.5" in rep["note"]


def test_dataset_ds_auto_didukung_dan_nama_lain_ditolak():
    from spatial_model.configs import is_supported_dataset

    assert is_supported_dataset("ds-v0.4.0") and is_supported_dataset("ds-auto-20261230")
    assert not is_supported_dataset("ds-auto-2026123") and not is_supported_dataset("ds-evil-20261230")
    assert not is_supported_dataset(None)


def test_viirs_kosong_dan_lookup_statik(tmp_path):
    assets.write_empty_viirs(tmp_path)
    viirs = pd.read_parquet(tmp_path / "viirs/daily.parquet")
    assert len(viirs) == 0 and "ntl_available" in viirs and viirs.ntl_available.dtype == bool
    assert "tidak ada data VIIRS" in json.loads((tmp_path / "viirs/manifest.json").read_text())["note"]
    from feature_matrix.sources import satellite_events  # noqa: F401  (path impor tidak rusak)
    from feature_matrix.prepare_stgnn import satellite_events as events

    frame = viirs.rename(columns={"viirs_cell_id": "source_cell_id", "observed_end_at": "observed_at"})
    frame["scene_id"] = pd.Series(dtype="object")
    assert len(events(frame, "ntl")) == 0
    lookup = assets.write_geoscf_lookup(tmp_path)
    table = pd.read_parquet(lookup)
    assert list(table.columns) == ["gx", "gy", "geoscf_cell_id"] and len(table) > 190_000
    assert set(table.geoscf_cell_id) <= set(range(9))


def test_metrik_pelatihan_pushgateway():
    import metrics_push

    ok = metrics_push.training_samples(status="ok", duration_s=12.5, candidate_registered=True,
                                       loso_val_rmse={"candidate": 30.0, "idw_p1_all": 40.0}, now=1000.0)
    names = {(n, tuple((l or {}).items())): v for n, v, l in ok}
    assert names[("model_training_last_run_status", ())] == 1
    assert names[("model_training_candidate_registered", ())] == 1
    assert names[("model_training_last_success_timestamp_seconds", ())] == 1000.0
    assert names[("model_training_loso_val_rmse", (("model", "candidate"),))] == 30.0
    failed = {n: v for n, v, _ in metrics_push.training_samples(status="failed", duration_s=1, candidate_registered=False)}
    assert failed["model_training_last_run_status"] == 0
    assert "model_training_last_success_timestamp_seconds" not in failed
    ins = {n: v for n, v, _ in metrics_push.training_samples(status="insufficient_data", duration_s=1,
                                                              candidate_registered=False)}
    assert ins["model_training_last_run_status"] == 1 and ins["model_training_insufficient_data"] == 1

    class Session:
        def post(self, url, data, headers, timeout):
            self.url, self.body = url, data.decode()
            return type("R", (), {"raise_for_status": lambda self: None})()

    s = Session()
    assert metrics_push.push_training(status="ok", duration_s=1, candidate_registered=False, url="http://pg:9091/",
                                      session=s)
    assert s.url == "http://pg:9091/metrics/job/model_training" and "model_training_last_run_status 1" in s.body
    assert metrics_push.push_training(status="ok", duration_s=1, candidate_registered=False, url="") is False


def test_laporan_skema_dan_markdown():
    rep = report_mod.new_report("r", started_utc="t", block_days={"test": 14, "val": 7, "min_train": 14},
                                code_revision=None, image=None)
    assert any("failed_step" in p for p in report_mod.validate_report(rep))
    rep["failed_step"] = "S3"
    assert report_mod.validate_report(rep) == []
    assert "Laporan pelatihan terjadwal" in report_mod.render_md(rep)


# --- ekspor ground truth dari PostgreSQL (T3, T11.7) ------------------------------------------------
def test_ekspor_postgres_sama_dengan_konverter_dari_csv_buatan_tangan(db, tmp_path):
    import gzip

    import psycopg

    from spatial_model.pipeline import ground_truth_export as gte

    with db.store():  # membuat skema dan tabel
        pass
    stations = [("u1", "DKI_PM25_01", "S1", "Stasiun 1", "Reference", -6.2, 106.8, "Menteng", "Jakarta Pusat",
                 "Jl. A\nlantai 2", "Pemprov", "2026-12-01T00:00:00Z", "2026-12-03T00:00:00Z", True),
                ("u2", "DKI_PM25_02", "S2", "Stasiun 2", "Sensor", -6.3, 106.9, "Tebet", "Jakarta Selatan",
                 "Jl. B", "", "2026-12-01T00:00:00Z", "2026-12-03T00:00:00Z", False)]
    hours = pd.date_range("2026-12-01T00:30", periods=48, freq="h", tz="UTC")
    obs = [(u, m, ts, 10.0 + i + (j * 3), "" if i % 7 else "x", ts) for j, u in enumerate(("u1", "u2"))
           for m in ("PM25", "NO2") for i, ts in enumerate(hours)]
    with psycopg.connect(db.dsn, autocommit=True) as conn:
        conn.execute(f"SET search_path TO {db.schema}, public")
        for s in stations:
            conn.execute("INSERT INTO station (uuid, kode, initial, name, type, lat, lng, kecamatan, kota, alamat, "
                         "dioperasikan, first_seen_utc, last_seen_utc, active) VALUES "
                         "(%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)", s)
        with conn.cursor() as cur:
            cur.executemany("INSERT INTO observation (station_uuid, metric, ts_utc, value, qc, first_seen_utc) "
                            "VALUES (%s,%s,%s,%s,%s,%s)", obs)

    csv_dir = tmp_path / "csv"
    counts = gte.export_tables(db.dsn, csv_dir, db.schema)
    assert counts == {"station": 2, "observation": len(obs)}
    got_dir = tmp_path / "got"
    conv = gte.converter()
    conv.main(got_dir, [csv_dir])

    # the same data written by hand in the CSV dialect of the Railway dumps
    hand = tmp_path / "hand"
    hand.mkdir()
    hand_st = pd.DataFrame([dict(zip(conv.STATION_COLS, s[:14] + (True,))) for s in stations])
    hand_st["active"] = ["t", "f"]
    hand_st.to_csv(hand / "station.csv.gz", index=False, compression="gzip")
    pd.DataFrame(obs, columns=conv.OBS_COLS).assign(
        ts_utc=lambda d: d.ts_utc.dt.strftime("%Y-%m-%dT%H:%M:%SZ"),
        first_seen_utc=lambda d: d.first_seen_utc.dt.strftime("%Y-%m-%dT%H:%M:%SZ")).to_csv(
        hand / "observation.csv.gz", index=False, compression="gzip")
    want_dir = tmp_path / "want"
    conv.main(want_dir, [hand])

    for name in ("station.parquet", "observation.parquet"):
        pd.testing.assert_frame_equal(pd.read_parquet(got_dir / name), pd.read_parquet(want_dir / name),
                                      check_like=False)
    header = gzip.open(csv_dir / "observation.csv.gz", "rt").readline().strip().split(",")
    assert header == conv.OBS_COLS


def test_kueri_ekspor_memakai_kolom_konverter_dan_timestamp_utc():
    from spatial_model.pipeline import ground_truth_export as gte

    conv = gte.converter()
    station = gte.station_query("ground_truth", conv.STATION_COLS, conv.LON, conv.LAT)
    obs = gte.observation_query("ground_truth", conv.OBS_COLS)
    for col in conv.STATION_COLS:
        assert col in station
    assert "AS in_jakarta_bbox" in station and "106.68" in station and "-6.38" in station
    assert station.count("AT TIME ZONE 'UTC'") == 2 and obs.count("AT TIME ZONE 'UTC'") == 2
    assert "FROM ground_truth.observation" in obs and "ORDER BY" not in obs
    with pytest.raises(ValueError):
        gte.export_tables("postgresql://x", pathlib.Path("unused"), "bad; DROP")
