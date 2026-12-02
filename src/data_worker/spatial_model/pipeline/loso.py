"""S7 dan S8: LOSO kandidat NO2 (XGBoost + koreksi IDW) terhadap IDW p=1 seluruh stasiun, dan laporan IDW PM2.5.

Mengikuti ``docs/experiments/model-comparison-ds-v0.4.0/production_no2/loso_check.py``: setiap fold dilatih dengan
``train(..., family="xgboost")``, baris prediksi val/test seluruh fold digabung (pooled), dan metrik dihitung atas baris
gabungan, bukan rerata metrik fold.

Baseline IDW p=1 seluruh stasiun dihitung pada baris yang persis sama dengan kandidat. ``spatial_features`` selalu
mengecualikan stasiun satu grup dengan baris yang diprediksi, jadi satu hitungan dengan semua stasiun sebagai sumber
sama persis dengan hitungan per fold yang menyembunyikan grup fold itu (tidak ada stasiun grup yang disembunyikan yang
menjadi sensor).
"""
from __future__ import annotations

import json
from collections.abc import Callable
from pathlib import Path

import numpy as np
import pandas as pd

from spatial_model.evaluation.metrics import compute_metrics

SPLITS = ("val", "test")
KEYS = ["hour", "station"]


def _clean(obj):
    if isinstance(obj, dict):
        return {k: _clean(v) for k, v in obj.items()}
    if isinstance(obj, (list, tuple)):
        return [_clean(v) for v in obj]
    if isinstance(obj, (np.floating, float)):
        return None if not np.isfinite(obj) else float(obj)
    if isinstance(obj, np.integer):
        return int(obj)
    return obj


def write_json(path: Path, data) -> None:
    Path(path).write_text(json.dumps(_clean(data), indent=2, default=str) + "\n", encoding="utf-8")


def fold_ids(snapshot: Path, target: str) -> list[int]:
    folds = pd.read_parquet(Path(snapshot) / "splits" / "loso_folds.parquet")
    return sorted(int(f) for f in folds[folds.target == target].fold.unique())


def fold_groups(snapshot: Path, target: str) -> list:
    folds = pd.read_parquet(Path(snapshot) / "splits" / "loso_folds.parquet")
    return sorted(folds[folds.target == target].group_id.unique())


def idw_baseline_tables(snapshot: Path, target: str, groups, panel=None) -> dict[str, pd.DataFrame]:
    """Prediksi IDW p=1 seluruh stasiun dan p=2 k=8 per baris val/test stasiun-jam (kolom hour, station, observed,
    idw_p1_all, idw_p2_k8) untuk stasiun pada ``groups`` (grup yang ditahan di fold LOSO)."""
    from spatial_model.data.features import Panel, spatial_features

    p = panel if panel is not None else Panel(target, snapshot)
    F = spatial_features(p, np.ones(len(p.group), dtype=bool))
    held = np.isin(p.group, list(groups))
    kode = p.stations["kode"].to_numpy()
    tables = {}
    for split in SPLITS:
        rows = (p.period == split)[:, None] & np.isfinite(p.Y) & held[None, :]
        h, i = np.nonzero(rows)
        tables[split] = pd.DataFrame({"hour": h, "station": kode[i], "observed": p.Y[h, i],
                                      "idw_p1_all": F["idw_p1_all"][h, i], "idw_p2_k8": F["idw_p2_k8"][h, i]})
    return tables


def pooled_metrics(observed, predicted) -> dict:
    return compute_metrics(observed, predicted)


def paired_summary(candidate: dict[str, pd.DataFrame], baseline: dict[str, pd.DataFrame]) -> dict:
    """Metrik kandidat dan IDW p=1 seluruh stasiun pada pasangan baris yang sama (keduanya terhingga)."""
    out = {"candidate": {}, "idw_p1_all": {}, "candidate_all_rows": {}}
    for split in SPLITS:
        cand = candidate.get(split)
        base = baseline[split]
        if cand is None or cand.empty:
            empty = compute_metrics([], [])
            out["candidate"][split] = out["idw_p1_all"][split] = out["candidate_all_rows"][split] = empty
            continue
        out["candidate_all_rows"][split] = compute_metrics(cand.observed, cand.predicted)
        merged = cand.merge(base[KEYS + ["idw_p1_all"]], on=KEYS, how="inner")
        ok = np.isfinite(merged.predicted) & np.isfinite(merged.idw_p1_all) & np.isfinite(merged.observed)
        merged = merged[ok]
        out["candidate"][split] = compute_metrics(merged.observed, merged.predicted)
        out["idw_p1_all"][split] = compute_metrics(merged.observed, merged.idw_p1_all)
    return out


