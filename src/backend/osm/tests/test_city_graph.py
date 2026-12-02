"""In-memory city graph (issue #111): the same RoadGraph as the database read, without the database."""
from __future__ import annotations

import asyncio
from contextlib import asynccontextmanager
from datetime import datetime, timezone

import pytest

from osm import repository as repo_module
from osm.city_graph import BoxIndex, CityGraph
from osm.graph import assemble_road_graph
from osm.errors import CacheUnavailable
from osm.memory_cache import BackgroundValue, RouteFallbackLimit, rss_mb
from osm.models import BBox, Mode
from osm.repository import OsmRepository

VERSION = "v1"
LON0, LAT0, STEP = 106.80, -6.20, 0.001


def _rows():
    """4 x 4 grid plus edges the validation rejects, and one node without a location."""
    nodes = [dict(node_id=r * 4 + c + 1, lon=LON0 + c * STEP, lat=LAT0 + r * STEP, tags={}) for r in range(4) for c in range(4)]
    nodes.append(dict(node_id=99, lon=None, lat=None, tags={}))
    at = {n["node_id"]: n for n in nodes}

    def edge(edge_id, u, v, *, walk=True, bike=True, length=110.0, has_geometry=True, geometry=True, oneway=False):
        a, b = at.get(u), at.get(v)
        points = [p for p in (a, b) if p is not None and p["lon"] is not None] or [at[1]]
        box = (min(p["lon"] for p in points), min(p["lat"] for p in points),
               max(p["lon"] for p in points), max(p["lat"] for p in points)) if geometry else (None,) * 4
        return dict(edge_id=edge_id, u=u, v=v, length_m=length, highway="residential", name=f"Jalan {edge_id % 3}",
                    oneway=oneway, walk_allowed=walk, bike_allowed=bike, osm_way_id=1000 + edge_id,
                    has_geometry=has_geometry, min_lon=box[0], min_lat=box[1], max_lon=box[2], max_lat=box[3])

    edges = []
    for r in range(4):
        for c in range(4):
            a = r * 4 + c + 1
            for b in ([a + 1] if c < 3 else []) + ([a + 4] if r < 3 else []):
                edges.append(edge(len(edges) + 1, a, b, oneway=len(edges) % 4 == 0))
    edges += [
        edge(50, 1, 6, bike=False),             # walk only
        edge(51, 2, 7, length=0.0),             # invalid_length
        edge(52, 3, 8, has_geometry=False),     # missing_geometry (a geometry with one point)
        edge(53, 4, 99),                        # missing_endpoint: node without a location
        edge(54, 5, 777),                       # missing_endpoint: node not in the graph
        edge(55, 6, 11, geometry=False),        # NULL geometry: never in a bbox
        edge(56, 7, 12, walk=False, bike=False),  # no mode may use it
    ]
    return nodes, edges


def _database_rows(nodes, edges, bbox: BBox, mode: Mode):
    """The rows read_road_graph's two queries return: edge rows of the mode overlapping bbox and
    their endpoint node rows (those that exist)."""
    def overlaps(e):
        return (e["min_lon"] is not None and e["min_lon"] <= bbox.max_lon and e["max_lon"] >= bbox.min_lon
                and e["min_lat"] <= bbox.max_lat and e["max_lat"] >= bbox.min_lat)

    edge_rows = [e for e in edges if e[mode.access_column] and overlaps(e)]
    ends = {n for e in edge_rows for n in (e["u"], e["v"])}
    return [n for n in nodes if n["node_id"] in ends], edge_rows


def _database_read(nodes, edges, bbox: BBox, mode: Mode):
    """What read_road_graph(include_geometry=False) returns from the database."""
    return assemble_road_graph(VERSION, mode, bbox, *_database_rows(nodes, edges, bbox, mode))


BBOXES = [
    BBox(106.79, -6.21, 106.81, -6.19),            # everything
    BBox(106.7995, -6.2005, 106.8005, -6.1965),    # the first column
    BBox(106.8015, -6.1985, 106.8025, -6.1975),    # the middle
    BBox(106.8025, -6.2005, 106.8035, -6.1995),    # around the edge to the node without a location
    BBox(106.70, -6.30, 106.71, -6.29),            # nothing
]


@pytest.mark.parametrize("mode", list(Mode))
@pytest.mark.parametrize("bbox", BBOXES)
def test_city_graph_reads_what_the_database_read_returns(bbox, mode):
    nodes, edges = _rows()
    expected = _database_read(nodes, edges, bbox, mode)
    got = CityGraph.build(VERSION, nodes, edges).road_graph(bbox, mode)
    assert (got.graph_version, got.mode, got.bbox) == (VERSION, mode, bbox)
    assert sorted(got.edges, key=lambda e: e.edge_id) == sorted(expected.edges, key=lambda e: e.edge_id)
    assert [e.edge_id for e in got.edges] == sorted(e.edge_id for e in got.edges)
    assert got.nodes == expected.nodes
    assert got.rejected == expected.rejected


