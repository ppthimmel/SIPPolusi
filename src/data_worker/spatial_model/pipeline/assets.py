"""Berkas statis yang dibutuhkan ``SourceReader`` tetapi tidak dihasilkan backfill (run tanpa basis ``dataset_processed``).

- ``geos-cf/grid100m_geoscf_lookup.parquet``: sel 100 m -> sel GEOS-CF 0,25 derajat. Gambar terhadap sel aktif memakai
  ``feature_matrix.sources.geoscf_cell_ids``, yang didokumentasikan sama dengan lookup TI-AI-01 pada seluruh sel aktif.
- ``viirs/daily.parquet`` kosong dengan skema yang benar dan ``viirs/manifest.json``: VIIRS tidak di-backfill (butuh
  ``EARTHDATA_TOKEN``). Pembaca memperlakukan sumber tanpa baris sebagai tanpa pengamatan: ``ntl`` NaN, mask
  ``ntl_available = 0``.
"""
from __future__ import annotations

import importlib.util
import json
import sys
from pathlib import Path

import pandas as pd

SCRIPTS = Path(__file__).resolve().parents[2] / "scripts" / "dataset_extension"

VIIRS_COLUMNS = {
    "viirs_cell_id": "string", "observation_date_utc": "datetime64[ms, UTC]", "longitude": "float64",
    "latitude": "float64", "ntl": "float32", "ntl_available": "bool", "ntl_gap_filled": "float32",
    "ntl_gap_filled_available": "bool", "latest_high_quality_age_days": "float32",
    "mandatory_quality_flag": "uint8", "cloud_mask": "uint16", "snow_flag": "uint8", "lunar_irradiance": "float32",
    "observed_start_at": "datetime64[ns, UTC]", "observed_end_at": "datetime64[ns, UTC]",
    "produced_at": "datetime64[ns, UTC]"}


def load_script(name: str):
    """Modul di ``scripts/dataset_extension`` (bukan paket), dimuat dari path dengan nama aslinya."""
    if name in sys.modules:
        return sys.modules[name]
    spec = importlib.util.spec_from_file_location(name, SCRIPTS / f"{name}.py")
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    try:
        spec.loader.exec_module(module)
    except BaseException:
        sys.modules.pop(name, None)
        raise
    return module


def write_geoscf_lookup(root: Path) -> Path:
    from feature_matrix.grid import GRID_N, active_cells
    from feature_matrix.sources import geoscf_cell_ids

    cells = active_cells()
    rows = cells.grid_id.str.slice(1, 5).astype(int)
    cols = cells.grid_id.str.slice(7, 11).astype(int)
    lookup = pd.DataFrame({"gx": cols.astype("int16"), "gy": (GRID_N - 1 - rows).astype("int16"),
                           "geoscf_cell_id": geoscf_cell_ids(cells.longitude, cells.latitude).astype("int8")})
    path = Path(root) / "geos-cf" / "grid100m_geoscf_lookup.parquet"
    path.parent.mkdir(parents=True, exist_ok=True)
    lookup.to_parquet(path, index=False)
    return path


def write_empty_viirs(root: Path) -> Path:
    frame = pd.DataFrame({c: pd.Series(dtype=t) for c, t in VIIRS_COLUMNS.items()})
    path = Path(root) / "viirs" / "daily.parquet"
    path.parent.mkdir(parents=True, exist_ok=True)
    frame.to_parquet(path, index=False)
    (path.parent / "manifest.json").write_text(json.dumps({
        "status": "not_backfilled",
        "note": "tidak ada data VIIRS: backfill otomatis tidak mencakup VIIRS (butuh EARTHDATA_TOKEN); "
                "ntl tidak tersedia (ntl_available = 0)",
        "inputs": []}, indent=2) + "\n", encoding="utf-8")
    return path


def write_static_assets(root: Path) -> list[str]:
    write_geoscf_lookup(root)
    write_empty_viirs(root)
    return ["geos-cf/grid100m_geoscf_lookup.parquet", "viirs/daily.parquet", "viirs/manifest.json"]


def basis_data_end(basis: Path) -> pd.Timestamp:
    """Akhir data basis tanpa ``data_end_utc``: jam valid GEOS-CF ``ana`` terakhir + 1 jam."""
    ana = pd.read_parquet(Path(basis) / "geos-cf" / "geoscf_cell_hourly.parquet", columns=["time_window_start"])
    return pd.Timestamp(ana.time_window_start.max()).tz_convert("UTC") + pd.Timedelta(hours=1)
