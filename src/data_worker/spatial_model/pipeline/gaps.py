"""Deteksi jeda pengumpulan ground truth (meniru aturan jeda Railway -> GCP di ds-v0.4.0).

Jeda adalah rangkaian >= ``MIN_GAP_HOURS`` jam UTC berturut-turut tanpa satu pun stasiun yang punya observasi PM25
atau NO2. Label tidak boleh melintasi jeda karena riwayat stasiun L = 24 jam; setiap jeda ``[a, b)`` karena itu
menjadi jendela eksklusi ``[a, b + 24 jam]``.
"""
from __future__ import annotations

from collections.abc import Iterable
from pathlib import Path

import pandas as pd

MIN_GAP_HOURS = 3
HISTORY_HOURS = 24
METRICS = ("PM25", "NO2")

Window = tuple[pd.Timestamp, pd.Timestamp]


def _utc(value) -> pd.Timestamp:
    ts = pd.Timestamp(value)
    return ts.tz_localize("UTC") if ts.tzinfo is None else ts.tz_convert("UTC")


def hours_with_data(observation: pd.DataFrame) -> set[pd.Timestamp]:
    """Jam UTC (awal jam) yang punya >= 1 observasi PM25 atau NO2 dari stasiun mana pun."""
    rows = observation[observation["metric"].isin(METRICS)]
    ts = pd.to_datetime(rows["ts_utc"], utc=True)
    return set(ts.dt.floor("h"))


def read_hours_with_data(observation_parquet: Path | str) -> set[pd.Timestamp]:
    return hours_with_data(pd.read_parquet(observation_parquet, columns=["metric", "ts_utc"]))


def detect_gaps(hours: Iterable[pd.Timestamp], start, end, min_hours: int = MIN_GAP_HOURS) -> list[Window]:
    """Jeda ``[a, b)`` pada ``[start, end)``: rangkaian >= ``min_hours`` jam tanpa data (``hours`` = jam berdata)."""
    start, end = _utc(start).floor("h"), _utc(end).floor("h")
    have = {_utc(h) for h in hours}
    gaps: list[Window] = []
    run_start = None
    for h in pd.date_range(start, end, freq="h", inclusive="left"):
        if h in have:
            if run_start is not None and (h - run_start) >= pd.Timedelta(hours=min_hours):
                gaps.append((run_start, h))
            run_start = None
        elif run_start is None:
            run_start = h
    if run_start is not None and (end - run_start) >= pd.Timedelta(hours=min_hours):
        gaps.append((run_start, end))
    return gaps


def gap_exclude_windows(gaps: Iterable[Window]) -> list[Window]:
    """``[a, b)`` -> ``[a, b + 24 jam]``: sisa 24 jam karena riwayat label tidak boleh melintasi jeda."""
    return [(a, b + pd.Timedelta(hours=HISTORY_HOURS)) for a, b in gaps]


def merge_windows(windows: Iterable[Window]) -> list[Window]:
    """Gabungkan jendela yang tumpang tindih atau bersentuhan; hasil terurut."""
    merged: list[list[pd.Timestamp]] = []
    for a, b in sorted((_utc(a), _utc(b)) for a, b in windows):
        if merged and a <= merged[-1][1]:
            merged[-1][1] = max(merged[-1][1], b)
        else:
            merged.append([a, b])
    return [(a, b) for a, b in merged]
