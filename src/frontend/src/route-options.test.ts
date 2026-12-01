import { afterEach, describe, expect, it, vi } from "vitest";
import { buildRouteRequest, combineOptions, fetchRouteOptions, optionTitle, routeFor } from "./route-options";
import type { RouteResponse, RouteResult } from "./types";

const a = { lat: -6.2088, lon: 106.8456 };
const b = { lat: -6.225, lon: 106.8 };

const FAST: [number, number][] = [[106.8456, -6.2088], [106.82, -6.2088], [106.8, -6.225]];
const BALANCED: [number, number][] = [[106.8456, -6.2088], [106.83, -6.215], [106.8, -6.225]];
const CLEAN: [number, number][] = [[106.8456, -6.2088], [106.86, -6.22], [106.8, -6.225]];

function route(coordinates: [number, number][], over: Partial<RouteResult> = {}): RouteResult {
  return {
    role: "recommended",
    routeSource: "policy",
    preferenceApplied: true,
    travelTimeMin: 20,
    distanceM: 1500,
    exposure: 30,
    confidence: 0.7,
    coordinates,
    ...over,
  };
}

function response(recommended: RouteResult, comparison: RouteResult | null = route(FAST, { role: "comparison", routeSource: "baseline", preferenceApplied: false, travelTimeMin: 15, exposure: 40 })): RouteResponse {
  return {
    recommended,
    comparison,
    exposureUnit: "index_min",
    metadata: {
      requestId: null, timeWindowStart: null, dataStale: false, missingEdgeCount: 0, fallbackReason: null,
      downscalingVersion: null, estimationSource: null, downscalingFallback: [], pollutantSources: {},
      routePolicyVersion: null, graphVersion: null, deltaTravelTimeMin: null, deltaExposurePct: null, disclaimer: null,
    },
  };
}

describe("buildRouteRequest", () => {
  it("sends α = 0, 0.5 and 1 with β = 1 − α, in the RouteRequest schema of IRouteQuery", () => {
    expect(buildRouteRequest(a, b, "walk", "balanced")).toEqual({
      origin: { lat: -6.2088, lon: 106.8456 },
      destination: { lat: -6.225, lon: 106.8 },
      mode: "walk",
      pollutant: "pm25",
      preference: { alpha: 0.5, beta: 0.5 },
    });
    expect(buildRouteRequest(a, b, "bike", "cleanest").preference).toEqual({ alpha: 0, beta: 1 });
    expect(buildRouteRequest(a, b, "bike", "fastest").preference).toEqual({ alpha: 1, beta: 0 });
  });
});

describe("combineOptions", () => {
  it("orders the routes cleanest, balanced, fastest", () => {
    const r = combineOptions({ cleanest: response(route(CLEAN)), balanced: response(route(BALANCED)) });
    expect(r.options.map((o) => o.key)).toEqual(["cleanest", "balanced", "fastest"]);
    expect(r.options[2].route.coordinates).toBe(FAST);
    expect(r.fastest.coordinates).toBe(FAST);
    expect(r.unavailable).toEqual([]);
  });

  it("shows a route found for more than one α once, under every option it answers", () => {
    const r = combineOptions({ cleanest: response(route(CLEAN)), balanced: response(route([...CLEAN])) });
    expect(r.options.map((o) => o.keys)).toEqual([["cleanest", "balanced"], ["fastest"]]);

    const allFast = combineOptions({ cleanest: response(route(CLEAN)), balanced: response(route([...FAST])) });
    expect(allFast.options.map((o) => o.keys)).toEqual([["cleanest"], ["balanced", "fastest"]]);
  });

  it("navigates a merged row as the option it is named after, never as balanced (review PR #132)", () => {
    // Balanced = fastest: the row reads "Paling cepat", so a reroute must ask for α = 1, not α = 0.5.
    const r = combineOptions({ cleanest: response(route(CLEAN)), balanced: response(route([...FAST])) });
    expect(r.options.map((o) => o.key)).toEqual(["cleanest", "fastest"]);
    expect(optionTitle(r.options[1].keys)).toBe("Paling cepat");
    expect(buildRouteRequest(a, b, "walk", r.options[1].key).preference).toEqual({ alpha: 1, beta: 0 });

    // Cleanest = balanced: "Paling bersih", α = 0.
    const clean = combineOptions({ cleanest: response(route(CLEAN)), balanced: response(route([...CLEAN])) });
    expect(clean.options.map((o) => o.key)).toEqual(["cleanest", "fastest"]);
    // All three the same: named and navigated as the cleanest.
    const one = combineOptions({ cleanest: response(route([...FAST])), balanced: response(route([...FAST])) });
    expect(one.options.map((o) => o.key)).toEqual(["cleanest"]);
  });

  it("leaves out an option whose request failed or whose route is the fastest-route fallback", () => {
    const fallback = route(FAST, { routeSource: "baseline", preferenceApplied: false });
    const r = combineOptions({ cleanest: response(fallback), balanced: response(route(BALANCED)) });
    expect(r.options.map((o) => o.keys)).toEqual([["balanced"], ["fastest"]]);
    expect(r.unavailable).toEqual(["cleanest"]);

    const only = combineOptions({ balanced: response(route(BALANCED)) });
    expect(only.options.map((o) => o.key)).toEqual(["balanced", "fastest"]);
    expect(only.unavailable).toEqual(["cleanest"]);
  });

  it("names merged options together", () => {
    expect(optionTitle(["cleanest"])).toBe("Paling bersih");
    expect(optionTitle(["balanced"])).toBe("Seimbang");
    // A duplicated balanced route is not named.
    expect(optionTitle(["balanced", "fastest"])).toBe("Paling cepat");
    expect(optionTitle(["cleanest", "balanced"])).toBe("Paling bersih");
    expect(optionTitle(["cleanest", "balanced", "fastest"])).toBe("Paling bersih · Paling cepat");
  });
});

