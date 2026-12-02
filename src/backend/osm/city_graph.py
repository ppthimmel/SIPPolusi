"""The whole road graph of one graph_version, held in memory (issue #111).

Route planning used to read the request's subgraph from the OSM Cache DB on every
POST /v1/routes. A 5-8 km trip reads tens of thousands of edges; at 1 req/s a run of
such trips held every pooled connection and the next requests got 503 (load test of
1 December 2026, docs/devops/route-memory-cache.md). The graph changes only when a new
graph_version is activated, so the Cache API loads it once and cuts each request's
subgraph out of memory.

CityGraph.road_graph(bbox, mode) returns what OsmRepository.read_road_graph(bbox, mode,
include_geometry=False) returns from the database:

- the same edges: those of the mode whose bounding box overlaps bbox (PostGIS &&),
  with the same float4 rounding (box_bounds, BoxIndex);
- the same validation: edge_reject_reason is shared with assemble_road_graph, and the
  same rejected counts for the edges inside bbox;
- edges in edge_id order (the database returns them in no particular order).
"""
from __future__ import annotations

import sys
from collections import Counter
from collections.abc import Iterable, Mapping
from dataclasses import dataclass, replace
from typing import Any

import numpy as np

from .graph import (REJECT_DUPLICATE_ID, REJECT_ENDPOINT_MISMATCH, REJECT_INVALID_LENGTH, REJECT_MISSING_ENDPOINT,
                    REJECT_MISSING_GEOMETRY, REJECT_NODE_WITHOUT_GEOMETRY, REJECT_NOT_ALLOWED, edge_reject_reason,
                    road_edge_from_row)
from .models import BBox, Mode, RoadEdge, RoadGraph, RoadNode

# Rejection reasons by code; 0 = kept.
_REASONS = (None, REJECT_NOT_ALLOWED, REJECT_DUPLICATE_ID, REJECT_MISSING_ENDPOINT, REJECT_MISSING_GEOMETRY,
            REJECT_INVALID_LENGTH, REJECT_ENDPOINT_MISMATCH)
_CODE = {reason: code for code, reason in enumerate(_REASONS)}


def _float4_down(values: np.ndarray) -> np.ndarray:
    single = values.astype(np.float32)
    single = np.where(single.astype(np.float64) > values, np.nextafter(single, np.float32(-np.inf)), single)
    return single.astype(np.float64)


def _float4_up(values: np.ndarray) -> np.ndarray:
    single = values.astype(np.float32)
    single = np.where(single.astype(np.float64) < values, np.nextafter(single, np.float32(np.inf)), single)
    return single.astype(np.float64)


class BoxIndex:
    """Bounding boxes of many geometries, for the PostGIS `geom && ST_MakeEnvelope(bbox)` test.

    PostGIS compares float4 boxes rounded outward, inclusive on every side; this does the
    same, so a geometry on the edge of a bbox is selected here exactly when the database
    would select it. A row without a geometry (bounds None) never overlaps anything.
    """

    __slots__ = ("min_lon", "min_lat", "max_lon", "max_lat")

    def __init__(self, bounds: Iterable[tuple[Any, Any, Any, Any]]):
        array = np.array([[np.nan if v is None else v for v in b] for b in bounds], dtype=np.float64).reshape(-1, 4)
        self.min_lon, self.min_lat = _float4_down(array[:, 0]), _float4_down(array[:, 1])
        self.max_lon, self.max_lat = _float4_up(array[:, 2]), _float4_up(array[:, 3])

    def __len__(self) -> int:
        return len(self.min_lon)

    def overlapping(self, bbox: BBox) -> np.ndarray:
        """Boolean mask of the boxes that overlap bbox."""
        lo = _float4_down(np.array([bbox.min_lon, bbox.min_lat], dtype=np.float64))
        hi = _float4_up(np.array([bbox.max_lon, bbox.max_lat], dtype=np.float64))
        return ((self.min_lon <= hi[0]) & (self.max_lon >= lo[0])
                & (self.min_lat <= hi[1]) & (self.max_lat >= lo[1]))


@dataclass(slots=True)
class _ModeEdges:
    """Edges a mode may use (the rows `AND e.<access column>` returns), in edge_id order."""

    edges: list[RoadEdge]
    reasons: np.ndarray  # int8 code in _REASONS per edge; 0 = kept
    boxes: BoxIndex


