"""In-memory route weights (issue #111): the same PollutionRead as the database read, without the database."""
from __future__ import annotations

import asyncio
from contextlib import asynccontextmanager
from datetime import datetime, timedelta, timezone

import pytest

from osm.errors import CacheUnavailable
from osm.memory_cache import RouteFallbackLimit
from osm.models import BBox, GraphVersion, Mode
from pollution import repository as repo_module
from pollution.models import EdgeWeight, WindowInfo
from pollution.repository import PollutionRepository
from pollution.window_cache import WindowWeights

UTC = timezone.utc
W = datetime(2026, 12, 2, 9, tzinfo=UTC)
NOW = W + timedelta(minutes=90)
LON0, LAT0, STEP = 106.80, -6.20, 0.001


def window(start=W, completed=None) -> WindowInfo:
    return WindowInfo(time_window_start=start, status="complete", pollutant="pm25,no2", coverage_ratio=1.0,
                      model_version="spatial-x", completed_at=completed or start + timedelta(minutes=25))


def _rows():
    """One row per edge along a line, with every case read_pollution_weight filters."""
    rows = []
    for i in range(1, 21):
        lon = LON0 + i * STEP
        rows.append(dict(
            edge_id=i, pm25_ugm3=10.0 + i, no2_ugm3=None if i == 3 else 30.0 + i,
            exposure_index=None if i == 4 else 0.5 + i / 100, confidence_score=0.3,
            background_source=None, estimation_source="idw" if i % 2 else "idw_xgboost_residual",
            graph_version="v0" if i in (5, 6) else "v1", model_version="spatial-x", metadata_id=7 if i < 15 else 8,
            walk_allowed=None if i == 7 else True, bike_allowed=None if i == 7 else i not in (8, 9),
            min_lon=None if i == 10 else lon, min_lat=LAT0, max_lon=None if i == 10 else lon + STEP, max_lat=LAT0 + STEP))
    return rows


def _database_read(rows, bbox: BBox, version, mode):
    """read_pollution_weight's loop over the rows its bbox query returns (lineage=False)."""
    excluded: dict[str, int] = {}
    weights = []
    for r in rows:
        if r["min_lon"] is None or not (r["min_lon"] <= bbox.max_lon and r["max_lon"] >= bbox.min_lon
                                        and r["min_lat"] <= bbox.max_lat and r["max_lat"] >= bbox.min_lat):
            continue
        if version is not None and r["graph_version"] != version:
            excluded["other_graph_version"] = excluded.get("other_graph_version", 0) + 1
            continue
        if mode is not None:
            allowed = r["walk_allowed"] if mode is Mode.WALK else r["bike_allowed"]
            if allowed is None:
                excluded["edge_not_in_graph"] = excluded.get("edge_not_in_graph", 0) + 1
                continue
            if not allowed:
                excluded["not_allowed_for_mode"] = excluded.get("not_allowed_for_mode", 0) + 1
                continue
        weights.append(EdgeWeight(time_window_start=W, **{k: r[k] for k in (
            "edge_id", "pm25_ugm3", "no2_ugm3", "exposure_index", "confidence_score", "background_source",
            "estimation_source", "graph_version", "model_version", "metadata_id")}))
    return weights, excluded


BBOXES = [BBox(106.79, -6.21, 106.83, -6.19), BBox(106.8035, -6.2005, 106.8095, -6.1995), BBox(106.7, -6.3, 106.71, -6.29)]


@pytest.mark.parametrize("bbox", BBOXES)
@pytest.mark.parametrize("version", ["v1", "v0", None, "v9"])
@pytest.mark.parametrize("mode", [Mode.WALK, Mode.BIKE, None])
def test_window_weights_read_what_the_database_read_returns(bbox, version, mode):
    rows = _rows()
    assert WindowWeights(window(), rows).read(bbox, version, mode) == _database_read(rows, bbox, version, mode)


def test_window_weights_cover_every_filter():
    weights, excluded = WindowWeights(window(), _rows()).read(BBOXES[0], "v1", Mode.BIKE)
    assert excluded == {"other_graph_version": 2, "edge_not_in_graph": 1, "not_allowed_for_mode": 2}
    assert 10 not in {w.edge_id for w in weights}  # no geometry, never in a bbox
    assert [w.edge_id for w in weights] == sorted(w.edge_id for w in weights)


# ---------------------------------------------------------------- PollutionRepository with the route cache

class FakeOsm:
    async def get_active_version(self):
        return GraphVersion("v1", "active", None, None, None, None)