describe("routeFor", () => {
  it("takes the comparison route for the fastest option, the recommended one otherwise", () => {
    const resp = response(route(BALANCED));
    expect(routeFor(resp, "fastest").coordinates).toBe(FAST);
    expect(routeFor(resp, "balanced").coordinates).toBe(BALANCED);
  });
});

describe("fetchRouteOptions", () => {
  afterEach(() => vi.unstubAllGlobals());

  const geojson = (coords: [number, number][]) => ({
    type: "FeatureCollection",
    features: [
      { type: "Feature", geometry: { type: "LineString", coordinates: coords }, properties: { role: "recommended", route_source: "policy", preference_applied: true, travel_time_min: 20, distance_m: 1500, exposure_index_min: 30 } },
      { type: "Feature", geometry: { type: "LineString", coordinates: FAST }, properties: { role: "comparison", route_source: "baseline", preference_applied: false, travel_time_min: 15, distance_m: 1200, exposure_index_min: 40 } },
    ],
    metadata: {},
  });

  it("asks for α = 0 and α = 0.5 only, at the same time", async () => {
    const bodies: { alpha: number }[] = [];
    vi.stubGlobal("fetch", vi.fn(async (_url: string, init: RequestInit) => {
      const body = JSON.parse(init.body as string);
      bodies.push(body.preference);
      return new Response(JSON.stringify(geojson(body.preference.alpha === 0 ? CLEAN : BALANCED)), { status: 200 });
    }));
    const r = await fetchRouteOptions(a, b, "walk");
    expect(bodies.map((p) => p.alpha).sort()).toEqual([0, 0.5]);
    expect(r.options.map((o) => o.key)).toEqual(["cleanest", "balanced", "fastest"]);
  });

  it("keeps the routes that came when one request fails, and fails when both do", async () => {
    vi.stubGlobal("fetch", vi.fn(async (_url: string, init: RequestInit) => {
      const body = JSON.parse(init.body as string);
      return body.preference.alpha === 0
        ? new Response(JSON.stringify({ error: { code: "route_service_unavailable", message: "x" } }), { status: 503 })
        : new Response(JSON.stringify(geojson(BALANCED)), { status: 200 });
    }));
    const r = await fetchRouteOptions(a, b, "walk");
    expect(r.options.map((o) => o.key)).toEqual(["balanced", "fastest"]);
    expect(r.unavailable).toEqual(["cleanest"]);

    vi.stubGlobal("fetch", vi.fn(async () => new Response(JSON.stringify({ error: { code: "outside_study_area", message: "x" } }), { status: 422 })));
    await expect(fetchRouteOptions(a, b, "walk")).rejects.toMatchObject({ code: "outside_study_area" });
  });
});