class CityGraph:
    """Every node and edge of one graph_version, validated once per mode."""

    def __init__(self, version: str, nodes: dict[int, RoadNode], nodes_without_geometry: frozenset[int],
                 by_mode: dict[Mode, _ModeEdges]):
        self.version = version
        self.nodes = nodes
        self._nodes_without_geometry = nodes_without_geometry
        self._by_mode = by_mode

    @property
    def node_count(self) -> int:
        return len(self.nodes) + len(self._nodes_without_geometry)

    @property
    def edge_count(self) -> int:
        return len({e.edge_id for m in self._by_mode.values() for e in m.edges})

    @classmethod
    def build(cls, version: str, node_rows: Iterable[Mapping[str, Any]],
              edge_rows: Iterable[Mapping[str, Any]]) -> CityGraph:
        """node_rows: node_id, lon, lat, tags. edge_rows: the columns of read_road_graph without
        coordinates, plus min_lon, min_lat, max_lon, max_lat (the edge geometry's extent, None
        without a geometry). Rows of the whole graph_version, edges in edge_id order."""
        nodes: dict[int, RoadNode] = {}
        without_geometry: set[int] = set()
        for r in node_rows:
            if r["lon"] is None or r["lat"] is None:
                without_geometry.add(r["node_id"])
            else:
                nodes[r["node_id"]] = RoadNode(r["node_id"], r["lon"], r["lat"], r.get("tags") or {})

        rows: list[tuple[RoadEdge, bool, tuple]] = []
        for r in edge_rows:
            edge = road_edge_from_row(r)
            # Many edges share a highway class or a street name: keep one copy of each string.
            if edge.highway is not None or edge.name is not None:
                edge = _with_interned_strings(edge)
            rows.append((edge, bool(r["has_geometry"]), (r["min_lon"], r["min_lat"], r["max_lon"], r["max_lat"])))

        by_mode: dict[Mode, _ModeEdges] = {}
        for mode in Mode:
            edges: list[RoadEdge] = []
            reasons: list[int] = []
            bounds: list[tuple] = []
            seen: set[int] = set()
            for edge, has_geometry, box in rows:
                # The database query only returns edges the mode may use that have a geometry
                # (a NULL geometry never overlaps a bbox); every other edge is never in a RoadGraph.
                if not mode.allows(edge) or box[0] is None:
                    continue
                edges.append(edge)
                reasons.append(_CODE[edge_reject_reason(edge, has_geometry, mode, nodes, seen)])
                bounds.append(box)
            by_mode[mode] = _ModeEdges(edges, np.array(reasons, dtype=np.int8), BoxIndex(bounds))
        return cls(version, nodes, frozenset(without_geometry), by_mode)

    def road_graph(self, bbox: BBox, mode: Mode) -> RoadGraph:
        """The RoadGraph read_road_graph(bbox, mode, include_geometry=False) would read."""
        part = self._by_mode[mode]
        inside = np.flatnonzero(part.boxes.overlapping(bbox))
        codes = part.reasons[inside]
        rejected: Counter[str] = Counter()
        for code, count in enumerate(np.bincount(codes, minlength=len(_REASONS))):
            if code and count:
                rejected[_REASONS[code]] = int(count)
        if self._nodes_without_geometry:
            # The database reads the endpoint nodes of every edge in bbox and counts those without a location.
            ends = {n for i in inside for n in (part.edges[i].u, part.edges[i].v)}
            missing = len(ends & self._nodes_without_geometry)
            if missing:
                rejected[REJECT_NODE_WITHOUT_GEOMETRY] = missing
        edges = [part.edges[i] for i in inside[codes == 0]]
        all_nodes = self.nodes
        nodes = {}
        for e in edges:
            nodes[e.u] = all_nodes[e.u]
            nodes[e.v] = all_nodes[e.v]
        return RoadGraph(graph_version=self.version, mode=mode, bbox=bbox, nodes=nodes, edges=edges,
                         rejected=dict(rejected))


def _with_interned_strings(edge: RoadEdge) -> RoadEdge:
    return replace(edge, highway=sys.intern(edge.highway) if edge.highway is not None else None,
                   name=sys.intern(edge.name) if edge.name is not None else None)
