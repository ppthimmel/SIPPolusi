"""Serving invariants for the pollutant-specific registered models."""
import json
from pathlib import Path
from types import SimpleNamespace

import torch
import numpy as np
import pandas as pd
import pytest

from spatial_model.models.stgnn.model import ModelConfig, STGNN
from spatial_model.models.stgnn.preprocessing import Preprocessor, TEMPORAL_COLUMNS, LOCAL_COLUMNS
from spatial_model.models.lightgbm.model import predict
from spatial_model.inference.serving import GridInputs
from spatial_model.artifacts.bundles import validate_bundle


@pytest.mark.parametrize("target,explicit_family", [("pm25", None), ("no2", None),
                                                   ("pm25", "stgnn"), ("no2", "lightgbm")])
def test_registry_accepts_serving_status_without_inventing_metrics(tmp_path, monkeypatch, target, explicit_family):
    """Serving fits can be registered even though they have no held-out score."""
    import sys
    from types import ModuleType
    from contextlib import nullcontext
    from spatial_model.artifacts import registry

    (tmp_path / "bundle.json").write_text("{}")
    (tmp_path / "metrics.json").write_text(json.dumps({
        "status": "not_evaluated", "reason": "Serving fit", "val": {"rmse": 3.5}}))
    manifest = dict(target=target, dataset="ds-v0.3.0", code_revision="test", metadata={})
    if explicit_family is not None:
        manifest["model_family"] = explicit_family
    monkeypatch.setattr(registry, "validate_bundle", lambda *args: manifest)
    logged = []
    mlflow = ModuleType("mlflow")
    for name in ("set_tracking_uri", "set_experiment", "set_tags", "log_params", "log_artifacts"):
        setattr(mlflow, name, lambda *args, **kwargs: None)
    mlflow.log_metrics = lambda values: logged.append(values)
    mlflow.start_run = lambda: nullcontext(SimpleNamespace(info=SimpleNamespace(artifact_uri="s3://test", run_id="run")))
    exceptions = ModuleType("mlflow.exceptions")
    exceptions.MlflowException = type("MlflowException", (Exception,), {})
    monkeypatch.setitem(sys.modules, "mlflow", mlflow)
    monkeypatch.setitem(sys.modules, "mlflow.exceptions", exceptions)
    client = SimpleNamespace(create_registered_model=lambda *args: None,
        create_model_version=lambda *args, **kwargs: SimpleNamespace(version="1"),
        set_registered_model_alias=lambda *args: None)
    monkeypatch.setattr(registry, "client", lambda: client)
    assert registry.register(tmp_path)["version"] == "1"
    assert logged == [{"val.rmse": 3.5}]


def test_zero_head_is_exact_idw_and_reload(tmp_path):
    model = STGNN(ModelConfig(temporal_channels=58, local_channels=8, hidden_channels=16,
                             local_hidden_channels=8, heads=2, dropout=0.2)).eval()
    torch.nn.init.zeros_(model.regression[-1].weight)
    torch.nn.init.zeros_(model.regression[-1].bias)
    temporal = torch.randn(1, 5, 24, 58)
    local = torch.randn(1, 5, 8)
    edges = torch.tensor([[0,1,2,3], [1,2,3,4]])
    with torch.no_grad():
        z = model(temporal, local, edges).numpy()[0,:,0]
    idw = np.arange(5.) + 10
    np.testing.assert_array_equal(np.maximum(idw + 20*z, 0), idw)
    torch.save(model.state_dict(), tmp_path/'weights.pt')
    model.load_state_dict(torch.load(tmp_path/'weights.pt', weights_only=True))
    with torch.no_grad():
        np.testing.assert_array_equal(model(temporal,local,edges).numpy()[0,:,0], z)