def test_rejections_are_counted_per_bbox():
    nodes, edges = _rows()
    city = CityGraph.build(VERSION, nodes, edges)
    everything = city.road_graph(BBOXES[0], Mode.WALK)
    assert everything.rejected == {"invalid_length": 1, "missing_geometry": 1, "missing_endpoint_node": 2,
                                   "node_without_geometry": 1}
    assert 50 in everything.edges_by_id() and 50 not in city.road_graph(BBOXES[0], Mode.BIKE).edges_by_id()
    assert city.road_graph(BBOXES[-1], Mode.WALK).edges == []


def test_bbox_test_is_inclusive_and_rounds_like_postgis():
    # A box that ends exactly where the bbox starts overlaps it (PostGIS && is inclusive) ...
    boxes = BoxIndex([(106.79, -6.21, 106.80, -6.20), (106.79, -6.21, 106.80 - 1e-9, -6.20), (None,) * 4])
    bbox = BBox(106.80, -6.20, 106.81, -6.19)
    # ... and so does one 1e-9 degrees short of it: PostGIS compares float4 boxes rounded outward.
    assert boxes.overlapping(bbox).tolist() == [True, True, False]
    assert not BoxIndex([(106.79, -6.21, 106.799, -6.20)]).overlapping(bbox).any()


def test_edges_are_shared_between_requests():
    nodes, edges = _rows()
    city = CityGraph.build(VERSION, nodes, edges)
    first, second = city.road_graph(BBOXES[0], Mode.WALK), city.road_graph(BBOXES[0], Mode.WALK)
    assert first.edges[0] is second.edges[0]  # frozen RoadEdge objects, not copies
    assert first.edges is not second.edges and first.nodes is not second.nodes


# ---------------------------------------------------------------- OsmRepository with the city graph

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
            raise RuntimeError('relation "osm.graph_version" does not exist')
        return dict(version=self.db.version, status="active", osm_timestamp=None, built_at=None,
                    node_count=None, edge_count=None)

    async def fetch(self, sql, *args, timeout=None):
        nodes, edges = _rows()
        if sql == repo_module._SQL_CITY_NODES:
            self.db.log.append(("city nodes", args))
            if self.db.release is not None:
                await self.db.release.wait()
            if self.db.fail:
                raise ConnectionError("load failed")
            return nodes
        if sql == repo_module._SQL_CITY_EDGES:
            self.db.log.append(("city edges", args))
            return edges
        self.db.log.append(("bbox read", args))
        if self.db.gate is not None:
            await self.db.gate.wait()
        bbox = BBox(*args[1:5])
        mode = Mode.BIKE if "bike_allowed\n" in sql.split("AND e.")[-1] else Mode.WALK
        node_rows, edge_rows = _database_rows(nodes, edges, bbox, mode)
        return node_rows if "node_id IN" in sql else edge_rows


class FakeDb:
    def __init__(self, release: asyncio.Event | None = None, fail: bool = False):
        self.log: list = []
        self.version = VERSION
        self.release = release
        self.fail = fail
        self.gate: asyncio.Event | None = None  # holds bbox reads until set
        self.broken_schema = False

    @asynccontextmanager
    async def connection(self):
        yield FakeConnection(self)

    def count(self, kind):
        return sum(1 for entry in self.log if entry[0] == kind)


async def test_routes_read_the_database_until_the_city_graph_is_loaded():
    release = asyncio.Event()
    db = FakeDb(release=release)
    repo = OsmRepository(db, version_cache_ttl_s=0, city_graph=True)
    bbox = BBOXES[1]
    before = await repo.read_road_graph(bbox, Mode.WALK, include_geometry=False)
    assert db.count("bbox read") == 2 and repo.city_graph.loading  # the load runs in the background
    release.set()
    await repo.city_graph.wait()
    after = await repo.read_road_graph(bbox, Mode.WALK, include_geometry=False)
    assert db.count("bbox read") == 2 and db.count("city nodes") == 1  # served from memory
    assert sorted(after.edges, key=lambda e: e.edge_id) == sorted(before.edges, key=lambda e: e.edge_id)
    assert after.nodes == before.nodes and after.rejected == before.rejected
    # The whole-graph load has its own statement_timeout instead of the pool's 1.5 s.
    assert ("execute", ("120000",)) in db.log


