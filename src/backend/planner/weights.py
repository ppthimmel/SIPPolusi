"""attach_edge_weights (Tabel 3.6 Resolver Bobot Ruas dan Confidence Score, R11, UT-BE-07).

Each subgraph edge gets the exposure index I_e,t and confidence score of its
EdgeWeight. An edge without a usable estimate (no row, or exposure_index NULL)
gets the median exposure index of the bbox with confidence 0 and is counted in
missing_edge_count; it is never a silent zero. When the bbox has no usable
estimate at all there is no median to use, and CacheUnavailable(cache_empty) is
raised instead of inventing one.
"""
from __future__ import annotations

import re
from collections import Counter
from statistics import median

from osm.errors import CacheUnavailable
from osm.models import Mode, ModeProfile, RoadEdge, Subgraph
from pollution.models import EdgeWeight, PollutionRead
from route_model.costs import travel_time

from .models import ESTIMATE, IMPUTED_MEDIAN, PlannedEdge, WeightStatus


def _concentration(weight: EdgeWeight | None, pollutant: str) -> float | None:
    if weight is None:
        return None
    return weight.pm25_ugm3 if pollutant == "pm25" else weight.no2_ugm3


def _travel_time_s(edge: RoadEdge, profile: ModeProfile) -> float:
    # profile.speed_mps comes from the configurable OSM mode speed settings.
    # Keep defaults and assumptions aligned with route_model/astar_osm.py and
    # docs/experiments/TI-AI-06/README.md when changing the time calculation.
    return travel_time(edge.length_m, profile.speed_mps)


def attach_edge_weights(
    subgraph: Subgraph,
    read: PollutionRead,
    profile: ModeProfile,
    pollutant: str = "pm25",
) -> tuple[list[PlannedEdge], WeightStatus]:
    """Pair every subgraph edge with its EdgeWeight by edge_id (UT-BE-07)."""
    by_edge = read.weights_by_edge_id()
    usable = [w.exposure_index for w in read.weights if w.exposure_index is not None]
    if not usable:
        raise CacheUnavailable(
            f"Tidak ada estimasi polusi yang dapat dipakai di wilayah permintaan "
            f"(time window {read.window.time_window_start:%Y-%m-%dT%H:%M:%SZ}, "
            f"0 dari {len(subgraph.edges)} ruas subgraf).",
            CacheUnavailable.CACHE_EMPTY,
        )
    fill = float(median(usable))

    edges: list[PlannedEdge] = []
    missing = concentration_missing = 0
    for e in subgraph.edges:
        weight = by_edge.get(e.edge_id)
        estimated = weight is not None and weight.exposure_index is not None
        if not estimated:
            missing += 1
        concentration = _concentration(weight, pollutant)
        if concentration is None:
            concentration_missing += 1
        edges.append(PlannedEdge(
            edge_id=e.edge_id, u=e.u, v=e.v, length_m=e.length_m, highway=e.highway, oneway=e.oneway,
            bidirectional=profile.mode is Mode.WALK or not e.oneway,
            travel_time_s=round(_travel_time_s(e, profile), 3),
            exposure_index=weight.exposure_index if estimated else fill,
            confidence_score=(weight.confidence_score or 0.0) if estimated else 0.0,
            weight_source=ESTIMATE if estimated else IMPUTED_MEDIAN,
            concentration_ugm3=concentration,
            pm25_ugm3=weight.pm25_ugm3 if weight else None,
            no2_ugm3=weight.no2_ugm3 if weight else None,
            estimation_source=weight.estimation_source if weight else None,
        ))

    status = WeightStatus(
        time_window_start=read.window.time_window_start,
        time_window_end=read.window.time_window.end,
        data_stale=read.data_stale,
        age_minutes=round(read.age_s / 60, 1),
        edge_count=len(edges),
        estimated_edge_count=len(edges) - missing,
        missing_edge_count=missing,
        imputed_exposure_index=round(fill, 4) if missing else None,
        concentration_missing_count=concentration_missing,
        excluded_rows=dict(read.excluded),
    )
    return edges, status