def test_feature_order_and_missingness():
    temporal = np.ones((24,3,len(TEMPORAL_COLUMNS)))
    local = np.ones((24,3,len(LOCAL_COLUMNS)))
    preprocessing = Preprocessor().fit(temporal, local, [1,2,3])
    temporal[0,0,0] = np.nan
    assert np.isfinite(preprocessing.transform(temporal,local)[0]).all()
    with pytest.raises(ValueError, match="order"):
        preprocessing.transform(temporal,local,temporal_columns=TEMPORAL_COLUMNS[::-1])


@pytest.mark.parametrize('transform,expected', [('direct',2),('resid_mean',12),('resid_idw',22),('resid_idw_p1all',32)])
def test_lightgbm_target_reconstruction(transform, expected):
    frame = pd.DataFrame(dict(src_mean=[10.], idw_p2_k8=[20.], idw_p1_all=[30.]))
    model = SimpleNamespace(predict=lambda data: np.array([2.]))
    result = predict(model, dict(columns=list(frame), target_transform=transform), frame)
    assert result[0] == expected


def test_bundle_rejects_missing_payload(tmp_path):
    (tmp_path/'bundle.json').write_text(json.dumps(dict(format_version=1,dataset='ds-v0.3.0',unit='ug/m3',target='no2',hashes={})))
    with pytest.raises(ValueError, match='Incomplete'):
        validate_bundle(tmp_path)


def test_grid_inputs_reject_future_provenance():
    end = pd.Timestamp('2026-09-29T12:00Z')
    readings = pd.DataFrame(dict(time_utc=[end], station_uuid=['s'], no2_ugm3=[1.]))
    def reader(ids,start,stop):
        return pd.DataFrame(dict(grid_id=['r0001_c0001'],time_utc=[end],easting=[1.],
                                 weather_available_at_utc=[end+pd.Timedelta(hours=1)]))
    provider = GridInputs(reader,readings)
    nodes = pd.DataFrame(dict(grid_id=['r0001_c0001']))
    stations = pd.DataFrame(dict(grid_id=['r0001_c0001'],uuid=['s']))
    with pytest.raises(ValueError,match='Future'):
        provider.frames(nodes,stations,'no2',end)


def test_no2_last_three_hours_match_full_history():
    from spatial_model.inference.serving import tabular_frame
    hours = pd.date_range('2026-09-28T13:00Z', periods=24, freq='h')
    stations = pd.DataFrame(dict(uuid=['a', 'b'], grid_id=['r0200_c0200', 'r0200_c0201'],
                                 lng=[106.8, 106.81], lat=[-6.2, -6.21],
                                 group_id=['a', 'b'], station_type=['Reference', 'Sensor']))
    nodes = pd.DataFrame(dict(grid_id=['r0200_c0202', 'r0200_c0203'],
                              easting=[700000., 700100.], northing=[9310000., 9310000.]))
    ids = [*stations.grid_id, *nodes.grid_id]
    index = pd.MultiIndex.from_product([hours, ids], names=['time_utc', 'grid_id'])
    rng = np.random.default_rng(11)
    frame = pd.DataFrame({'geoscf_fcst_no2_ugm3': rng.uniform(5, 50, len(index)),
                          'wind_direction_10m': rng.uniform(0, 360, len(index)),
                          'wind_speed_10m': rng.uniform(0, 5, len(index))}, index=index)
    readings = rng.uniform(5, 50, (24, len(stations)))
    readings[21, 0] = np.nan
    inputs = SimpleNamespace(frames=lambda *args: (hours, frame, readings))
    actual = tabular_frame(inputs, nodes, stations, 'no2', hours[-1])
    expected = tabular_frame(inputs, nodes, stations, 'no2', hours[-1], history_hours=24)
    pd.testing.assert_frame_equal(actual, expected)


def test_single_gat_halo_matches_full_graph():
    torch.manual_seed(42)
    model = STGNN(ModelConfig(temporal_channels=58, local_channels=8, hidden_channels=16,
                             local_hidden_channels=8,heads=2,dropout=0.0)).eval()
    t,s = torch.randn(1,5,24,58), torch.randn(1,5,8)
    edges=torch.tensor([[0,1,1,2,2,3,3,4],[1,0,2,1,3,2,4,3]])
    with torch.no_grad():
        full=model(t,s,edges)[0,2]
        halo=model(t[:,1:4],s[:,1:4],torch.tensor([[0,1,1,2],[1,0,2,1]]))[0,1]
    torch.testing.assert_close(full,halo)


