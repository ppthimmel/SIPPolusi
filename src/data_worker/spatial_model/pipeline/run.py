"""Orkestrasi S0-S12: pelatihan terjadwal NO2 sampai alias ``candidate`` (tidak pernah ``production``).

Setiap langkah dicatat sebagai satu baris log JSON. Kegagalan langkah mana pun menghentikan run dan menulis
``report.json`` berstatus ``failed``. ``insufficient_data`` dan ``no_candidate`` bukan kegagalan (exit 0).
"""
from __future__ import annotations

import datetime as dt
import logging
import os
import re
import tempfile
import time
from dataclasses import dataclass
from pathlib import Path

from connectors.http import scrub
from log_config import log_event, redact, secret_values

from . import config_gen, gates as gates_mod, report as report_mod, steps, storage
from .config_gen import InsufficientData
from .gaps import detect_gaps, gap_exclude_windows
from .steps import StepFailed

log = logging.getLogger("spatial_model.pipeline")


@dataclass
class Options:
    root: str = "/bucket/training"
    run_id: str | None = None
    dry_run: bool = False
    no_register: bool = False
    skip_backfill: bool = False
    work_dir: str | None = None
    mlflow_root: str = "/mlflow-bucket"
    test_days: int = config_gen.DEFAULT_TEST_DAYS
    val_days: int = config_gen.DEFAULT_VAL_DAYS
    min_train_days: int = config_gen.DEFAULT_MIN_TRAIN_DAYS
    force_register_for_test: bool = False


def _safe(exc: BaseException) -> str:
    """Pesan galat tanpa kredensial dan tanpa query URL bertanda tangan."""
    return redact(scrub(f"{type(exc).__name__}: {exc}"), secret_values(os.environ))[:2000]


class _Steps:
    """Mencatat setiap langkah (log JSON satu baris + ``report["steps"]``) dan mengubah galat menjadi StepFailed."""

    def __init__(self, report: dict):
        self.report = report

    def _record(self, name: str, status: str, seconds: float, **extra) -> None:
        entry = {"step": name, "status": status, "seconds": round(seconds, 1), **extra}
        self.report["steps"].append(entry)
        log_event(log, "training_step", logging.ERROR if status == "failed" else logging.INFO, **entry)

    def run(self, name: str, fn, *args, **kwargs):
        t0 = time.time()
        try:
            result = fn(*args, **kwargs)
        except InsufficientData:
            self._record(name, "insufficient_data", time.time() - t0)
            raise
        except BaseException as exc:
            message = _safe(exc)
            self._record(name, "failed", time.time() - t0, error=message)
            raise StepFailed(name, message) from exc
        self._record(name, "ok", time.time() - t0)
        return result

    def skip(self, name: str, why: str) -> None:
        self._record(name, "skipped", 0.0, reason=why)


def _revision() -> tuple[str | None, str | None]:
    return (os.environ.get("GIT_SHA") or os.environ.get("IMAGE_TAG") or None, os.environ.get("IMAGE") or None)


def run_training_job(opts: Options, *, now: dt.datetime | None = None) -> tuple[dict, int]:
    """Jalankan satu run. Mengembalikan ``(report, exit_code)``."""
    if opts.force_register_for_test and not steps.tracking_is_localhost():
        raise SystemExit("--force-register-for-test hanya diterima bila MLFLOW_TRACKING_URI mengarah ke localhost")
    now = now or config_gen.now_utc()
    run_id = opts.run_id or f"{now:%Y%m%dT%H%MZ}"
    if not re.fullmatch(r"[A-Za-z0-9._-]{1,64}", run_id) or run_id in (".", ".."):
        raise SystemExit(f"run_id tidak valid: {run_id!r}")
    paths = storage.RunPaths(Path(opts.root), run_id)
    revision, image = _revision()
    report = report_mod.new_report(
        run_id, started_utc=now.isoformat(), code_revision=revision, image=image,
        block_days={"test": opts.test_days, "val": opts.val_days, "min_train": opts.min_train_days})
    started = time.time()
    if opts.work_dir:  # big temporary files (registration download, serving fit) go here instead of memory-backed /tmp
        Path(opts.work_dir).mkdir(parents=True, exist_ok=True)
        tempfile.tempdir = opts.work_dir
    try:
        lock = storage.acquire_lock(paths, now)
    except Exception as exc:  # broken mount or missing permission: fail visibly (status and metric), not a silent skip
        report["status"], report["failed_step"], report["error"] = "failed", "S0", _safe(exc)
        report["finished_utc"] = config_gen.now_utc().isoformat()
        _finish(opts, paths, report, None, now, time.time() - started, created=False)
        return report, 1
    if lock == "locked":
        report["status"], report["finished_utc"] = "skipped_locked", config_gen.now_utc().isoformat()
        log_event(log, "training_skipped_locked", run_id=run_id)
        return report, 0
    if lock == "stale_replaced":
        report["warnings"].append("kunci lama (>= 12 jam) ditimpa")
        log_event(log, "training_stale_lock_replaced", logging.WARNING, run_id=run_id)
    journal = _Steps(report)
    state_update: dict | None = None
    try:
        try:
            state_update = _run(opts, paths, now, report, journal)
        except InsufficientData as exc:
            report["status"], report["insufficient_data"] = "insufficient_data", exc.info
            state_update = report.pop("_state_update", None)
        except StepFailed as exc:
            report["status"], report["failed_step"], report["error"] = "failed", exc.step, exc.message
        except BaseException as exc:  # a failure outside any step (for example S0)
            step = "orchestration" if report.get("_created") else "S0"
            report["status"], report["failed_step"], report["error"] = "failed", step, _safe(exc)
        report.pop("_state_update", None)
        created = report.pop("_created", False)
        report["finished_utc"] = config_gen.now_utc().isoformat()
        _finish(opts, paths, report, state_update, now, time.time() - started, created=created)
    finally:
        storage.release_lock(paths)
    return report, 1 if report["status"] == "failed" else 0


