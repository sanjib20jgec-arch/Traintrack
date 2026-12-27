import type { LatLng, LiveFrame, TrainListItem } from "./types";

/** Merge REST locations with binary-WS live frames (WS preferred). */
export function mergePositions(
  trains: TrainListItem[],
  live: Map<string, LiveFrame>,
): Map<string, LatLng> {
  const map = new Map<string, LatLng>();
  const known = new Set(trains.map((t) => t.train_number));
  for (const t of trains) {
    if (t.current_location) map.set(t.train_number, t.current_location);
  }
  // A frame can arrive just before the REST roster removes its train. Do not
  // let that stale frame recreate a marker for an unknown train.
  live.forEach((f, n) => {
    if (known.has(n)) map.set(n, { lat: f.lat, lng: f.lng });
  });
  return map;
}

export function mergeHeadings(
  trains: TrainListItem[],
  live: Map<string, LiveFrame>,
): Map<string, number | null> {
  const map = new Map<string, number | null>();
  for (const t of trains) map.set(t.train_number, t.heading);
  // An explicit unknown live value must override an older REST value; keeping
  // the old heading would make stale telemetry look current.
  live.forEach((f, n) => {
    if (map.has(n)) map.set(n, f.heading);
  });
  return map;
}