def test_independent_fallback_and_input_identity(monkeypatch):
    monkeypatch.setenv('SPATIAL_PM25_VERSION','production')   # registry path, not the in-Worker IDW default
    from contracts import TimeWindow
    from spatial_model.data.grid import GridSpec
    from spatial_model.inference.runtime import infer_registered
    from spatial_model.inference import serving
    gt = pd.DataFrame(dict(station_id=['s','s'],lon=[106.8,106.8],lat=[-6.2,-6.2],pollutant=['pm25','no2'],value=[10.,20.]))
    spec=GridSpec.from_bbox((106.8,-6.2,106.801,-6.199))
    def resolve(target, selector):
        if target=='no2':
            raise ConnectionError('registry unavailable')
        return Path('fixture'), 'pm25:1'
    monkeypatch.setattr(serving,'load_model',lambda *args: SimpleNamespace(metadata={'estimation_source':'idw_stgnn_residual'}))
    monkeypatch.setattr(serving,'predict_grid',lambda *args: np.full(spec.n_cells,12.))
    inputs=SimpleNamespace(readings=pd.DataFrame({'x':[1]}),fingerprint='features1')
    start = pd.Timestamp('2026-09-29T12:00Z').to_pydatetime()
    args=(TimeWindow(start, start+pd.Timedelta(hours=1)),gt,spec,{'power':2,'neighbors':8})
    grid,meta,identity,_=infer_registered(*args,inputs=inputs,resolver=resolve)
    assert meta['pm25']['source']=='idw_stgnn_residual'
    assert meta['no2']['source']=='idw'
    assert (grid.pm25_ugm3==12).all() and (grid.no2_ugm3==20).all()
    inputs.fingerprint='features2'
    assert infer_registered(*args,inputs=inputs,resolver=resolve)[2] != identity
    inputs.fingerprint='features1'
    def resolve_v2(target, selector):
        if target=='no2':
            raise ConnectionError('registry unavailable')
        return Path('fixture'), 'pm25:2'
    assert infer_registered(*args,inputs=inputs,resolver=resolve_v2)[2] != identity


def test_pm25_defaults_to_in_worker_idw_p1_all(monkeypatch):
    from contracts import TimeWindow
    from spatial_model.data.grid import GridSpec
    from spatial_model.inference.runtime import infer_registered
    from spatial_model.models.idw import idw_interpolate
    from spatial_model.data.grid import to_grid_xy
    monkeypatch.delenv('SPATIAL_PM25_VERSION', raising=False)
    gt = pd.DataFrame(dict(station_id=['a','b','c','a'],lon=[106.80,106.81,106.83,106.80],lat=[-6.20,-6.21,-6.19,-6.20],
                           pollutant=['pm25','pm25','pm25','no2'],value=[10.,30.,50.,20.]))
    spec=GridSpec.from_bbox((106.8,-6.2,106.801,-6.199))
    calls=[]
    def resolve(target, selector):
        calls.append(target)
        raise ConnectionError('registry unavailable')
    start = pd.Timestamp('2026-09-29T12:00Z').to_pydatetime()
    grid,meta,_,_=infer_registered(TimeWindow(start, start+pd.Timedelta(hours=1)),gt,spec,{'power':2,'neighbors':8},
                                   resolver=resolve)
    assert calls == ['no2']                                   # PM2.5 never asks the registry
    assert meta['pm25'] == {'source': 'idw_p1_all', 'model_version': 'idw-p1-k0'}
    assert (grid.pm25_source == 'idw_p1_all').all()
    pm = gt[gt.pollutant == 'pm25']
    sx, sy = to_grid_xy(pm.lon.to_numpy(), pm.lat.to_numpy())
    cx, cy = spec.cell_centers()
    expected = idw_interpolate(np.column_stack([sx, sy]), pm.value.to_numpy(), np.column_stack([cx, cy]), 1.0, 0)
    assert np.allclose(grid.pm25_ugm3, expected['value'])
    assert np.allclose(grid.pm25_nearest_station_m, expected['nearest_m'])


