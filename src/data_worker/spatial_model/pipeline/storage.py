"""S0: kunci run, state, dan tata letak ``training/`` (GCS lewat gcsfuse, diakses sebagai filesystem biasa)."""
from __future__ import annotations

import datetime as dt
import json
import os
import shutil
from dataclasses import dataclass
from pathlib import Path

LOCK_MAX_AGE = dt.timedelta(hours=12)


class RunExists(RuntimeError):
    """``runs/<run_id>/`` sudah ada; run bersifat immutable."""


@dataclass(frozen=True)
class RunPaths:
    root: Path
    run_id: str

    @property
    def run(self) -> Path:
        return self.root / "runs" / self.run_id

    def sub(self, name: str) -> Path:
        return self.run / name

    @property
    def lock(self) -> Path:
        return self.root / "LOCK"

    @property
    def state(self) -> Path:
        return self.root / "state.json"


def _write_json(path: Path, data: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + ".tmp")
    tmp.write_text(json.dumps(data, indent=2, default=str) + "\n", encoding="utf-8")
    os.replace(tmp, path)


def acquire_lock(paths: RunPaths, now: dt.datetime) -> str:
    """``acquired``, ``stale_replaced`` (kunci >= 12 jam ditimpa), atau ``locked`` (kunci aktif; jangan jalan)."""
    def create() -> bool:
        paths.lock.parent.mkdir(parents=True, exist_ok=True)
        try:
            with open(paths.lock, "x", encoding="utf-8") as fh:  # exclusive create: a second starter loses
                json.dump({"run_id": paths.run_id, "started_utc": now.isoformat()}, fh)
        except FileExistsError:
            return False
        except OSError:
            # gcsfuse can report an exclusive-create conflict only when the file is closed. That is a lost race only
            # if a lock exists now; a broken mount (not mounted, read-only, no create permission) must fail loudly.
            if paths.lock.exists():
                return False
            raise
        # Lost a race to replace a stale lock? Then the lock on disk is another run's.
        try:
            return json.loads(paths.lock.read_text(encoding="utf-8")).get("run_id") == paths.run_id
        except (OSError, ValueError):
            return False

    if create():
        return "acquired"
    try:
        started = dt.datetime.fromisoformat(json.loads(paths.lock.read_text(encoding="utf-8"))["started_utc"])
        if started.tzinfo is None:
            started = started.replace(tzinfo=dt.timezone.utc)
        fresh = now - started < LOCK_MAX_AGE
    except (ValueError, KeyError, OSError):
        fresh = False  # a corrupt lock must not block the schedule forever
    if fresh:
        return "locked"
    paths.lock.unlink(missing_ok=True)
    return "stale_replaced" if create() else "locked"


def owns_lock(paths: RunPaths) -> bool:
    """True while ``LOCK`` still names this run (a slower starter may have replaced a lock it judged stale)."""
    try:
        return json.loads(paths.lock.read_text(encoding="utf-8")).get("run_id") == paths.run_id
    except (OSError, ValueError):
        return False


def release_lock(paths: RunPaths) -> None:
    """Hapus kunci milik run ini (kunci run lain tidak disentuh)."""
    try:
        owner = json.loads(paths.lock.read_text(encoding="utf-8")).get("run_id")
    except (OSError, ValueError):
        owner = paths.run_id
    if owner == paths.run_id:
        paths.lock.unlink(missing_ok=True)


def read_state(paths: RunPaths) -> dict | None:
    if not paths.state.exists():
        return None
    return json.loads(paths.state.read_text(encoding="utf-8"))


def write_state(paths: RunPaths, *, dataset_processed: str | None, data_end_utc: str | None, now: dt.datetime,
                railway_base: bool) -> dict:
    state = {"last_success_run_id": paths.run_id, "dataset_processed": dataset_processed,
             "data_end_utc": data_end_utc, "railway_base": railway_base, "updated_utc": now.isoformat()}
    _write_json(paths.state, state)
    return state


def base_dataset(paths: RunPaths, state: dict | None) -> tuple[Path | None, str]:
    """Basis ``dataset_processed``: dari state run sukses terakhir, lalu P2 (``base/dataset_processed``), atau tanpa."""
    if state and state.get("dataset_processed"):
        candidate = paths.root / state["dataset_processed"]
        if candidate.is_dir():
            return candidate, "state"
    p2 = paths.root / "base" / "dataset_processed"
    if p2.is_dir() and any(p2.iterdir()):
        return p2, "base"
    return None, "none"


def railway_csv(paths: RunPaths) -> Path | None:
    """P1: dump CSV ground truth Railway, bila ada."""
    p1 = paths.root / "base" / "railway-ground-truth-csv"
    return p1 if (p1 / "station.csv.gz").is_file() and (p1 / "observation.csv.gz").is_file() else None


def new_run_dir(paths: RunPaths) -> Path:
    if paths.run.exists():
        raise RunExists(f"{paths.run} sudah ada; run immutable")
    paths.run.mkdir(parents=True)
    return paths.run


def copy_tree(src: Path, dst: Path) -> None:
    """Salin folder ke tujuan baru; tujuan yang sudah ada dan berbeda adalah galat (tidak menimpa)."""
    if dst.exists():
        raise FileExistsError(f"{dst} sudah ada")
    shutil.copytree(src, dst)
