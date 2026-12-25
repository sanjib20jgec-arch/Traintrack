import { describe, expect, it } from "vitest";
import { decodeFrames, encodeFrame } from "../lib/telemetry";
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
});
