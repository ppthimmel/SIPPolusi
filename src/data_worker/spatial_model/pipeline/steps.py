"""Implementasi langkah S1-S10. Setiap langkah memanggil fungsi yang sudah ada; logikanya tidak disalin.

Dipisahkan dari ``run.py`` agar orkestrasi dapat diuji dengan langkah yang di-mock.
"""
from __future__ import annotations

import filecmp
import hashlib
import json
import os
import shutil
import time
from pathlib import Path
from urllib.parse import urlsplit

import pandas as pd

from . import assets, gaps as gaps_mod, loso
from .config_gen import Scope
from .ground_truth_export import export_and_convert
from .storage import RunPaths, copy_tree

#: Lookback per sumber untuk run tanpa basis: fitur diambil as-of dan butuh riwayat sebelum label pertama.
LOOKBACK_DAYS = {"geoscf_ana": 3, "geoscf_fcst": 3, "open_meteo": 3, "sentinel5p": 10, "landsat": 200}
SOURCE_GROUP = {"geoscf_ana": 0, "geoscf_fcst": 1, "open_meteo": 2, "sentinel5p": 2, "landsat": 3}
#: Run dengan basis: tumpang tindih 3 hari dengan data basis, dibandingkan oleh merge_backfill.
OVERLAP_DAYS = 3
OVERLAP_FILES = {"geoscf_ana": "geos-cf/geoscf_cell_hourly.parquet",
                 "geoscf_fcst": "geos-cf/geoscf_fcst_cell_hourly.parquet",
                 "open_meteo": "open_meteo/hourly.parquet", "sentinel5p": "sentinel5p/observations.parquet"}


class StepFailed(RuntimeError):
    def __init__(self, step: str, message: str):
        super().__init__(message)
        self.step, self.message = step, message


def _ts(ts) -> str:
    return pd.Timestamp(ts).tz_convert("UTC").strftime("%Y-%m-%dT%H:%MZ")


# S1-S2 ---------------------------------------------------------------------------------
def ground_truth(paths: RunPaths, base_csv: Path | None) -> dict:
    dsn = os.environ.get("DATABASE_URL")
    if not dsn:
        raise RuntimeError("DATABASE_URL tidak diatur")
    return export_and_convert(dsn, paths.sub("ground-truth-gcp-csv"), paths.sub("ground_truth"), base_csv)


def observation_range(ground_truth_dir: Path) -> tuple[pd.Timestamp, pd.Timestamp, set]:
    obs = pd.read_parquet(Path(ground_truth_dir) / "observation.parquet", columns=["metric", "ts_utc"])
    ts = pd.to_datetime(obs.ts_utc, utc=True)
    return ts.min(), ts.max(), gaps_mod.hours_with_data(obs)


# S3-S4 ---------------------------------------------------------------------------------
def _backfill_main(argv: list[str]) -> int:
    return assets.load_script("backfill_features").main(argv)


def run_backfill(paths: RunPaths, scope: Scope, base: Path | None, state: dict | None, *, skip: bool) -> dict:
    """Mengembalikan ``{"dataset_dir", "seconds", "seconds_by_source", "overlap_identical", "merged", ...}``."""
    out = {"seconds": 0.0, "seconds_by_source": {}, "overlap_identical": None, "merged": False, "warnings": []}
    if skip:
        if base is None:
            raise RuntimeError("--skip-backfill butuh basis dataset_processed (state.json atau base/)")
        return out | {"dataset_dir": base, "skipped": True}
    end = scope.end_window
    t0 = time.time()
    if base is None:
        dest = paths.sub("dataset_processed")
        for source, days in LOOKBACK_DAYS.items():
            start = scope.first_window - pd.Timedelta(days=days)
            s0 = time.time()
            status = _backfill_main(["--start", _ts(start), "--end", _ts(end), "--out", str(dest),
                                     "--group", str(SOURCE_GROUP[source]), "--only", source])
            out["seconds_by_source"][source] = round(time.time() - s0, 1)
            if status:
                raise RuntimeError(f"backfill {source} gagal (lihat {dest}/reports/{source}.json)")
        out["static_assets"] = assets.write_static_assets(dest)
        out["dataset_dir"] = dest
    else:
        data_end = pd.Timestamp(state["data_end_utc"]) if state and state.get("data_end_utc") else \
            assets.basis_data_end(base)
        data_end = data_end.tz_convert("UTC") if data_end.tzinfo else data_end.tz_localize("UTC")
        start = data_end - pd.Timedelta(days=OVERLAP_DAYS)
        if end <= start:
            return out | {"dataset_dir": base, "skipped": True, "reason": "tidak ada data baru di luar basis"}
        back = paths.sub("backfill")
        s0 = time.time()
        if _backfill_main(["--start", _ts(start), "--end", _ts(end), "--out", str(back), "--all"]):
            raise RuntimeError(f"backfill gagal (lihat {back}/reports/)")
        out["seconds_by_source"]["all"] = round(time.time() - s0, 1)
        merged = paths.sub("dataset_processed")
        assets.load_script("merge_backfill").main(base, back, merged)
        out["dataset_dir"], out["merged"] = merged, True
        out["overlap_identical"], out["warnings"] = overlap_check(merged / "BACKFILL_MANIFEST.json")
    out["seconds"] = round(time.time() - t0, 1)
    return out


