"""Estimator confidence score (Dokumen Desain Tabel 3.8, PF-12, UT-SDM-06).

Confidence follows the expected error, not the method that made the estimate. Every pollutant and estimation
source has a held-out (LOSO) RMSE per band of distance to the nearest ground sensor
(``configs/confidence.json``, from ``docs/experiments/confidence-calibration-ds-v0.4.0``). Per cell:

    e = RMSE(pollutant, source, band(d)) / mean_observed(pollutant)
    c = interp(e, [0, high_max, low_min, zero_at], [1, 0.7, 0.4, 0])

so the category boundaries of Subbab 3.1 (low < 0.4 ≤ medium < 0.7 ≤ high) fall exactly on the relative errors the
team accepts (``thresholds``; provisional). Beyond the largest calibrated distance the score decays by
exp(−(d − d_max) / L): the data say nothing there. No sensor (d infinite) or no estimate gives 0.

The bands never let error fall with distance (calibration pools violators), so c does not rise with distance.
IDW is calibrated per parameter set (``idw_p2_k8``, ``idw_p1_all``): the grid's plain ``idw`` (the fallback) is
looked up under the fallback's actual power and neighbours, so a fallback configured differently is not scored
with another estimator's error. A source or IDW configuration without calibration gets the worst calibrated
error of its pollutant. The cell score stored on roads is the minimum
over pollutants with an estimate, because the exposure index combines both.
"""

from __future__ import annotations

import functools
import hashlib
import json
from pathlib import Path

import numpy as np

CONFIG = Path(__file__).resolve().parents[1] / "configs" / "confidence.json"
POLLUTANTS = ("pm25", "no2")


@functools.lru_cache(maxsize=4)
def load_policy(path: str | Path = CONFIG) -> dict:
    raw = Path(path).read_bytes()
    policy = json.loads(raw)
    t = policy["thresholds"]
    if not 0 < t["high_max"] < t["low_min"] < t["zero_at"]:
        raise ValueError("confidence thresholds must satisfy 0 < high_max < low_min < zero_at")
    for pollutant, item in policy["pollutants"].items():
        for source, bands in item["sources"].items():
            starts = [b["min_m"] for b in bands]
            errors = [b["rmse"] for b in bands]
            if starts[0] != 0 or starts != sorted(starts) or errors != sorted(errors):
                raise ValueError(f"bands of {pollutant}/{source} must start at 0 with non-decreasing error")
    policy["sha256"] = hashlib.sha256(raw).hexdigest()
    return policy


def score_from_error(relative_error, thresholds: dict) -> np.ndarray:
    """Relative error → score; high_max ↦ 0.7 and low_min ↦ 0.4 (the category boundaries)."""
    e = np.asarray(relative_error, dtype=float)
    x = [0.0, thresholds["high_max"], thresholds["low_min"], thresholds["zero_at"]]
    return np.where(np.isfinite(e), np.interp(e, x, [1.0, 0.7, 0.4, 0.0]), 0.0)


def idw_key(power, neighbors) -> str:
    """Calibration key of an IDW parameter set: ``idw_p2_k8``, ``idw_p1_all`` (neighbours ≤ 0 = every station)."""
    return f"idw_p{float(power):g}_" + ("all" if int(neighbors) <= 0 else f"k{int(neighbors)}")


def calibration_sources(sources, idw_settings: dict | None):
    """Grid source names → calibration keys; plain ``idw`` becomes the fallback's parameter key."""
    sources = np.asarray(sources, dtype=object)
    if idw_settings is None:
        return sources
    return np.where(sources == "idw", idw_key(idw_settings["power"], idw_settings["neighbors"]), sources)