async def test_geometry_reads_and_disabled_cache_still_use_the_database():
    db = FakeDb()
    repo = OsmRepository(db, version_cache_ttl_s=0, city_graph=True)
    await repo.warm_city_graph()
    await repo.city_graph.wait()
    await repo.read_road_graph(BBOXES[1], Mode.WALK, include_geometry=True)
    assert db.count("bbox read") == 2
    off = FakeDb()
    plain = OsmRepository(off, version_cache_ttl_s=0)
    await plain.warm_city_graph()
    await plain.read_road_graph(BBOXES[1], Mode.WALK, include_geometry=False)
    assert plain.city_graph is None and off.count("city nodes") == 0 and off.count("bbox read") == 2


async def test_a_new_graph_version_is_loaded_and_the_old_one_is_not_served():
    db = FakeDb()
    repo = OsmRepository(db, version_cache_ttl_s=0, city_graph=True)
    await repo.warm_city_graph()
    await repo.city_graph.wait()
    db.version = "v2"
    graph = await repo.read_road_graph(BBOXES[1], Mode.WALK, include_geometry=False)
    assert graph.graph_version == "v2" and db.count("bbox read") == 2  # the database, not v1 from memory
    await repo.city_graph.wait()
    assert repo.city_graph.key == "v2"


async def test_a_failed_load_is_retried_later_not_on_every_request():
    db = FakeDb(fail=True)
    repo = OsmRepository(db, version_cache_ttl_s=0, city_graph=True, city_graph_retry_s=3600)
    for _ in range(3):
        await repo.read_road_graph(BBOXES[1], Mode.WALK, include_geometry=False)
        await repo.city_graph.wait()
    assert db.count("city nodes") == 1 and db.count("bbox read") == 6


async def test_background_value_retries_after_retry_s():
    now = [0.0]
    value: BackgroundValue[int] = BackgroundValue("test", retry_s=10, clock=lambda: now[0])
    calls = []

    async def failing():
        calls.append(1)
        raise RuntimeError("down")

    value.request("k", failing)
    await value.wait()
    value.request("k", failing)
    await value.wait()
    assert len(calls) == 1 and value.get("k") is None
    now[0] = 11

    async def working():
        return 42

    value.request("k", working)
    await value.wait()
    assert value.get("k") == 42 and value.get("other") is None


async def test_database_fallback_reads_are_capped_while_the_graph_loads():
    """Review of #135: until the graph is in memory, route reads use the database (the path that ran
    the pool dry in #111), so only route_fallback.slots of them run at once; the rest get route_busy."""
    db = FakeDb(release=asyncio.Event())  # the city graph load never finishes in this test
    db.gate = asyncio.Event()
    repo = OsmRepository(db, version_cache_ttl_s=0, city_graph=True, route_fallback=RouteFallbackLimit(1, 0.05))
    first = asyncio.create_task(repo.read_road_graph(BBOXES[1], Mode.WALK, include_geometry=False))
    while db.count("bbox read") < 2:
        await asyncio.sleep(0)
    with pytest.raises(CacheUnavailable) as busy:
        await repo.read_road_graph(BBOXES[1], Mode.WALK, include_geometry=False)
    assert busy.value.reason == CacheUnavailable.ROUTE_BUSY and busy.value.status_code == 503
    assert db.count("bbox read") == 2  # the refused read never touched the database
    db.gate.set()
    await first
    db.release.set()
    await repo.close()


async def test_a_read_waiting_for_a_fallback_slot_is_served_from_memory_once_loaded():
    db = FakeDb(release=asyncio.Event())
    db.gate = asyncio.Event()
    repo = OsmRepository(db, version_cache_ttl_s=0, city_graph=True, route_fallback=RouteFallbackLimit(1, 30))
    first = asyncio.create_task(repo.read_road_graph(BBOXES[1], Mode.WALK, include_geometry=False))
    while db.count("bbox read") < 2:
        await asyncio.sleep(0)
    waiting = asyncio.create_task(repo.read_road_graph(BBOXES[1], Mode.WALK, include_geometry=False))
    await asyncio.sleep(0.01)
    db.release.set()  # the graph finishes loading while the second read waits for the slot
    await repo.city_graph.wait()
    db.gate.set()
    from_db, from_memory = await first, await waiting
    assert db.count("bbox read") == 2  # the waiting read did not go to the database
    assert sorted(from_memory.edges, key=lambda e: e.edge_id) == sorted(from_db.edges, key=lambda e: e.edge_id)


async def test_start_up_warm_up_never_fails_on_an_untranslated_database_error():
    db = FakeDb()
    db.broken_schema = True  # e.g. UndefinedTableError while the schemas are being restored
    repo = OsmRepository(db, version_cache_ttl_s=0, city_graph=True)
    await repo.warm_city_graph()  # logged, not raised
    assert not repo.city_graph.loading and db.count("city nodes") == 0


def test_rss_is_reported_where_the_platform_has_it():
    rss = rss_mb()
    assert rss is None or rss > 0
