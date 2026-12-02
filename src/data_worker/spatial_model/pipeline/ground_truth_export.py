"""S1-S2: ekspor ground truth dari Cloud SQL ke CSV.gz, lalu konversi ke Parquet.

Kolom ekspor persis ``STATION_COLS`` dan ``OBS_COLS`` di ``scripts/dataset_extension/convert_ground_truth_csv.py``,
sehingga konverter membacanya tanpa perubahan (konverter yang mengurutkan; tabel besar tidak diurutkan di DB). Sesi read-only, satu koneksi, streaming (``COPY ... TO STDOUT``) dengan
``statement_timeout`` 10 menit: instans ``db-f1-micro`` dipakai bersama Data Worker. Timestamp ditulis ISO-8601 UTC
(``...Z``). DSN tidak pernah dicatat.
"""
from __future__ import annotations

import gzip
import os
from pathlib import Path

from .assets import load_script

STATEMENT_TIMEOUT_MS = 10 * 60 * 1000
DEFAULT_SCHEMA = "ground_truth"


def converter():
    """Modul konverter (``scripts/dataset_extension`` bukan paket)."""
    return load_script("convert_ground_truth_csv")


def _ts(column: str) -> str:
    return f"to_char({column} AT TIME ZONE 'UTC', 'YYYY-MM-DD\"T\"HH24:MI:SS.US\"Z\"') AS {column}"


def station_query(schema: str, cols: list[str], lon: tuple[float, float], lat: tuple[float, float]) -> str:
    parts = []
    for c in cols:
        if c in ("first_seen_utc", "last_seen_utc"):
            parts.append(_ts(c))
        elif c == "in_jakarta_bbox":  # not stored; same rule as the converter's in_bbox
            parts.append(f"(lng BETWEEN {lon[0]} AND {lon[1]} AND lat BETWEEN {lat[0]} AND {lat[1]}) AS {c}")
        else:
            parts.append(c)
    return f"SELECT {', '.join(parts)} FROM {schema}.station ORDER BY uuid"


def observation_query(schema: str, cols: list[str]) -> str:
    parts = [_ts(c) if c in ("ts_utc", "first_seen_utc") else c for c in cols]
    return f"SELECT {', '.join(parts)} FROM {schema}.observation"


def export_tables(dsn: str, out_dir: Path, schema: str = DEFAULT_SCHEMA) -> dict[str, int]:
    """Tulis ``station.csv.gz`` dan ``observation.csv.gz`` ke ``out_dir``; kembalikan jumlah baris tiap tabel."""
    import psycopg

    if not schema.replace("_", "").isalnum():
        raise ValueError("Nama skema tidak valid")
    conv = converter()
    out_dir = Path(out_dir)
    out_dir.mkdir(parents=True, exist_ok=False)
    queries = {"station": station_query(schema, conv.STATION_COLS, conv.LON, conv.LAT),
               "observation": observation_query(schema, conv.OBS_COLS)}
    counts: dict[str, int] = {}
    with psycopg.connect(dsn, autocommit=False) as conn:
        conn.isolation_level = psycopg.IsolationLevel.REPEATABLE_READ  # counts match the exported snapshot
        conn.read_only = True
        with conn.cursor() as cur:
            cur.execute("SET SESSION CHARACTERISTICS AS TRANSACTION READ ONLY")
            cur.execute(f"SET statement_timeout = {STATEMENT_TIMEOUT_MS}")
            for table, query in queries.items():
                with gzip.open(out_dir / f"{table}.csv.gz", "wb") as fh:
                    with cur.copy(f"COPY ({query}) TO STDOUT WITH CSV HEADER") as copy:
                        for chunk in copy:
                            fh.write(bytes(chunk))
                counts[table] = cur.execute(f"SELECT count(*) FROM {schema}.{table}").fetchone()[0]
        conn.rollback()
    return counts


def export_and_convert(dsn: str, work_csv: Path, out_parquet: Path, base_csv: Path | None,
                       schema: str | None = None) -> dict:
    """S1 + S2. ``base_csv`` (P1, dump Railway) dikonversi lebih dulu; folder belakangan menang pada kunci duplikat."""
    counts = export_tables(dsn, work_csv, schema or os.environ.get("SPKU_DB_SCHEMA", DEFAULT_SCHEMA))
    sources = ([Path(base_csv)] if base_csv else []) + [Path(work_csv)]
    conv = converter()
    conv.main(Path(out_parquet), sources)
    import pandas as pd

    obs = pd.read_parquet(Path(out_parquet) / "observation.parquet", columns=["ts_utc"])
    return {"rows": counts, "railway_base": base_csv is not None, "sources": [str(s) for s in sources],
            "min_ts_utc": obs.ts_utc.min(), "max_ts_utc": obs.ts_utc.max()}
