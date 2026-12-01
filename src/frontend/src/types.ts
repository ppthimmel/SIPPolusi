// Frontend view of the API contract (design document subbab 3.5.2, IRouteQuery and
// IExposureSurface). The wire format is normalised into these types by api.ts so
// the rest of the UI never touches raw API data.

export type Mode = "walk" | "bike";
export type Pollutant = "pm25" | "no2";
export type RouteSource = "policy" | "baseline";
/** Why the recommended route is the fastest (baseline) route. The model_* values and
 *  policy_unavailable are what the Backend sends (TI-SE-07/08: Backend fallback and
 *  the in-process baseline provider); the policy_* / invalid_route values are the
 *  Route Model's own fallback reasons named in the design (Kode 3.2). */
export type FallbackReason =
  | "model_timeout"
  | "model_unavailable"
  | "model_error"
  | "model_invalid_response"
  | "model_no_route"
  | "policy_unavailable"
  | "policy_timeout"
  | "policy_error"
  | "invalid_route";
export type HeatLayer = "combined" | "pm25" | "no2";

export interface Point {
  lat: number;
  lon: number;
}

export interface Preference {
  /** Weight on travel time. */
  alpha: number;
  /** Weight on exposure; always 1 - alpha. */
  beta: number;
}

export interface RouteRequest {
  origin: Point;
  destination: Point;
  mode: Mode;
  pollutant: Pollutant;
  preference: Preference;
}

/** "index_min" = indeks·menit (the design's unit); "ug_min_m3" is what the
 *  contract's sample response carries when no index is sent. */
export type ExposureUnit = "index_min" | "ug_min_m3";

export interface RouteResult {
  role: "recommended" | "comparison";
  routeSource: RouteSource;
  /** null when the Backend did not say. */
  preferenceApplied: boolean | null;
  travelTimeMin: number;
  distanceM: number;
  exposure: number;
  /** null when the Backend sent no score. */
  confidence: number | null;
  /** [lon, lat] pairs. */
  coordinates: [number, number][];
}

export interface RouteMetadata {
  requestId: string | null;
  timeWindowStart: string | null;
  dataStale: boolean;
  missingEdgeCount: number;
  fallbackReason: FallbackReason | null;
  downscalingVersion: string | null;
  /** metadata.estimation.source: "idw" (ground sensors only), "stgnn"/"hybrid"
   *  (downscaling model), "mixed", or null when the server did not say. */
  estimationSource: string | null;
  /** Pollutants estimated by the IDW fallback instead of the registered model. */
  downscalingFallback: Pollutant[];
  /** metadata.estimation.pollutant_sources: each pollutant's method, e.g. pm25 "idw_p1_all" (ground-sensor
   *  interpolation, the configured method) and no2 "idw_xgboost_residual" (downscaling model). */
  pollutantSources: Partial<Record<Pollutant, string>>;
  routePolicyVersion: string | null;
  /** Version of the OSM road graph the route was computed on. */
  graphVersion: string | null;
  deltaTravelTimeMin: number | null;
  deltaExposurePct: number | null;
  disclaimer: string | null;
}

export interface RouteResponse {
  recommended: RouteResult;
  /** null when the Backend returned only one route. */
  comparison: RouteResult | null;
  exposureUnit: ExposureUnit;
  metadata: RouteMetadata;
}

/** The three route options of a search, by the travel-time weight α they were computed with:
 *  "cleanest" α = 0 (exposure only), "balanced" α = 0.5, "fastest" α = 1 (travel time only). */
export type RouteOptionKey = "cleanest" | "balanced" | "fastest";

export interface RouteOption {
  /** The option this row is named after and navigates as: the first one (in the order cleanest,
   *  balanced, fastest) it answers, except that a merged row is never "balanced". */
  key: RouteOptionKey;
  /** Every option that gave this same route; duplicates are shown once. */
  keys: RouteOptionKey[];
  route: RouteResult;
}

/** What one search shows: its distinct routes in option order, and the fastest route the
 *  others are compared with. */
export interface RouteOptions {
  options: RouteOption[];
  fastest: RouteResult;
  /** Options that could not be computed (their request failed, or the Backend fell back to the
   *  fastest route); the fastest route stands in for them. */
  unavailable: RouteOptionKey[];
  exposureUnit: ExposureUnit;
  metadata: RouteMetadata;
}

/** One road segment (zoom >= 14) or aggregated grid cell (zoom < 14). */
export interface SurfaceFeature {
  geometry: GeoJSON.Geometry;
  name: string | null;
  exposureIndex: number | null;
  pm25: number | null;
  no2: number | null;
  confidence: number | null;
}

export interface ExposureSurface {
  features: SurfaceFeature[];
  timeWindowStart: string | null;
  dataStale: boolean;
}

export interface BBox {
  minLon: number;
  minLat: number;
  maxLon: number;
  maxLat: number;
}

/** A place from POST /v1/geocode/search or /reverse (TI-SE-12). */
export interface Place extends Point {
  name: string;
  /** Street, district and city; empty when unknown. */
  description: string;
}

export interface PlaceSearchResult {
  places: Place[];
  /** No place in the study area, but the provider knows one outside it. */
  outsideStudyArea: boolean;
}