@pytest.mark.parametrize("fallback, model_meta, expected", [
    ({'power': 2, 'neighbors': 8}, {}, 'idw'),                                        # serving's p2 k8 = fallback
    ({'power': 1, 'neighbors': 0}, {}, 'idw_p2_k8'),                                  # keys absent: serving constants
    ({'power': 1, 'neighbors': 0}, {'idw_power': 2.0, 'idw_neighbors': 8}, 'idw_p2_k8'),
])
def test_epoch_zero_pm25_is_scored_with_the_models_own_idw(monkeypatch, fallback, model_meta, expected):
    """An epoch-zero STGNN predicts IDW p2 k8; a fallback configured otherwise must not lend it its calibration."""
    monkeypatch.setenv('SPATIAL_PM25_VERSION', 'production')
    from contracts import TimeWindow
    from spatial_model.data.grid import GridSpec
    from spatial_model.inference.runtime import infer_registered
    from spatial_model.inference.confidence import calibration_sources, grid_confidence, estimate_confidence
    from spatial_model.inference import serving
    gt = pd.DataFrame(dict(station_id=['s', 's'], lon=[106.8, 106.8], lat=[-6.2, -6.2], pollutant=['pm25', 'no2'],
                           value=[10., 20.]))
    spec = GridSpec.from_bbox((106.8, -6.2, 106.801, -6.199))
    def resolve(target, selector):
        if target == 'no2':
            raise ConnectionError('registry unavailable')
        return Path('fixture'), 'pm25:3'
    monkeypatch.setattr(serving, 'load_model', lambda *args: SimpleNamespace(metadata={'estimation_source': 'idw', **model_meta}))
    monkeypatch.setattr(serving, 'predict_grid', lambda *args: np.full(spec.n_cells, 12.))
    inputs = SimpleNamespace(readings=pd.DataFrame({'x': [1]}), fingerprint='f')
    start = pd.Timestamp('2026-09-29T12:00Z').to_pydatetime()
    grid, meta, _, _ = infer_registered(TimeWindow(start, start + pd.Timedelta(hours=1)), gt, spec, fallback,
                                        inputs=inputs, resolver=resolve)
    assert meta['pm25']['source'] == expected and meta['pm25']['note'] == 'Validation selected epoch-zero IDW'
    assert (grid.pm25_source == expected).all()
    assert set(calibration_sources(grid.pm25_source.to_numpy(), fallback)) == {'idw_p2_k8'}
    scores = grid_confidence(grid, fallback)['pm25']
    assert np.allclose(scores, estimate_confidence('pm25', 'idw_p2_k8', grid.pm25_nearest_station_m.to_numpy()))


def test_registry_rejects_corrupt_cached_artifact(tmp_path, monkeypatch):
    from spatial_model.artifacts import registry
    from spatial_model.artifacts.bundles import digest
    root=tmp_path/'bundle'
    root.mkdir()
    (root/'model.txt').write_text('payload')
    (root/'metadata.json').write_text('{}')
    (root/'stations.parquet').write_text('station fixture')
    manifest=dict(format_version=1,dataset='ds-v0.3.0',unit='ug/m3',target='no2',
                  hashes={p.name:digest(p) for p in root.iterdir()})
    (root/'bundle.json').write_text(json.dumps(manifest))
    expected=digest(root/'bundle.json')
    target=tmp_path/registry.NAMES['no2']/'1'/expected
    import shutil
    shutil.copytree(root,target)
    (target/'model.txt').write_text('corrupted')
    calls=[]
    class Client:
        def get_model_version_by_alias(self,name,selector):
            calls.append((name,selector))
            return SimpleNamespace(version='1',tags={'bundle_sha256':expected})
    monkeypatch.setattr(registry,'client',lambda:Client())
    with pytest.raises(ValueError,match='integrity'):
        registry.resolve('no2',cache_dir=tmp_path)
    assert len(calls)==1