def expected_error(pollutant: str, source, nearest_station_m, policy: dict | None = None) -> np.ndarray:
    """Held-out RMSE per cell for ``source`` (one name, or one per cell) at distance ``nearest_station_m``."""
    policy = policy or load_policy()
    if pollutant not in policy["pollutants"]:
        raise ValueError(f"pollutant tidak dikenal: {pollutant!r}")
    item = policy["pollutants"][pollutant]
    d = np.asarray(nearest_station_m, dtype=float)
    sources = np.broadcast_to(np.asarray(source, dtype=object), d.shape)
    worst = max(b[-1]["rmse"] for b in item["sources"].values())
    out = np.full(d.shape, worst)
    for name in set(sources.ravel().tolist()):
        bands = item["sources"].get(name)
        if bands is None:
            continue
        pick = sources == name
        k = np.searchsorted([b["min_m"] for b in bands], np.where(np.isfinite(d[pick]), d[pick], 0.0), side="right") - 1
        out[pick] = np.asarray([b["rmse"] for b in bands])[np.clip(k, 0, len(bands) - 1)]
    return out


def estimate_confidence(pollutant: str, source, nearest_station_m, policy: dict | None = None) -> np.ndarray:
    """Confidence score per cell on [0, 1] for one pollutant."""
    policy = policy or load_policy()
    item = policy["pollutants"].get(pollutant)
    if item is None:
        raise ValueError(f"pollutant tidak dikenal: {pollutant!r}")
    d = np.asarray(nearest_station_m, dtype=float)
    d = np.where(np.isfinite(d), np.maximum(d, 0.0), np.inf)
    score = score_from_error(expected_error(pollutant, source, d, policy) / item["mean_observed"], policy["thresholds"])
    beyond = np.maximum(d - item["max_calibrated_m"], 0.0)
    with np.errstate(invalid="ignore"):
        score = score * np.exp(-beyond / policy["extrapolation_length_scale_m"])
    return np.clip(np.where(np.isfinite(d), score, 0.0), 0.0, 1.0)


def grid_confidence(grid, idw_settings: dict, policy: dict | None = None) -> dict[str, np.ndarray]:
    """Per-pollutant scores and the combined cell score (minimum over pollutants with an estimate).

    ``grid`` needs ``<pollutant>_ugm3``, ``<pollutant>_source`` and ``<pollutant>_nearest_station_m``
    (``nearest_station_m`` is used when the per-pollutant column is missing). ``idw_settings`` holds the fallback's
    ``power`` and ``neighbors``.
    """
    policy = policy or load_policy()
    out, parts = {}, []
    for pollutant in POLLUTANTS:
        distance = grid.get(f"{pollutant}_nearest_station_m", grid["nearest_station_m"])
        sources = calibration_sources(grid[f"{pollutant}_source"].to_numpy(), idw_settings)
        score = estimate_confidence(pollutant, sources, distance.to_numpy(), policy)
        score = np.where(np.isfinite(grid[f"{pollutant}_ugm3"].to_numpy(dtype=float)), score, np.nan)
        out[pollutant] = score
        parts.append(score)
    stacked = np.vstack(parts)
    any_estimate = np.isfinite(stacked).any(axis=0)
    out["combined"] = np.where(any_estimate, np.nanmin(np.where(any_estimate, stacked, 0.0), axis=0), 0.0)
    return out


def policy_identity(policy: dict | None = None) -> dict:
    """Small, stable description recorded in run manifests and the model version hash."""
    policy = policy or load_policy()
    return dict(status=policy["status"], method="loso_rmse_by_distance_band", dataset=policy["dataset"],
                thresholds=policy["thresholds"], config_sha256=policy["sha256"])


def confidence_distribution(scores) -> dict:
    """Sebaran confidence score untuk RunSummary: kuantil dan jumlah per kategori Subbab 3.1."""
    s = np.asarray(scores, dtype=float)
    s = s[np.isfinite(s)]
    if len(s) == 0:
        return {"n": 0}
    q = np.quantile(s, [0.0, 0.25, 0.5, 0.75, 1.0])
    return {
        "n": int(len(s)),
        "min": float(q[0]), "p25": float(q[1]), "median": float(q[2]), "p75": float(q[3]), "max": float(q[4]),
        "mean": float(s.mean()),
        "low_lt_0_4": int((s < 0.4).sum()),
        "medium_0_4_to_0_7": int(((s >= 0.4) & (s < 0.7)).sum()),
        "high_ge_0_7": int((s >= 0.7).sum()),
    }
