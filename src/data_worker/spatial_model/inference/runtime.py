"""Worker bridge: registered models, independent fallbacks and input identity."""
from __future__ import annotations

import contextlib
import hashlib
import json
import logging
import os
import re

import numpy as np
import pandas as pd

log = logging.getLogger(__name__)

#: ``SPATIAL_<POLLUTANT>_VERSION`` values of this form are computed in the Worker as IDW (k0 = every station),
#: without a registry bundle.
IDW_VERSION = re.compile(r"idw-p(\d+(?:\.\d+)?)-k(\d+)")
#: Served version when the environment does not set one. PM2.5: IDW p=1 over every station, the best PM2.5 model
#: in LOSO on ds-v0.4.0 (docs/experiments/model-comparison-ds-v0.4.0).
DEFAULT_VERSIONS = {"pm25": "idw-p1-k0", "no2": "production"}


def idw_source(power, neighbors, settings):
    """Grid source name of an in-Worker IDW; the fallback configuration keeps the plain name ``idw``."""
    if float(power) == float(settings["power"]) and int(neighbors) == int(settings["neighbors"]):
        return "idw"
    from .confidence import idw_key
    return idw_key(power, neighbors)


def is_idw_source(source):
    return source == "idw" or bool(re.fullmatch(r"idw_p\d+(?:\.\d+)?_(?:all|k\d+)", str(source)))


def infer_registered(time_window, ground_truth, spec, settings, inputs=None, resolver=None, versions=None,
                     runtime_contract=None):
    from spatial_model.artifacts import registry
    from .fallback import run_idw_fallback
    from .exposure import exposure_index
    from spatial_model.models.idw import idw_model_version
    resolver = resolver or registry.resolve
    versions = versions or {}
    if set(versions) - {"pm25", "no2"}:
        raise ValueError("Unknown pollutant in model_versions")
    if inputs is not None and hasattr(inputs, "reset"):
        inputs.reset()
    grid = run_idw_fallback(ground_truth, spec, power=settings["power"], neighbors=settings["neighbors"])
    provenance = {}
    for target in ("pm25", "no2"):
        grid[f"{target}_source"] = "idw"
        item = dict(source="idw", model_version=idw_model_version(settings["power"], settings["neighbors"]))
        stage = "load_runtime"
        requested = None
        try:
            wanted = versions.get(target, os.environ.get(f"SPATIAL_{target.upper()}_VERSION", DEFAULT_VERSIONS[target]))
            idw = IDW_VERSION.fullmatch(wanted)
            if idw:
                stage = "predict_idw"
                requested = wanted
                power, neighbors = float(idw.group(1)), int(idw.group(2))
                served = run_idw_fallback(ground_truth, spec, power=power, neighbors=neighbors, pollutants=(target,))
                grid[f"{target}_ugm3"] = served[f"{target}_ugm3"].to_numpy()
                grid[f"{target}_nearest_station_m"] = served[f"{target}_nearest_station_m"].to_numpy()
                item.update(source=idw_source(power, neighbors, settings), model_version=idw_model_version(power, neighbors))
                grid[f"{target}_source"] = item["source"]
                provenance[target] = item
                continue
            from spatial_model.inference.serving import load_model, predict_grid
            stage = "resolve_registry"
            bundle, identity = resolver(target, wanted)
            requested = identity
            stage = "load_bundle"
            loaded = load_model(bundle, target, runtime_contract)
            stage = "prepare_inputs"
            if inputs is None:
                raise ValueError("Environmental features and sensor history are unavailable")
            stage = "predict_grid"
            predicted = predict_grid(loaded, inputs, spec, bundle, time_window.end)
            valid = np.isfinite(predicted)
            if not valid.any():
                raise ValueError("Model produced no supported grid predictions")
            grid.loc[valid, f"{target}_ugm3"] = predicted[valid]
            item.update(source=model_source(target, loaded.metadata), model_version=identity,
                        fallback_cells=int((~valid).sum()))
            if target == "pm25" and loaded.metadata.get("estimation_source") == "idw":
                # Named after the model's own IDW (serving's sensors.py constants unless the bundle records them),
                # so a fallback configured differently does not lend it its calibration.
                from spatial_model.models.stgnn.sensors import IDW_NEIGHBORS, IDW_POWER
                item["source"] = idw_source(loaded.metadata.get("idw_power", IDW_POWER),
                                            loaded.metadata.get("idw_neighbors", IDW_NEIGHBORS), settings)
                item["note"] = "Validation selected epoch-zero IDW"
            compatibility = getattr(loaded, "compatibility", None)
            if compatibility is not None and compatibility.status != "compatible":
                item["compatibility"] = compatibility.as_dict()
            grid.loc[valid, f"{target}_source"] = item["source"]
        except Exception as exc:
            # A failure in one pollutant must not discard the other's successful model.
            log.warning("%s model fallback (%s)", target, type(exc).__name__)
            if type(exc).__name__ == "PackageIncompatible":
                log.warning("%s model rejected: %s", target, exc)
            # Keep details out of persisted API-facing metadata (URLs may contain credentials).
            item = dict(source="idw", model_version=idw_model_version(settings["power"], settings["neighbors"]),
                        fallback_reason=f"{stage}:{type(exc).__name__}", requested_model_version=requested)
        provenance[target] = item
    grid["exposure_index"] = exposure_index({p: grid[f"{p}_ugm3"].to_numpy() for p in provenance})
    fingerprint = hashlib.sha256(pd.util.hash_pandas_object(ground_truth, index=False).values.tobytes())
    if inputs is not None:
        fingerprint.update(pd.util.hash_pandas_object(inputs.readings, index=False).values.tobytes())
    # Environmental history is hashed by the provider as it is consumed, not by path.
        fingerprint.update(inputs.fingerprint.encode())
    identity = hashlib.sha256(json.dumps(dict(models=provenance, input=fingerprint.hexdigest(),
                                              grid=spec.as_dict(), settings=settings), sort_keys=True, default=str).encode()).hexdigest()
    return grid, provenance, f"spatial-{identity}", fingerprint.hexdigest()


