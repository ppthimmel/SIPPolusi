"""Held-out error per pollutant, estimation source and distance band (LOSO, ds-v0.4.0).

Writes the band table the Worker's confidence score reads (``spatial_model/configs/confidence.json``), keeping its
``thresholds`` and ``extrapolation_length_scale_m`` (the team's choice) as they are.

* Rows: every labelled val/test station-hour of a LOSO group (the station is hidden; its own group never serves as
  a source), as in the model comparison.
* Distance: ``nn_dist``, the nearest station with a label that hour outside the hidden group. This is what the
  Worker records per pollutant as ``<pollutant>_nearest_station_m``.
* ``idw_p2_k8``: IDW p=2 k=8, the Worker fallback with its default settings. ``idw_p1_all``: IDW p=1 over every station, the PM2.5 production
  estimate (best PM2.5 LOSO model on ds-v0.4.0). Computed once with every station allowed: ``spatial_features``
  already drops the target's own group, so the hidden station's features equal those of its LOSO fold.
* NO2 learned models: the repository-code LOSO predictions of ``no2_loso_investigation/controlled.py`` (CPU, 5 seeds,
  pooled), ``XGBoost + IDW corr`` → ``idw_xgboost_residual`` and ``LightGBM`` → ``lightgbm``.
* Bands: start from EDGES_M; a band with fewer than MIN_ROWS unique station-hours or MIN_GROUPS station groups is
  merged into its neighbour; then adjacent bands are pooled wherever the error falls with distance
  (pool-adjacent-violators), so the error never decreases with distance (the design asks for a confidence that
  does not rise with distance). On NO2 the near stations are the high-concentration LCS group, so this pools to
  one band per source.
* Val and test rows are both used. Validation picked the NO2 model, so its errors are slightly optimistic.

Usage (repository root):
    python docs/experiments/confidence-calibration-ds-v0.4.0/calibrate.py <ds-v0.4.0 snapshot> \
        <controlled output dir with repo_cpu_predictions.parquet> <out dir>
"""
import json
import sys
from pathlib import Path

import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT / "src/data_worker"))
from spatial_model.data.features import Panel, spatial_features  # noqa: E402

SNAP, CTRL, OUT = (Path(a) for a in sys.argv[1:4])
OUT.mkdir(parents=True, exist_ok=True)
EDGES_M = [0, 1000, 2000, 3000, 5000, np.inf]
MIN_ROWS, MIN_GROUPS = 100, 3
ML = {"XGBoost + IDW corr": "idw_xgboost_residual", "LightGBM": "lightgbm"}


def rows_for(target):
    p = Panel(target, SNAP)
    folds = pd.read_parquet(SNAP / "splits/loso_folds.parquet")
    groups = set(folds.loc[folds.target == target, "group_id"])
    F = spatial_features(p, np.ones(len(p.stations), bool))
    held = np.isin(p.period, ["val", "test"])[:, None] & np.isfinite(p.Y) & np.isin(p.group, list(groups))[None, :]
    h, i = np.nonzero(held)
    return pd.DataFrame(dict(target=target, split=p.period[h], hour=h, station=p.stations["kode"].to_numpy()[i],
                             group=p.group[i], observed=p.Y[h, i], nn_dist=F["nn_dist"][h, i],
                             idw=F["idw_p2_k8"][h, i], idw_p1_all=F["idw_p1_all"][h, i]))


def _stats(g):
    keys = g.drop_duplicates(["hour", "station"])
    return dict(n=int(len(keys)), groups=int(g.group.nunique()), sse=float(g.err2.sum()), rows=int(len(g)),
                obs=float(g.observed.sum()), abs=float(np.sqrt(g.err2).sum()))