def _run(opts: Options, paths: storage.RunPaths, now: dt.datetime, report: dict, journal: _Steps) -> dict | None:
    """S0-S10. Mengembalikan pembaruan state (``dataset_processed``, ``data_end_utc``) atau None."""
    journal.run("S0", storage.new_run_dir, paths)
    report["_created"] = True  # this run owns runs/<run_id>/ from here on
    state = storage.read_state(paths)
    base_csv = storage.railway_csv(paths)
    if state and state.get("railway_base") is not None and bool(state["railway_base"]) != (base_csv is not None):
        # The label range moved (Railway dump added or removed): a basis built for the old range lacks its features.
        report["warnings"].append("railway_base berubah sejak run sukses terakhir; basis dari state diabaikan "
                                  "(backfill penuh, atau basis base/dataset_processed bila ada)")
        state = None
    base, base_kind = storage.base_dataset(paths, state)
    report["railway_base"] = base_csv is not None
    if base_csv is None:
        report["warnings"].append("railway_base: false; ground truth hanya dari GCP (mulai 15 November 2026)")
    template, _ = config_gen.load_template()

    gt = journal.run("S1-S2", steps.ground_truth, paths, base_csv)
    first_obs, last_obs, hours = steps.observation_range(paths.sub("ground_truth"))
    if last_obs < config_gen._utc(now) - dt.timedelta(days=2):
        raise StepFailed("S2", "ground truth GCP tidak mutakhir")
    report["ground_truth"] = {k: gt[k] for k in ("rows", "railway_base")}
    scope = config_gen.plan_scope(template, run_time=now, first_obs=first_obs, last_obs=last_obs,
                                  railway_base=base_csv is not None)

    state_update = {"dataset_processed": state.get("dataset_processed") if state else None,
                    "data_end_utc": state.get("data_end_utc") if state else None,
                    "railway_base": base_csv is not None}
    if scope.end_window <= scope.first_window and base is None:
        journal.skip("S3", "rentang label kosong")
        journal.skip("S4", "rentang label kosong")
        backfill = {"dataset_dir": None}
    else:
        backfill = journal.run("S3-S4", steps.run_backfill, paths, scope, base,
                           state if base_kind == "state" else None, skip=opts.skip_backfill)
        report["backfill"] = {k: backfill[k] for k in ("seconds", "seconds_by_source", "overlap_identical")}
        report["warnings"] += backfill.get("warnings", [])
    dataset_dir = backfill.get("dataset_dir")
    if dataset_dir is not None:
        state_update["dataset_processed"] = Path(dataset_dir).resolve().relative_to(paths.root.resolve()).as_posix()
        if not backfill.get("skipped"):  # nothing was fetched when the basis was used as it is
            state_update["data_end_utc"] = config_gen.fmt(scope.end_window)
        elif base_kind != "state":  # the old end time belongs to a basis that is no longer the one used
            state_update["data_end_utc"] = None
    report["_state_update"] = state_update

    def plan():
        found = gap_exclude_windows(detect_gaps(hours, scope.first_window, scope.end_window))
        return config_gen.generate_config(config_gen.TEMPLATE, run_id=paths.run_id, scope=scope, gap_windows=found,
                                          test_days=opts.test_days, val_days=opts.val_days,
                                          min_train_days=opts.min_train_days)

    text, info = journal.run("S5", plan)
    config_path = paths.sub("config.toml")
    config_path.write_text(text, encoding="utf-8")
    report["dataset_version"] = info["dataset_version"]
    report["data_range"] = {k: info[k] for k in ("first_window", "end_window", "exclude_windows", "blocks")}

    snap = journal.run("S6", steps.snapshot, paths, config_path, dataset_dir)
    report["snapshot"] = {k: snap[k] for k in ("counts", "leakage_passed", "checksums_sha256")}
    snapshot_dir = Path(snap["path"])

    summary = journal.run("S7", steps.candidate_loso, paths, snapshot_dir)
    report["loso"] = {"candidate": summary["candidate"], "idw_p1_all": summary["idw_p1_all"],
                      "candidate_all_rows": summary.get("candidate_all_rows"),
                      "folds_with_labels": summary["folds"]["with_labels"], "folds": summary["folds"]}
    report["pm25_idw"] = journal.run("S8", steps.pm25_report, paths, snapshot_dir)
    if report["pm25_idw"].get("note"):
        report["warnings"].append(report["pm25_idw"]["note"])

    def evaluate():
        values = gates_mod.evaluate_gates(leakage_passed=snap["leakage_passed"], loso=summary)
        return values, gates_mod.decide(values)

    gate_values, decision = journal.run("S9", evaluate)
    report["gates"] = gate_values
    report["warnings"] += gates_mod.test_warnings(summary)
    if opts.force_register_for_test:
        decision = "register_candidate"
        report["warnings"].append("--force-register-for-test: gerbang dilewati (hanya stack lokal)")
    report["decision"] = decision

    if decision != "register_candidate":
        journal.skip("S10", "tidak ada kandidat (gerbang tidak lolos)")
    elif opts.dry_run or opts.no_register:
        journal.skip("S10", "--dry-run" if opts.dry_run else "--no-register")
    else:
        package = journal.run("S10", _package_and_register, opts, paths, snapshot_dir, report)
        if package is False:
            report["decision"] = "no_candidate"
    report["status"] = "ok"
    return state_update


