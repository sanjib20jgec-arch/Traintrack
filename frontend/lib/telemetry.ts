import type { LiveFrame } from "./types";

/** Reserved binary values for authorized observations with missing fields. */
export const UNKNOWN_HEADING = 0xffff;
export const UNKNOWN_DELAY = -32768;

/** Bound work per socket message; normal fleet snapshots are far below this. */
export const MAX_TELEMETRY_MESSAGE_BYTES = 1024 * 1024;

/** Decodes the 16-byte big-endian binary frames:
 * [train:int32][lng*1e5:int32][lat*1e5:int32][heading*100:uint16][delay:int16] */
export function decodeFrames(buf: ArrayBuffer): LiveFrame[] {
  if (buf.byteLength > MAX_TELEMETRY_MESSAGE_BYTES) return [];
  const view = new DataView(buf);
  const frames: LiveFrame[] = [];
  for (let off = 0; off + 16 <= buf.byteLength; off += 16) {
    const train = view.getInt32(off, false);
    const lng = view.getInt32(off + 4, false) / 100000;
    const lat = view.getInt32(off + 8, false) / 100000;
    const rawHeading = view.getUint16(off + 12, false);
    const rawDelay = view.getInt16(off + 14, false);
    const heading = rawHeading === UNKNOWN_HEADING ? null : rawHeading / 100;
    const delay = rawDelay === UNKNOWN_DELAY ? null : rawDelay;
    if (!Number.isFinite(lat) || !Number.isFinite(lng) || Math.abs(lat) > 90 || Math.abs(lng) > 180) {
      continue; // ignore malformed coordinates without shifting later frame offsets
    }
    frames.push({ train_number: String(train), lat, lng, heading, delay_minutes: delay });
  }
  return frames;
}

/** Exponential reconnect backoff with bounded jitter, shared by the WS hook. */
export function reconnectDelay(retry: number, random: () => number = Math.random): number {
  const attempt = Math.max(1, Math.floor(retry));
  const base = Math.min(30_000, 1000 * 2 ** Math.min(attempt - 1, 5));
  return Math.round(base * (0.85 + random() * 0.3));
}

/** Encode one frame (used by tests / tooling; mirrors the backend struct). */
export function encodeFrame(
  trainNumber: number, lng: number, lat: number, headingDeg: number | null, delayMin: number | null,
): ArrayBuffer {
  const buf = new ArrayBuffer(16);
  const view = new DataView(buf);
  view.setInt32(0, trainNumber, false);
  view.setInt32(4, Math.round(lng * 100000), false);
  view.setInt32(8, Math.round(lat * 100000), false);
  view.setUint16(
    12,
    headingDeg === null ? UNKNOWN_HEADING : Math.round((headingDeg % 360) * 100) % 36000,
    false,
  );
  view.setInt16(
    14,
    delayMin === null ? UNKNOWN_DELAY : Math.max(UNKNOWN_DELAY + 1, Math.min(32767, Math.round(delayMin))),
    false,
  );
  return buf;
}
