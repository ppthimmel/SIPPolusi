import { MIN_TRIP_DISTANCE_M } from "./config";
import { inStudyArea } from "./study-area";
import type { Point } from "./types";
import { tr } from "./i18n";

/** Parses "lat, lon", "lat lon" or "lat; lon" (the last allows decimal commas).
 *  Returns null when the text is not exactly two finite numbers. */
export function parseCoordinateText(text: string): Point | null {
  const trimmed = text.trim();
  if (!trimmed) return null;
  const parts = trimmed.includes(";")
    ? trimmed.split(";").map((s) => s.trim().replace(",", "."))
    : trimmed.split(/\s*,\s*|\s+/);
  if (parts.length !== 2) return null;
  const [lat, lon] = parts.map((s) => (s === "" ? NaN : Number(s)));
  if (!Number.isFinite(lat) || !Number.isFinite(lon)) return null;
  return { lat, lon };
}

/** Error text for a point the user entered, or null when it is usable. */
export function validatePoint(p: Point | null, label: "asal" | "tujuan"): string | null {
  const en = label === "asal" ? "starting point" : "destination";
  if (!p) return tr(`Cari nama tempat atau pilih titik ${label} di peta.`, `Search for a place or pick the ${en} on the map.`);
  if (Math.abs(p.lat) > 90 || Math.abs(p.lon) > 180) {
    return tr(`Koordinat titik ${label} di luar rentang yang valid.`, `The ${en} coordinates are out of the valid range.`);
  }
  if (!inStudyArea(p)) {
    return tr(`Titik ${label} berada di luar wilayah studi (Jakarta).`, `The ${en} is outside the study area (Jakarta).`);
  }
  return null;
}

export function distanceMeters(a: Point, b: Point): number {
  const R = 6_371_000;
  const toRad = (d: number) => (d * Math.PI) / 180;
  const dLat = toRad(b.lat - a.lat);
  const dLon = toRad(b.lon - a.lon);
  const h =
    Math.sin(dLat / 2) ** 2 + Math.cos(toRad(a.lat)) * Math.cos(toRad(b.lat)) * Math.sin(dLon / 2) ** 2;
  return 2 * R * Math.asin(Math.min(1, Math.sqrt(h)));
}

export interface TripErrors {
  origin: string | null;
  destination: string | null;
  mode: string | null;
}

export function validateTrip(origin: Point | null, destination: Point | null, mode: string): TripErrors {
  const errors: TripErrors = {
    origin: validatePoint(origin, "asal"),
    destination: validatePoint(destination, "tujuan"),
    mode: mode === "walk" || mode === "bike" ? null : tr("Pilih moda perjalanan.", "Choose a travel mode."),
  };
  if (!errors.origin && !errors.destination && origin && destination) {
    if (distanceMeters(origin, destination) < MIN_TRIP_DISTANCE_M) {
      errors.destination = tr("Titik tujuan terlalu dekat dengan titik asal.", "The destination is too close to the starting point.");
    }
  }
  return errors;
}

export function isTripValid(errors: TripErrors): boolean {
  return !errors.origin && !errors.destination && !errors.mode;
}