def _package_and_register(opts: Options, paths: storage.RunPaths, snapshot_dir: Path, report: dict):
    """S10. Mengembalikan False bila paket gagal validasi (G4); galat lain menggagalkan langkah."""
    package = steps.build_package(paths, snapshot_dir)
    report["gates"]["G4"] = {"pass": package["valid"], "value": package["valid"], "threshold": True,
                             "error": package["error"]}
    if not package["valid"]:
        report["warnings"].append(f"G4 gagal: paket tidak lolos validasi ({package['error']}); tidak didaftarkan")
        return False
    if opts.force_register_for_test:  # local stack only (checked at start): no bucket staging
        result = steps.register_local_directory(Path(package["bundle"]))
    else:
        prefix = steps.stage_bundle(Path(package["bundle"]), Path(opts.mlflow_root), package["model_version"])
        result = steps.register(prefix, workdir=opts.work_dir)
    report["registration"] = {"name": result.get("name"), "version": result.get("version"),
                              "aliases": result.get("aliases"), "model_version": package["model_version"],
                              "status": result.get("status")}
    return True


def _finish(opts: Options, paths: storage.RunPaths, report: dict, state_update: dict | None, now: dt.datetime,
            duration: float, created: bool = True) -> None:
    """S11-S12: laporan, state (hanya bila sukses dan bukan dry-run), dan metrik."""
    if state_update is not None and not storage.owns_lock(paths):
        report["warnings"].append("LOCK bukan milik run ini lagi (diganti run lain); state.json tidak diperbarui")
        state_update = None
    problems = report_mod.validate_report(report)
    if problems:
        report["warnings"].append("skema laporan: " + "; ".join(problems))
    try:
        if created:  # S0 failed: runs/<run_id>/ may be someone else's; never write into it
            report_mod.write_report(paths.run, report)
    except OSError as exc:
        log_event(log, "training_report_write_failed", logging.ERROR, error=_safe(exc))
    if report["status"] in ("ok", "insufficient_data") and not opts.dry_run and state_update is not None:
        storage.write_state(paths, dataset_processed=state_update["dataset_processed"],
                            data_end_utc=state_update["data_end_utc"], now=now,
                            railway_base=state_update["railway_base"])
    if opts.dry_run:
        return
    from metrics_push import push_training

    loso = report.get("loso") or {}
    rmse = {"candidate": ((loso.get("candidate") or {}).get("val") or {}).get("rmse"),
            "idw_p1_all": ((loso.get("idw_p1_all") or {}).get("val") or {}).get("rmse")}
    push_training(status=report["status"], duration_s=duration,
                  candidate_registered=bool(report.get("registration")) and report["decision"] == "register_candidate",
                  loso_val_rmse=rmse if loso else None)
