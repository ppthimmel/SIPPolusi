// Every search gives up to three routes for the user to choose from, one per travel-time weight α
// (design: α·T/T_ref + β·E/E_ref, β = 1 − α): α = 0 (cleanest), α = 0.5 (balanced) and α = 1 (fastest).
//
// Two requests go to POST /v1/routes, for α = 0 and α = 0.5. The fastest route needs none of its own:
// every response already carries it as the comparison route (the fastest route of the graph, PF-09),
// which is exactly what the weighted search finds at α = 1, where only travel time counts. That
// keeps a search to two requests, within the gateway's burst of five per address (Tabel 3.15).

import { submitRouteRequest } from "./api";
import { tr } from "./i18n";
import type { Mode, Point, RouteOption, RouteOptionKey, RouteOptions, RouteRequest, RouteResponse, RouteResult } from "./types";

export const OPTION_ORDER: readonly RouteOptionKey[] = ["cleanest", "balanced", "fastest"];

export const OPTION_ALPHA: Readonly<Record<RouteOptionKey, number>> = { cleanest: 0, balanced: 0.5, fastest: 1 };

/** The request for one option: α from the option, β = 1 − α. */
export function buildRouteRequest(origin: Point, destination: Point, mode: Mode, key: RouteOptionKey): RouteRequest {
  const alpha = OPTION_ALPHA[key];
  return {
    origin: { lat: origin.lat, lon: origin.lon },
    destination: { lat: destination.lat, lon: destination.lon },
    mode,
    pollutant: "pm25",
    preference: { alpha, beta: Math.round((1 - alpha) * 100) / 100 },
  };
}

/** The route a response gives for an option: the comparison (fastest) route for "fastest", the
 *  recommended one otherwise. */
export function routeFor(response: RouteResponse, key: RouteOptionKey): RouteResult {
  return key === "fastest" && response.comparison ? response.comparison : response.recommended;
}

/** Same line on the map: the same points in the same order. */
export function sameGeometry(a: RouteResult, b: RouteResult): boolean {
  return (
    a.coordinates.length === b.coordinates.length &&
    a.coordinates.every((c, i) => c[0] === b.coordinates[i][0] && c[1] === b.coordinates[i][1])
  );
}

/** Whether the route answers its α: the Backend applied the preference, not its fastest-route
 *  fallback (route_source baseline, or preference_applied false). */
function appliesPreference(route: RouteResult): boolean {
  return route.routeSource === "policy" && route.preferenceApplied !== false;
}

/** Puts the answers to the option requests together. `responses` holds what came back, keyed by
 *  option ("cleanest", "balanced"); at least one is required. The fastest route is the first
 *  response's comparison route. A route equal to an earlier one is not repeated; the earlier one
 *  takes its option along (keys). An option whose request failed, or whose route is the Backend's
 *  fallback rather than a route for its α, is left out and listed in `unavailable`. */
export function combineOptions(responses: Partial<Record<RouteOptionKey, RouteResponse>>): RouteOptions {
  const answered = OPTION_ORDER.flatMap((k) => (responses[k] ? [{ key: k, response: responses[k]! }] : []));
  if (answered.length === 0) throw new Error("combineOptions: no response");
  const first = answered[0].response;
  const fastest = first.comparison ?? first.recommended;

  const candidates: { key: RouteOptionKey; route: RouteResult }[] = [];
  const unavailable: RouteOptionKey[] = [];
  for (const key of OPTION_ORDER) {
    if (key === "fastest") continue;
    const r = responses[key];
    // The exposure figures of the routes are compared with each other, so they must share a unit.
    if (r && r.exposureUnit === first.exposureUnit && appliesPreference(r.recommended)) {
      candidates.push({ key, route: r.recommended });
    } else unavailable.push(key);
  }
  candidates.push({ key: "fastest", route: fastest });

  const options: RouteOption[] = [];
  for (const c of candidates) {
    const twin = options.find((o) => sameGeometry(o.route, c.route));
    if (twin) twin.keys.push(c.key);
    else options.push({ key: c.key, keys: [c.key], route: c.route });
  }
  // A merged row is named without "Seimbang" (optionTitle), so it also stands for the option it is
  // named after: "Paling cepat" navigates and reroutes as the fastest route, not at α = 0.5.
  for (const o of options) {
    if (o.keys.length > 1) o.key = o.keys.find((k) => k !== "balanced")!;
  }
  return { options, fastest, unavailable, exposureUnit: first.exposureUnit, metadata: first.metadata };
}

/** Requests the cleanest and balanced routes at once and combines them. One failed request is
 *  left out (its option falls back to the others); when both fail, the first error is thrown,
 *  and a cancelled search always throws. */
export async function fetchRouteOptions(
  origin: Point,
  destination: Point,
  mode: Mode,
  signal?: AbortSignal,
): Promise<RouteOptions> {
  const keys = ["cleanest", "balanced"] as const;
  const settled = await Promise.allSettled(
    keys.map((k) => submitRouteRequest(buildRouteRequest(origin, destination, mode, k), signal)),
  );
  if (signal?.aborted) {
    const aborted = settled.find((s) => s.status === "rejected");
    if (aborted) throw (aborted as PromiseRejectedResult).reason;
  }
  const responses: Partial<Record<RouteOptionKey, RouteResponse>> = {};
  settled.forEach((s, i) => {
    if (s.status === "fulfilled") responses[keys[i]] = s.value;
  });
  if (!responses.cleanest && !responses.balanced) throw (settled[0] as PromiseRejectedResult).reason;
  return combineOptions(responses);
}

/** The option's name: "Paling bersih", "Seimbang", "Paling cepat". A route standing for more than
 *  one option names the ends it reaches ("Paling bersih · Paling cepat"); "Seimbang" is named only
 *  when the balanced route is a route of its own. */
export function optionTitle(keys: readonly RouteOptionKey[]): string {
  const name: Record<RouteOptionKey, () => string> = {
    cleanest: () => tr("Paling bersih", "Cleanest"),
    balanced: () => tr("Seimbang", "Balanced"),
    fastest: () => tr("Paling cepat", "Fastest"),
  };
  const shown = keys.length > 1 ? keys.filter((k) => k !== "balanced") : keys;
  return shown.map((k) => name[k]()).join(" · ");
}
