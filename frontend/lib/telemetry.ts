import type { LiveFrame } from "./types";

/** Decodes the 16-byte big-endian binary frames:
 * [train:int32][lng*1e5:int32][lat*1e5:int32][heading*100:uint16][delay:uint16] */
export function decodeFrames(buf: ArrayBuffer): LiveFrame[] {
  const view = new DataView(buf);
  const frames: LiveFrame[] = [];
  for (let off = 0; off + 16 <= buf.byteLength; off += 16) {
    const train = view.getInt32(off, false);
    const lng = view.getInt32(off + 4, false) / 100000;
    const lat = view.getInt32(off + 8, false) / 100000;
    const heading = view.getUint16(off + 12, false) / 100;
    const delay = view.getUint16(off + 14, false);
    frames.push({ train_number: String(train), lat, lng, heading, delay_minutes: delay });
  }
  return frames;
}

/** Encode one frame (used by tests / tooling; mirrors the backend struct). */
export function encodeFrame(
  trainNumber: number, lng: number, lat: number, headingDeg: number, delayMin: number,
): ArrayBuffer {
  const buf = new ArrayBuffer(16);
  const view = new DataView(buf);
  view.setInt32(0, trainNumber, false);
  view.setInt32(4, Math.round(lng * 100000), false);
  view.setInt32(8, Math.round(lat * 100000), false);
  view.setUint16(12, Math.round((headingDeg % 360) * 100) % 36000, false);
  view.setUint16(14, Math.max(0, Math.min(65535, delayMin)), false);
  return buf;
}