def bands(frame):
    edges = list(EDGES_M)
    while True:                                           # 1. merge thin bands
        parts = [_stats(frame[(frame.nn_dist >= lo) & (frame.nn_dist < hi)]) for lo, hi in zip(edges[:-1], edges[1:])]
        thin = [k for k, x in enumerate(parts) if x["n"] < MIN_ROWS or x["groups"] < MIN_GROUPS]
        if not thin or len(edges) <= 2:
            break
        k = thin[-1]
        edges.pop(k if k == len(edges) - 2 else k + 1)   # the last band merges leftwards, others rightwards
    while True:                                           # 2. pool adjacent violators (error must not fall)
        parts = [_stats(frame[(frame.nn_dist >= lo) & (frame.nn_dist < hi)]) for lo, hi in zip(edges[:-1], edges[1:])]
        rmse = [np.sqrt(x["sse"] / x["rows"]) for x in parts]
        drop = next((k for k in range(1, len(rmse)) if rmse[k] < rmse[k - 1]), None)
        if drop is None:
            break
        edges.pop(drop)
    return [dict(min_m=float(lo), max_m=None if not np.isfinite(hi) else float(hi), n=x["n"], groups=x["groups"],
                 rmse=float(np.sqrt(x["sse"] / x["rows"])), mae=x["abs"] / x["rows"], mean_observed=x["obs"] / x["rows"])
            for (lo, hi), x in zip(zip(edges[:-1], edges[1:]), parts)]


all_rows = []
for target in ("pm25", "no2"):
    base = rows_for(target)
    base = base[np.isfinite(base.nn_dist)]
    all_rows.append(base.assign(source="idw_p2_k8", predicted=base.idw))
    all_rows.append(base.assign(source="idw_p1_all", predicted=base.idw_p1_all))
    if target == "no2":
        preds = pd.read_parquet(CTRL / "repo_cpu_predictions.parquet")
        preds = preds[preds.model.isin(ML)]
        joined = preds.merge(base[["hour", "station", "group", "nn_dist"]], on=["hour", "station"], validate="many_to_one")
        all_rows.append(joined.assign(target=target, source=joined.model.map(ML)))
rows = pd.concat(all_rows, ignore_index=True)[["target", "source", "split", "hour", "station", "group", "nn_dist",
                                               "observed", "predicted"]]
rows["err2"] = (rows.predicted - rows.observed) ** 2
rows.to_parquet(OUT / "rows.parquet", index=False)

table, flat = {}, []
for target, t in rows.groupby("target"):
    keys = t.drop_duplicates(["hour", "station"])
    table[target] = dict(mean_observed=float(keys.observed.mean()), max_nn_dist_m=float(keys.nn_dist.max()),
                         n=int(len(keys)), sources={})
    for source, g in t.groupby("source"):
        b = bands(g)
        table[target]["sources"][source] = dict(rmse_all=float(np.sqrt(g.err2.mean())), bands=b)
        flat += [dict(target=target, source=source, **x) for x in b]
(OUT / "bands.json").write_text(json.dumps(table, indent=2), encoding="utf-8")
pd.DataFrame(flat).to_csv(OUT / "bands.csv", index=False)
groups = (rows.groupby(["target", "source", "group"])
          .agg(n=("err2", "size"), median_nn_dist_m=("nn_dist", "median"), mean_observed=("observed", "mean"),
               rmse=("err2", lambda x: float(np.sqrt(x.mean())))).reset_index())
groups.to_csv(OUT / "groups.csv", index=False)
print(pd.DataFrame(flat).round(2).to_string(index=False))
print({t: (round(v["mean_observed"], 2), round(v["max_nn_dist_m"])) for t, v in table.items()})

CONFIG = ROOT / "src/data_worker/spatial_model/configs/confidence.json"
old = json.loads(CONFIG.read_text(encoding="utf-8")) if CONFIG.exists() else {}
config = {"_comment": old.get("_comment", []), "dataset": "ds-v0.4.0", "status": old.get("status", "provisional"),
          "thresholds": old.get("thresholds", {"metric": "rmse / mean_observed", "high_max": 0.4, "low_min": 0.7,
                                               "zero_at": 1.4}),
          "extrapolation_length_scale_m": old.get("extrapolation_length_scale_m", 3000.0), "pollutants": {}}
for t, v in table.items():
    config["pollutants"][t] = {
        "mean_observed": round(v["mean_observed"], 3), "max_calibrated_m": round(v["max_nn_dist_m"], 1),
        "sources": {s: [{"min_m": x["min_m"], "rmse": round(x["rmse"], 3), "n": x["n"], "groups": x["groups"]}
                        for x in d["bands"]] for s, d in v["sources"].items()}}
CONFIG.write_text(json.dumps(config, indent=2) + "\n", encoding="utf-8")
print("wrote", CONFIG)
