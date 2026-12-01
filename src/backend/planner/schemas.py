"""API models: RouteRequest in (Kode 3.1) and solver input out (IRouteSolve, Kode 3.3)."""
from __future__ import annotations

from datetime import datetime
from typing import Literal

from pydantic import BaseModel, Field, model_validator

from osm.models import Mode
from osm.schemas import PointModel

PREFERENCE_TOLERANCE = 1e-6


class PreferenceIn(BaseModel):
    alpha: float = Field(ge=0, le=1, strict=True, description="Bobot waktu tempuh α, tanpa satuan, 0–1")
    beta: float = Field(ge=0, le=1, strict=True, description="Bobot paparan β, tanpa satuan, 0–1; α + β = 1 (toleransi 1e-6)")

    @model_validator(mode="after")
    def validate_sum(self) -> PreferenceIn:
        if abs(self.alpha + self.beta - 1) > PREFERENCE_TOLERANCE:
            raise ValueError(f"preference.alpha + preference.beta harus 1 (sekarang {self.alpha + self.beta:g}).")
        return self


class RouteRequestIn(BaseModel):
    """RouteRequest (Tabel 3.3, Kode 3.1)."""

    origin: PointModel
    destination: PointModel
    mode: Mode
    pollutant: Literal["pm25", "no2"] = Field("pm25", description="Polutan untuk concentration_ugm3 per ruas")
    preference: PreferenceIn


class SnappedPointOut(BaseModel):
    lat: float
    lon: float
    node_id: int
    snap_distance_m: float


class PreferenceOut(BaseModel):
    alpha: float
    beta: float


class RouteContextOut(BaseModel):
    mode: Mode
    speed_mps: float
    preference: PreferenceOut
    pollutant: str
    bbox: list[float]
    origin: SnappedPointOut
    destination: SnappedPointOut
    same_node: bool


class WeightStatusOut(BaseModel):
    time_window_start: datetime
    time_window_end: datetime
    data_stale: bool
    age_minutes: float
    edge_count: int
    estimated_edge_count: int
    missing_edge_count: int = Field(description="Ruas tanpa estimasi; exposure_index diisi median, confidence 0")
    imputed_exposure_index: float | None = Field(description="Median exposure_index bbox yang dipakai mengisi ruas tanpa estimasi")
    concentration_missing_count: int = Field(description="Ruas tanpa concentration_ugm3 untuk polutan yang diminta (tidak diisi)")
    excluded_rows: dict[str, int]


class SourceOut(BaseModel):
    graph_version: str
    osm_timestamp: datetime | None
    pollution_model_version: str | None
    pollution_coverage_ratio: float | None
    estimation_sources: dict[str, int]
    background_sources: dict[str, int]
    rejected_graph_rows: dict[str, int]
    downscaling_fallback: list[str] = Field(
        default_factory=list, description="Polutan yang estimasinya dari fallback, bukan model downscaling terdaftar")
    pollutant_sources: dict[str, str] = Field(
        default_factory=dict, description=(
            "Metode estimasi per polutan atas ruas subgraf yang berestimasi; mixed = model dan IDW, "
            "mixed_idw = beberapa varian IDW"))


class SolverNodeOut(BaseModel):
    id: int
    lon: float
    lat: float


class SolverEdgeOut(BaseModel):
    id: int
    u: int
    v: int
    length_m: float
    highway: str | None
    oneway: bool
    bidirectional: bool = Field(description="Moda ini juga boleh v → u")
    travel_time_s: float
    exposure_index: float
    confidence_score: float
    weight_source: Literal["estimate", "imputed_median"]
    concentration_ugm3: float | None
    pm25_ugm3: float | None
    no2_ugm3: float | None
    estimation_source: str | None


class SolverInputOut(BaseModel):
    request_id: str
    context: RouteContextOut
    weights: WeightStatusOut
    source: SourceOut
    origin_node: int
    destination_node: int
    node_count: int
    edge_count: int
    nodes: list[SolverNodeOut] | None = Field(description="null bila summary=true")
    edges: list[SolverEdgeOut] | None = Field(description="null bila summary=true")