class FakeConnection:
    def __init__(self, db):
        self.db = db

    @asynccontextmanager
    async def transaction(self, **options):
        yield

    async def execute(self, sql, *args):
        self.db.log.append(("execute", args))

    async def fetchrow(self, sql, *args):
        if self.db.broken_schema:
            raise RuntimeError('relation "pollution.pollution_window" does not exist')
        self.db.log.append(("latest window",))
        return vars_of(self.db.window)

    async def fetchval(self, sql, *args):
        self.db.log.append(("window metadata",))
        return {"pm25": {"source": "idw"}}

    async def fetch(self, sql, *args, timeout=None):
        if sql == repo_module._SQL_WINDOW_WEIGHTS:
            self.db.log.append(("window load", args))
            if self.db.release is not None:
                await self.db.release.wait()
            return _rows()
        if sql == repo_module._SQL_MODEL_METADATA_BY_ID:
            self.db.log.append(("run metadata", tuple(args[0])))
            return [dict(metadata_id=i, model_metadata={"pm25": {"source": f"run-{i}"}}) for i in args[0]]
        self.db.log.append(("bbox read", args))
        if self.db.gate is not None:
            await self.db.gate.wait()
        bbox = BBox(*args[1:5])
        return [dict(r, time_window_start=W) for r in _rows() if r["min_lon"] is not None
                and r["min_lon"] <= bbox.max_lon and r["max_lon"] >= bbox.min_lon] if args[0] == W else []


def vars_of(w: WindowInfo) -> dict:
    return {k: getattr(w, k) for k in WindowInfo.__dataclass_fields__}


class FakeDb:
    def __init__(self, release=None):
        self.log: list = []
        self.window = window()
        self.release = release
        self.gate: asyncio.Event | None = None
        self.broken_schema = False

    @asynccontextmanager
    async def connection(self):
        yield FakeConnection(self)

    def count(self, kind):
        return sum(1 for entry in self.log if entry[0] == kind)


def _repo(db, **kw):
    return PollutionRepository(db, FakeOsm(), clock=lambda: NOW, **kw)


async def test_route_reads_use_the_database_until_the_window_is_loaded():
    release = asyncio.Event()
    db = FakeDb(release)
    repo = _repo(db, route_cache=True)
    before = await repo.read_pollution_weight(BBOXES[1], mode=Mode.BIKE, lineage=False)
    assert db.count("bbox read") == 1 and repo.route_weights.loading
    release.set()
    await repo.route_weights.wait()
    after = await repo.read_pollution_weight(BBOXES[1], mode=Mode.BIKE, lineage=False)
    assert db.count("bbox read") == 1 and db.count("window load") == 1
    assert (after.weights, after.excluded, after.window, after.data_stale, after.age_s) == \
        (before.weights, before.excluded, before.window, before.data_stale, before.age_s)
    # Reads with lineage (GET /v1/pollution/edge-weights) still read the database.
    await repo.read_pollution_weight(BBOXES[1], mode=Mode.BIKE, lineage=True)
    assert db.count("bbox read") == 2


async def test_a_rewritten_window_is_not_served_from_memory():
    db = FakeDb()
    repo = _repo(db, route_cache=True)
    await repo.warm_route_cache()
    await repo.route_weights.wait()
    db.window = window(completed=W + timedelta(minutes=50))  # the Data Worker wrote it again
    await repo.read_pollution_weight(BBOXES[1], lineage=False)
    assert db.count("bbox read") == 1
    await repo.route_weights.wait()
    assert db.count("window load") == 2


async def test_latest_window_is_reused_for_its_ttl():
    db = FakeDb()
    cached, plain = _repo(db, latest_window_ttl_s=60), _repo(FakeDb())
    for _ in range(3):
        await cached.latest_complete_window()
        await plain.latest_complete_window()
    assert db.count("latest window") == 1 and plain._db.count("latest window") == 3


async def test_window_and_run_metadata_are_read_once_with_the_route_cache():
    db = FakeDb()
    repo = _repo(db, route_cache=True)
    for _ in range(2):
        assert await repo.window_model_metadata(window()) == {"pm25": {"source": "idw"}}
        assert await repo.model_metadata_by_id({7, 8}) == {7: {"pm25": {"source": "run-7"}},
                                                         8: {"pm25": {"source": "run-8"}}}
    assert await repo.model_metadata_by_id({8, 9}) == {8: {"pm25": {"source": "run-8"}},
                                                     9: {"pm25": {"source": "run-9"}}}
    assert db.count("window metadata") == 1
    assert [e for e in db.log if e[0] == "run metadata"] == [("run metadata", (7, 8)), ("run metadata", (9,))]
    off = FakeDb()
    plain = _repo(off)
    await plain.window_model_metadata(window())
    await plain.window_model_metadata(window())
    assert off.count("window metadata") == 2


async def test_weight_reads_share_the_database_fallback_limit():
    db = FakeDb(release=asyncio.Event())  # the window load never finishes in this test
    db.gate = asyncio.Event()
    repo = _repo(db, route_cache=True, route_fallback=RouteFallbackLimit(1, 0.05))
    first = asyncio.create_task(repo.read_pollution_weight(BBOXES[1], lineage=False))
    while db.count("bbox read") < 1:
        await asyncio.sleep(0)
    with pytest.raises(CacheUnavailable) as busy:
        await repo.read_pollution_weight(BBOXES[1], lineage=False)
    assert busy.value.reason == CacheUnavailable.ROUTE_BUSY
    # Reads with lineage are not route reads and are not limited.
    db.gate.set()
    await repo.read_pollution_weight(BBOXES[1], lineage=True)
    await first
    db.release.set()
    await repo.close()


async def test_start_up_warm_up_never_fails_on_an_untranslated_database_error():
    db = FakeDb()
    db.broken_schema = True
    repo = _repo(db, route_cache=True)
    await repo.warm_route_cache()  # logged, not raised
    assert not repo.route_weights.loading