def overlap_check(manifest_path: Path) -> tuple[dict, list[str]]:
    """Bandingkan overlap dari ``BACKFILL_MANIFEST.json``. Berbeda = peringatan, bukan kegagalan."""
    files = json.loads(Path(manifest_path).read_text(encoding="utf-8")).get("files", {})
    identical, warnings = {}, []
    for source, rel in OVERLAP_FILES.items():
        info = files.get(rel)
        if not info or "skipped" in info:
            identical[source] = None
            continue
        same = True
        for col, value in info.items():
            if isinstance(value, dict):
                same &= value.get("max_abs_diff", 0) == 0 and value.get("mismatched_nan", 0) == 0 \
                        and value.get("unequal", 0) == 0
        identical[source] = bool(same)
        if not same:
            warnings.append(f"overlap {source} tidak identik dengan basis (lihat BACKFILL_MANIFEST.json)")
    return identical, warnings


# S6 ------------------------------------------------------------------------------------
def snapshot(paths: RunPaths, config_path: Path, dataset_dir: Path) -> dict:
    from spatial_model.data.snapshot.build import build_snapshot, verify_checksums

    out = paths.sub("snapshot")
    manifest = build_snapshot(paths.sub("ground_truth"), out, config_path, dataset_dir)
    bad = verify_checksums(out)
    if bad:
        raise RuntimeError(f"checksum snapshot tidak cocok: {bad[:3]}")
    return {"counts": manifest.get("counts"), "leakage_passed": bool(manifest["leakage"]["passed"]),
            "leakage_checks": manifest["leakage"].get("checks"),
            "checksums_sha256": hashlib.sha256((out / "CHECKSUMS.sha256").read_bytes()).hexdigest(),
            "version": manifest["version"], "path": str(out)}


# S7-S8 ---------------------------------------------------------------------------------
def candidate_loso(paths: RunPaths, snapshot_dir: Path, log=lambda m: None) -> dict:
    return loso.run_candidate_loso(snapshot_dir, paths.sub("loso"), log=log)


def pm25_report(paths: RunPaths, snapshot_dir: Path) -> dict:
    return loso.run_pm25_idw_report(snapshot_dir, paths.sub("pm25_idw"))


# S10 -----------------------------------------------------------------------------------
def build_package(paths: RunPaths, snapshot_dir: Path) -> dict:
    """Serving fit + package + validasi (G4). Mengembalikan ``{"valid", "bundle", "model_version", "error"}``."""
    from spatial_model.artifacts.model_package import PackageError
    from spatial_model.artifacts.packaging import package_bundle, verify_package
    from spatial_model.models.lightgbm.train import train

    bundle = Path(train(snapshot_dir, paths.sub("serving"), target="no2", family="xgboost", seed=42))
    model_version = package_bundle(bundle)["model_version"]
    try:
        verify_package(bundle, "no2")
    except (ValueError, PackageError) as exc:
        return {"valid": False, "bundle": str(bundle), "model_version": model_version, "error": str(exc)}
    return {"valid": True, "bundle": str(bundle), "model_version": model_version, "error": None}


def _same_tree(a: Path, b: Path) -> bool:
    cmp = filecmp.dircmp(a, b)
    if cmp.left_only or cmp.right_only or cmp.funny_files:
        return False
    if not all(filecmp.cmp(a / f, b / f, shallow=False) for f in cmp.common_files):
        return False
    return all(_same_tree(a / d, b / d) for d in cmp.common_dirs)


def stage_bundle(bundle: Path, mlflow_root: Path, model_version: str) -> str:
    """Salin bundle ke ``<mlflow_root>/artifacts/incoming/spatial/no2/<model_version>/``; tidak menimpa."""
    prefix = f"incoming/spatial/no2/{model_version}"
    dest = Path(mlflow_root) / "artifacts" / prefix
    if dest.exists():
        if not _same_tree(Path(bundle), dest):
            raise FileExistsError(f"{dest} sudah ada dan isinya berbeda; tidak ditimpa")
    else:
        dest.parent.mkdir(parents=True, exist_ok=True)
        shutil.copytree(bundle, dest)
    return prefix + "/"


def register(prefix: str, *, workdir: str | None = None) -> dict:
    """Registrasi dengan alias ``candidate`` lewat ``register_from_bucket``; ``production`` tidak pernah disentuh."""
    from spatial_model.artifacts.staged import register_from_bucket

    return register_from_bucket(prefix, workdir=workdir)


def register_local_directory(bundle: Path) -> dict:
    """Uji lokal (``--force-register-for-test``): ``register_directory`` pada stack lokal, tanpa ``promote``."""
    from spatial_model.artifacts.staged import register_directory

    return register_directory(Path(bundle), promote=False)


def tracking_is_localhost(uri: str | None = None) -> bool:
    uri = uri if uri is not None else os.environ.get("MLFLOW_TRACKING_URI", "")
    host = urlsplit(uri).hostname or ""
    return host in ("localhost", "127.0.0.1", "::1") or host.endswith(".localhost")
