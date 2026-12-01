// The study area as the user sees it: DKI Jakarta's administrative boundary (jakarta-boundary.json,
// from geoBoundaries / OpenStreetMap), not the rectangle around it. The map greys out everything
// outside it, so a point is only accepted inside it too. The Backend's own limit is the STUDY_AREA
// rectangle, which contains the boundary, so every point accepted here is one the Backend accepts.

import { STUDY_AREA } from "./config";
import boundary from "./jakarta-boundary.json";
import type { Point } from "./types";

export const JAKARTA_BOUNDARY = boundary as GeoJSON.MultiPolygon;

/** Ray casting: whether [lon, lat] lies inside the ring. */
function inRing(lon: number, lat: number, ring: GeoJSON.Position[]): boolean {
  let inside = false;
  for (let i = 0, j = ring.length - 1; i < ring.length; j = i++) {
    const [xi, yi] = ring[i];
    const [xj, yj] = ring[j];
    if (yi > lat !== yj > lat && lon < ((xj - xi) * (lat - yi)) / (yj - yi) + xi) inside = !inside;
  }
  return inside;
}

/** True when the point lies inside Jakarta's boundary (and so inside the Backend's study area). */
export function inStudyArea(p: Pick<Point, "lat" | "lon">): boolean {
  const a = STUDY_AREA;
  if (!(p.lat >= a.minLat && p.lat <= a.maxLat && p.lon >= a.minLon && p.lon <= a.maxLon)) return false;
  return JAKARTA_BOUNDARY.coordinates.some(
    ([outer, ...holes]) => inRing(p.lon, p.lat, outer) && !holes.some((h) => inRing(p.lon, p.lat, h)),
  );
}