def model_source(target, metadata):
    """Estimation source recorded per pollutant (API metadata and grid cells)."""
    if target == "pm25":
        return "idw_stgnn_residual"
    family = metadata.get("model_family", "lightgbm")
    if family == "xgboost":
        return "idw_xgboost_residual" if metadata.get("target_transform") == "resid_idw" else "xgboost"
    return "lightgbm"


@contextlib.contextmanager
def feature_reader(dsn):
    """Environmental features for model inference, as a SourceReader.

    SPATIAL_FEATURE_ROOT, when set, names preprocessed files (dataset_processed, for offline
    runs and reproductions). Otherwise the features come from the live feature store the cycle
    writes every hour (schema FEATURES_DB_SCHEMA, `features` by default), through
    StoreSourceReader, which applies the same as-of rules. The Worker image does not ship
    dataset_processed, so on Railway this is the only source of inputs.
    """
    root = os.environ.get("SPATIAL_FEATURE_ROOT")
    if root:
        from feature_matrix.sources import SourceReader
        yield SourceReader(root)
        return
    from feature_store.reader import StoreSourceReader
    from feature_store.store import FeatureStore
    with FeatureStore.connect(dsn) as store:
        yield StoreSourceReader(store)


def worker_inputs(conn, time_window, settings, schema="ground_truth", reader=None):
    """Use the same QC/hourly aggregation as the IDW fallback for all 24 hours.

    reader: the environmental feature source (feature_reader); defaults to SPATIAL_FEATURE_ROOT files.
    """
    from contracts import TimeWindow
    from spatial_model.data.observations import load_ground_truth_window
    from spatial_model.inference.serving import GridInputs
    history = []
    for offset in range(23, -1, -1):
        start = time_window.start - pd.Timedelta(hours=offset)
        window = TimeWindow(start, start + pd.Timedelta(hours=1))
        frame = load_ground_truth_window(conn, window, settings["qc"], schema)
        if frame.empty:
            continue
        frame = frame.pivot(index="station_id", columns="pollutant", values="value").reset_index()
        frame = frame.rename(columns={"station_id": "station_uuid", "pm25": "pm25_ugm3", "no2": "no2_ugm3"})
        for p in ("pm25_ugm3", "no2_ugm3"):
            if p not in frame:
                frame[p] = np.nan
        frame["time_utc"] = window.end
        history.append(frame)
    if not history:
        return None
    if reader is None:
        from feature_matrix.sources import SourceReader
        reader = SourceReader(os.environ.get("SPATIAL_FEATURE_ROOT", "dataset_processed"))
    return GridInputs(reader, pd.concat(history, ignore_index=True))
