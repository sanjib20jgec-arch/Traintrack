import { describe, expect, it } from "vitest";
import { decodeFrames, encodeFrame, MAX_TELEMETRY_MESSAGE_BYTES, reconnectDelay } from "../lib/telemetry";
import { mergeHeadings, mergePositions } from "../lib/positions";
import type { TrainListItem } from "../lib/types";

describe("binary telemetry frames", () => {
  it("round-trips a single frame", () => {
    const buf = encodeFrame(12951, 72.8282, 18.972, 123.45, 42);
    const frames = decodeFrames(buf);
    expect(frames).toHaveLength(1);
    expect(frames[0].train_number).toBe("12951");
    expect(frames[0].lng).toBeCloseTo(72.8282, 5);
    expect(frames[0].lat).toBeCloseTo(18.972, 5);
    expect(frames[0].heading).toBeCloseTo(123.45, 1);
    expect(frames[0].delay_minutes).toBe(42);
  });

  it("preserves negative delay values across the wire codec", () => {
    const frames = decodeFrames(encodeFrame(12951, 72.8282, 18.972, 123.45, -5));
    expect(frames).toHaveLength(1);
    expect(frames[0].delay_minutes).toBe(-5);
  });

  it("keeps missing authorized telemetry unknown instead of zero", () => {
    const frames = decodeFrames(encodeFrame(99999, 78, 25, null, null));
    expect(frames).toHaveLength(1);
    expect(frames[0].heading).toBeNull();
    expect(frames[0].delay_minutes).toBeNull();
  });

  it("decodes concatenated frames and ignores a partial tail", () => {
    const a = encodeFrame(12002, 77.2167, 28.6448, 90, 0);
    const b = encodeFrame(12621, 80.2707, 13.0826, 359.99, 7);
    const joined = new Uint8Array(32 + 5);
    joined.set(new Uint8Array(a), 0);
    joined.set(new Uint8Array(b), 16);
    const frames = decodeFrames(joined.buffer);
    expect(frames.map((f) => f.train_number)).toEqual(["12002", "12621"]);
    expect(decodeFrames(new ArrayBuffer(0))).toEqual([]);
  });

  it("skips invalid coordinates without losing the next valid frame", () => {
    const invalid = encodeFrame(1, 72, 100, 0, 0);
    const valid = encodeFrame(12951, 72.8282, 18.972, 123.45, 42);
    const joined = new Uint8Array(32);
    joined.set(new Uint8Array(invalid), 0);
    joined.set(new Uint8Array(valid), 16);
    expect(decodeFrames(joined.buffer).map((frame) => frame.train_number)).toEqual(["12951"]);
  });

  it("bounds telemetry message work", () => {
    expect(decodeFrames(new ArrayBuffer(MAX_TELEMETRY_MESSAGE_BYTES + 1))).toEqual([]);
    expect(decodeFrames(encodeFrame(12951, 72.8282, 18.972, 123.45, 42))).toHaveLength(1);
  });
});

describe("websocket reconnect backoff", () => {
  it("uses bounded exponential delays with deterministic jitter", () => {
    expect(reconnectDelay(1, () => 0.5)).toBe(1000);
    expect(reconnectDelay(2, () => 0)).toBe(1700);
    expect(reconnectDelay(6, () => 1)).toBe(34500);
    expect(reconnectDelay(20, () => 1)).toBe(34500);
  });
});

describe("position merging (WS preferred over REST)", () => {
  const trains = [{
    train_number: "12951", current_location: { lat: 20, lng: 73 }, heading: 10,
  }] as unknown as TrainListItem[];

  it("mergePositions prefers live frames", () => {
    const live = new Map([["12951", { train_number: "12951", lat: 21, lng: 74, heading: 33, delay_minutes: 5 }]]);
    expect(mergePositions(trains, live).get("12951")).toEqual({ lat: 21, lng: 74 });
    expect(mergePositions(trains, new Map()).get("12951")).toEqual({ lat: 20, lng: 73 });
  });

  it("mergeHeadings prefers live frames", () => {
    const live = new Map([["12951", { train_number: "12951", lat: 21, lng: 74, heading: 33, delay_minutes: 5 }]]);
    expect(mergeHeadings(trains, live).get("12951")).toBe(33);
  });

  it("does not leave an older heading looking current after an unknown live value", () => {
    const live = new Map([["12951", { train_number: "12951", lat: 21, lng: 74, heading: null, delay_minutes: null }]]);
    expect(mergeHeadings(trains, live).get("12951")).toBeNull();
  });

  it("does not recreate a removed train from a retained WebSocket frame", () => {
    const live = new Map([
      ["12951", { train_number: "12951", lat: 21, lng: 74, heading: 33, delay_minutes: 5 }],
      ["99999", { train_number: "99999", lat: 25, lng: 78, heading: 90, delay_minutes: 10 }],
    ]);
    expect(mergePositions(trains, live).has("99999")).toBe(false);
    expect(mergeHeadings(trains, live).has("99999")).toBe(false);
  });
});