def count_sources(edges: list[PlannedEdge], weights: dict[int, EdgeWeight]) -> tuple[dict[str, int], dict[str, int]]:
    """Counts of estimation_source and background_source over the subgraph's estimates."""
    estimation: Counter[str] = Counter()
    background: Counter[str] = Counter()
    for e in edges:
        w = weights.get(e.edge_id)
        if e.weight_source == ESTIMATE and w is not None:
            estimation[w.estimation_source or "unknown"] += 1
            background[w.background_source or "none"] += 1
    return dict(estimation), dict(background)


def downscaling_fallbacks(edges: list[PlannedEdge], model_metadata: dict) -> tuple[str, ...]:
    """Pollutants whose estimates came from the fallback instead of the registered
    downscaling model (model_metadata[pollutant].fallback_reason, TI-AI-05).

    model_metadata is the window's (PollutionRepository.window_model_metadata); it
    applies only when the subgraph has estimates at all."""
    if not any(e.weight_source == ESTIMATE for e in edges):
        return ()
    return tuple(sorted(p for p, m in model_metadata.items() if isinstance(m, dict) and m.get("fallback_reason")))


#: Per-pollutant source of a request subgraph whose edges (or the grid cells under them) used more than one method:
#: MIXED when a downscaling model took part alongside IDW, MIXED_IDW when every method was an IDW variant.
MIXED = "mixed"
MIXED_IDW = "mixed_idw"
_IDW_SOURCE = re.compile(r"idw|idw_p\d+(?:\.\d+)?_(?:all|k\d+)")


def is_idw_source(source: str) -> bool:
    """IDW sources: the fallback "idw" and configured parameter sets such as "idw_p1_all" or "idw_p2_k8"."""
    return source == MIXED_IDW or bool(_IDW_SOURCE.fullmatch(source))


def estimated_metadata_ids(edges: list[PlannedEdge], weights: dict[int, EdgeWeight]) -> tuple[set[int], bool]:
    """metadata_id of the edges whose weight is an estimate (not the imputed median): the edges
    pollutant_sources describes, the same ones count_sources counts. The flag is True when some of them are
    legacy rows without a metadata_id (their per-row metadata is not read without lineage)."""
    ids: set[int] = set()
    legacy = False
    for e in edges:
        w = weights.get(e.edge_id)
        if e.weight_source == ESTIMATE and w is not None:
            if w.metadata_id is None:
                legacy = True
            else:
                ids.add(w.metadata_id)
    return ids, legacy


def pollutant_sources(edge_metadata: list[dict]) -> dict[str, str]:
    """Estimation method of each pollutant over the request subgraph's estimated edges (the same edges
    count_sources counts), e.g. pm25 → idw_p1_all
    (ground-sensor interpolation, the configured method) and no2 → idw_xgboost_residual.

    edge_metadata: the distinct model_metadata values of those edges (their metadata_id rows,
    PollutionRepository.model_metadata_by_id). Each pollutant entry names its source and, when the Data Worker
    recorded them, the sources of the grid cells the edge crosses (cell_sources). One method over all of them gives
    its name; several give MIXED (model and IDW) or MIXED_IDW (IDW variants only), never the method of one edge.
    The combined estimation_source of a window with one IDW and one model pollutant is "hybrid", which alone
    cannot tell which pollutant used ground sensors only. Empty without estimates or for legacy rows."""
    found: dict[str, set[str]] = {}
    for metadata in edge_metadata:
        for p in ("pm25", "no2"):
            item = metadata.get(p) if isinstance(metadata, dict) else None
            if not isinstance(item, dict):
                continue
            cells = item.get("cell_sources")
            names = cells if isinstance(cells, list) and cells else [item.get("source")]
            found.setdefault(p, set()).update(n for n in names if isinstance(n, str) and n != MIXED)
    out = {}
    for p, names in sorted(found.items()):
        if len(names) == 1:
            out[p] = names.pop()
        elif names:
            out[p] = MIXED_IDW if all(is_idw_source(n) for n in names) else MIXED
    return out
