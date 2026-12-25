import type { LatLng, LiveFrame, TrainListItem } from "./types";

/** Merge REST locations with binary-WS live frames (WS preferred). */
export function mergePositions(
  trains: TrainListItem[],
  live: Map<string, LiveFrame>,
): Map<string, LatLng> {
  const map = new Map<string, LatLng>();
  for (const t of trains) {
    if (t.current_location) map.set(t.train_number, t.current_location);
  }
  live.forEach((f, n) => map.set(n, { lat: f.lat, lng: f.lng }));
  return map;
}

export function mergeHeadings(
  trains: TrainListItem[],
  live: Map<string, LiveFrame>,
): Map<string, number> {
  const map = new Map<string, number>();
  for (const t of trains) map.set(t.train_number, t.heading);
  live.forEach((f, n) => map.set(n, f.heading));
  return map;
}