def run_candidate_loso(snapshot: Path, out: Path, *, train_fn: Callable | None = None,
                       baseline_fn: Callable | None = None, log: Callable[[str], None] = lambda m: None) -> dict:
    """S7. Menulis ``out/fold-<n>/``, ``out/idw_p1_all/{val,test}_predictions.parquet`` dan ``out/summary.json``."""
    snapshot, out = Path(snapshot), Path(out)
    if train_fn is None:
        from spatial_model.models.lightgbm.train import train as train_fn
    baseline_fn = baseline_fn or idw_baseline_tables
    out.mkdir(parents=True, exist_ok=True)
    folds = fold_ids(snapshot, "no2")
    pooled: dict[str, list[pd.DataFrame]] = {s: [] for s in SPLITS}
    with_labels, unevaluable, per_fold = [], [], {}
    for fold in folds:
        dest = out / f"fold-{fold}"
        train_fn(snapshot, dest, target="no2", fold=int(fold), family="xgboost", seed=42)
        found = {}
        for split in SPLITS:
            path = dest / f"{split}_predictions.parquet"
            if path.is_file():
                table = pd.read_parquet(path)
                pooled[split].append(table)
                found[split] = int(len(table))
        per_fold[str(fold)] = found
        (with_labels if found else unevaluable).append(int(fold))
        log(f"fold {fold}: {found or 'tanpa label val/test'}")
    cand = {s: (pd.concat(parts, ignore_index=True) if parts else None) for s, parts in pooled.items()}
    base = baseline_fn(snapshot, "no2", fold_groups(snapshot, "no2"))
    (out / "idw_p1_all").mkdir(exist_ok=True)
    for split, table in base.items():
        table.rename(columns={"idw_p1_all": "predicted"}).drop(columns=["idw_p2_k8"], errors="ignore") \
            .to_parquet(out / "idw_p1_all" / f"{split}_predictions.parquet", index=False)
    summary = paired_summary(cand, base)
    summary["folds"] = {"total": len(folds), "trained": len(folds), "with_labels": len(with_labels),
                        "unevaluable": unevaluable, "rows_per_fold": per_fold}
    write_json(out / "summary.json", summary)
    return summary


def run_pm25_idw_report(snapshot: Path, out: Path, *, baseline_fn: Callable | None = None) -> dict:
    """S8: LOSO per grup untuk PM2.5, IDW p=1 seluruh stasiun dan IDW p=2 k=8. Hanya pemantauan; tanpa registrasi."""
    out = Path(out)
    out.mkdir(parents=True, exist_ok=True)
    baseline_fn = baseline_fn or idw_baseline_tables
    tables = baseline_fn(Path(snapshot), "pm25", fold_groups(Path(snapshot), "pm25"))
    report = {"idw_p1_all": {}, "idw_p2_k8": {}}
    for split, table in tables.items():
        report["idw_p1_all"][split] = compute_metrics(table.observed, table.idw_p1_all)
        report["idw_p2_k8"][split] = compute_metrics(table.observed, table.idw_p2_k8)
    p1, p2 = report["idw_p1_all"]["val"].get("rmse"), report["idw_p2_k8"]["val"].get("rmse")
    report["note"] = None
    if p1 is not None and p2 is not None and np.isfinite(p1) and np.isfinite(p2) and p2 < p1:
        report["note"] = ("tinjau pilihan PM2.5: IDW p=2 k=8 mengalahkan IDW p=1 seluruh stasiun pada validasi "
                          f"({p2:.2f} vs {p1:.2f}). Tidak ada yang diubah otomatis.")
    write_json(out / "summary.json", report)
    return report