@pytest.mark.parametrize('target,package', [('pm25','stgnn'),('no2','lightgbm')])
def test_notebook_uses_shared_training_api(target,package,monkeypatch,tmp_path):
    import importlib
    module=importlib.import_module(f'spatial_model.models.{package}.train')
    calls=[]
    monkeypatch.setattr(module,'train',lambda *args,**kwargs:calls.append((args,kwargs)) or Path('bundle'))
    root=Path(__file__).resolve().parents[3]
    notebook=json.loads((root/f'notebooks/spatial_model/train_{package}.ipynb').read_text(encoding='utf-8'))
    train_cell=next(cell for cell in notebook['cells'] if cell['id']=='train')
    scope=dict(SNAPSHOT=root/'docs/experiments/ds-v0.3.0',RUN_ROOT=tmp_path/'run',
               TARGET=target,PROTOCOL='loso',selected_folds=[0,1],SEED=42,
               RUN_TRAINING=True,RESUME=False,EPOCHS=1,DEVICE='cpu',BATCH_SIZE=8,THREADS=2)
    exec(''.join(train_cell['source']),scope)
    assert len(calls)==2
    for fold,(args,kwargs) in enumerate(calls):
        assert args==(scope['SNAPSHOT'],scope['RUN_ROOT']/f'fold-{fold}')
        assert kwargs['seed']==42 and kwargs['target']==target
        assert kwargs['protocol']=='loso' and kwargs['fold']==fold
        assert kwargs['evaluate_test'] is False


def test_inference_reads_the_live_feature_store_unless_files_are_named(monkeypatch, tmp_path):
    """The Worker image has no dataset_processed: without SPATIAL_FEATURE_ROOT the features come from the
    PostgreSQL feature store the cycle writes, through StoreSourceReader (same as-of rules)."""
    from feature_matrix.sources import SourceReader
    from feature_store import reader as store_reader, store as feature_store
    from spatial_model.inference import runtime

    opened, closed = [], []

    class Store:
        @classmethod
        def connect(cls, dsn, schema=None):
            opened.append(dsn)
            return cls()

        def __enter__(self):
            return self

        def __exit__(self, *exc):
            closed.append(True)

    monkeypatch.setattr(feature_store, "FeatureStore", Store)
    monkeypatch.setattr(store_reader, "active_cells", lambda: pd.DataFrame(dict(grid_id=["r0001_c0001"])))
    monkeypatch.delenv("SPATIAL_FEATURE_ROOT", raising=False)
    with runtime.feature_reader("postgresql://example/db") as reader:
        assert isinstance(reader, store_reader.StoreSourceReader)
    assert opened == ["postgresql://example/db"] and closed == [True]  # closed after inference

    monkeypatch.setenv("SPATIAL_FEATURE_ROOT", str(tmp_path))
    with runtime.feature_reader("postgresql://example/db") as reader:
        assert type(reader) is SourceReader
    assert len(opened) == 1  # files named: no database connection


def test_worker_inputs_use_the_given_reader(monkeypatch):
    from spatial_model.inference import runtime
    import spatial_model.data.observations as observations

    end = pd.Timestamp("2026-11-04T06:00Z")
    rows = pd.DataFrame(dict(station_id=["s"], pollutant=["pm25"], value=[20.0]))
    monkeypatch.setattr(observations, "load_ground_truth_window", lambda *args, **kwargs: rows)
    reader = object()
    window = SimpleNamespace(start=end - pd.Timedelta(hours=1), end=end)
    inputs = runtime.worker_inputs(None, window, {"qc": {}}, reader=reader)
    assert inputs.reader is reader and len(inputs.readings) == 24
