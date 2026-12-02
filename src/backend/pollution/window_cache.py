"""The EdgeWeights of one complete time window, held in memory (issue #111).

Every POST /v1/routes read the request bbox's weights from the Spatial Pollution Cache
DB. A complete window does not change until the Data Worker writes it again (which gives
it a new completed_at), and every route in the hour reads the same one, so the Cache API
loads the latest window once and answers route reads from memory
(docs/devops/route-memory-cache.md).

WindowWeights.read(bbox, graph_version, mode) returns the weights and excluded counts
PollutionRepository.read_pollution_weight(..., lineage=False) returns from the database:
the rows whose geometry's bounding box overlaps bbox (same float4 rounding, osm.city_graph.BoxIndex),
filtered by graph_version and mode in the same order, in edge_id order.
"""
from __future__ import annotations

from collections.abc import Iterable, Mapping
from datetime import datetime
from typing import Any

import numpy as np

from osm.city_graph import BoxIndex
from osm.models import BBox, Mode

from .models import EdgeWeight, WindowInfo

# walk_allowed / bike_allowed of the row's road edge: NULL (edge not in that graph_version), false, true.
_NO_EDGE, _NOT_ALLOWED, _ALLOWED = -1, 0, 1


def window_key(window: WindowInfo) -> tuple[datetime, datetime | None]:
    """A window's identity: rewriting it sets a new completed_at."""
    return window.time_window_start, window.completed_at


def _access(value: Any) -> int:
    return _NO_EDGE if value is None else _ALLOWED if value else _NOT_ALLOWED


class WindowWeights:
    def __init__(self, window: WindowInfo, rows: Iterable[Mapping[str, Any]]):
        """rows: the columns of the route weight query without lineage, plus min_lon, min_lat,
        max_lon, max_lat (extent of the row's geometry, None without one), in edge_id order."""
        self.window = window
        start = window.time_window_start
        strings: dict[str, str] = {}

        def shared(value: str | None) -> str | None:
            # A window repeats a handful of source, version and model names on every row.
            return None if value is None else strings.setdefault(value, value)

        weights: list[EdgeWeight] = []
        versions: dict[str | None, int] = {}
        version_codes: list[int] = []
        walk: list[int] = []
        bike: list[int] = []
        bounds: list[tuple] = []
        for r in rows:
            weights.append(EdgeWeight(
                edge_id=r["edge_id"], time_window_start=start,
                pm25_ugm3=r["pm25_ugm3"], no2_ugm3=r["no2_ugm3"], exposure_index=r["exposure_index"],
                confidence_score=r["confidence_score"], background_source=shared(r["background_source"]),
                estimation_source=shared(r["estimation_source"]), graph_version=shared(r["graph_version"]),
                model_version=shared(r["model_version"]), metadata_id=r["metadata_id"]))
            version_codes.append(versions.setdefault(r["graph_version"], len(versions)))
            walk.append(_access(r["walk_allowed"]))
            bike.append(_access(r["bike_allowed"]))
            bounds.append((r["min_lon"], r["min_lat"], r["max_lon"], r["max_lat"]))
        self.weights = weights
        self._versions = versions
        self._version_codes = np.array(version_codes, dtype=np.int32)
        self._access = {Mode.WALK: np.array(walk, dtype=np.int8), Mode.BIKE: np.array(bike, dtype=np.int8)}
        self._boxes = BoxIndex(bounds)

    @property
    def key(self) -> tuple[datetime, datetime | None]:
        return window_key(self.window)

    def __len__(self) -> int:
        return len(self.weights)

    def read(self, bbox: BBox, graph_version: str | None, mode: Mode | None) -> tuple[list[EdgeWeight], dict[str, int]]:
        """(weights, excluded) for bbox, as read_pollution_weight filters the database rows."""
        keep = self._boxes.overlapping(bbox)
        excluded: dict[str, int] = {}
        if graph_version is not None:
            other = keep & (self._version_codes != self._versions.get(graph_version, -1))
            if other.any():
                excluded["other_graph_version"] = int(other.sum())
                keep &= ~other
        if mode is not None:
            access = self._access[mode]
            for name, code in (("edge_not_in_graph", _NO_EDGE), ("not_allowed_for_mode", _NOT_ALLOWED)):
                hit = keep & (access == code)
                if hit.any():
                    excluded[name] = int(hit.sum())
                    keep &= ~hit
        weights = self.weights
        return [weights[i] for i in np.flatnonzero(keep)], excluded
