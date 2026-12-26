import { describe, expect, it } from "vitest";
import {
  INDIA_BOUNDS,
  clampViewport,
  latLngToScreen,
  pickNearest,
  screenToLatLng,
  type ViewportState,
} from "../lib/indiaProjection";

describe("INDIA_BOUNDS", () => {
  it("matches India geographic bounds", () => {
    expect(INDIA_BOUNDS.minLat).toBe(6.0);
    expect(INDIA_BOUNDS.maxLat).toBe(37.5);
    expect(INDIA_BOUNDS.minLng).toBe(68.0);
    expect(INDIA_BOUNDS.maxLng).toBe(97.5);
  });
});

describe("latLngToScreen and screenToLatLng", () => {
  const defaultVp: ViewportState = { centerLat: 22.2, centerLng: 82.8, zoom: 1 };

  it("maps the viewport center to the screen center", () => {
    const pt = latLngToScreen(22.2, 82.8, defaultVp, 1200, 800);
    expect(pt.x).toBeCloseTo(600, 6);
    expect(pt.y).toBeCloseTo(400, 6);
  });

  it("round-trips major Indian locations across zoom levels and aspect ratios", () => {
    const cities = [
      { name: "New Delhi", lat: 28.6139, lng: 77.209 },
      { name: "Mumbai", lat: 19.076, lng: 72.8777 },
      { name: "Chennai", lat: 13.0827, lng: 80.2707 },
      { name: "Guwahati", lat: 26.1445, lng: 91.7362 },
      { name: "Kanyakumari", lat: 8.0883, lng: 77.5385 },
    ];
    const viewports: Array<{ vp: ViewportState; w: number; h: number }> = [
      { vp: defaultVp, w: 1280, h: 720 },
      { vp: { centerLat: 28.6, centerLng: 77.2, zoom: 4.5 }, w: 1440, h: 900 },
      { vp: { centerLat: 19.07, centerLng: 72.87, zoom: 12 }, w: 390, h: 844 },
    ];

    for (const { vp, w, h } of viewports) {
      for (const city of cities) {
        const screen = latLngToScreen(city.lat, city.lng, vp, w, h);
        const geo = screenToLatLng(screen.x, screen.y, vp, w, h);
        expect(geo.lat).toBeCloseTo(city.lat, 6);
        expect(geo.lng).toBeCloseTo(city.lng, 6);
      }
    }
  });

  it("uses equirectangular projection scaled by cos(22 deg) with north up and east right", () => {
    const center = latLngToScreen(22.2, 82.8, defaultVp, 1000, 1000);
    const north = latLngToScreen(23.2, 82.8, defaultVp, 1000, 1000);
    const east = latLngToScreen(22.2, 83.8, defaultVp, 1000, 1000);

    expect(north.y).toBeLessThan(center.y);
    expect(east.x).toBeGreaterThan(center.x);

    const dLatPx = center.y - north.y;
    const dLngPx = east.x - center.x;
    expect(dLngPx / dLatPx).toBeCloseTo(Math.cos((22 * Math.PI) / 180), 6);
  });

  it("fits all of INDIA_BOUNDS inside the canvas at zoom 1", () => {
    const w = 1000;
    const h = 800;
    const sw = latLngToScreen(INDIA_BOUNDS.minLat, INDIA_BOUNDS.minLng, defaultVp, w, h);
    const ne = latLngToScreen(INDIA_BOUNDS.maxLat, INDIA_BOUNDS.maxLng, defaultVp, w, h);
    expect(sw.x).toBeGreaterThanOrEqual(0);
    expect(ne.x).toBeLessThanOrEqual(w);
    expect(ne.y).toBeGreaterThanOrEqual(0);
    expect(sw.y).toBeLessThanOrEqual(h);
  });
});

describe("clampViewport", () => {
  it("clamps lat to [6.0, 37.5], lng to [68.0, 97.5], and zoom to [0.8, 18]", () => {
    expect(clampViewport({ centerLat: 2.5, centerLng: 60.0, zoom: 0.2 })).toEqual({
      centerLat: 6.0,
      centerLng: 68.0,
      zoom: 0.8,
    });
    expect(clampViewport({ centerLat: 45.0, centerLng: 105.0, zoom: 25 })).toEqual({
      centerLat: 37.5,
      centerLng: 97.5,
      zoom: 18,
    });
  });

  it("preserves an in-bounds viewport unchanged", () => {
    const vp: ViewportState = { centerLat: 22.2, centerLng: 82.8, zoom: 2.5 };
    expect(clampViewport(vp)).toEqual(vp);
  });
});

describe("pickNearest", () => {
  it("returns null when there are no candidates or none within radiusPx", () => {
    expect(pickNearest(100, 100, [], 12)).toBeNull();
    expect(
      pickNearest(100, 100, [{ id: "a", x: 120, y: 100, priority: 1 }], 12),
    ).toBeNull();
  });

  it("picks the closest candidate among equal-priority candidates within radiusPx", () => {
    const candidates = [
      { id: "far", x: 108, y: 100, priority: 1 },
      { id: "near", x: 103, y: 100, priority: 1 },
    ];
    expect(pickNearest(100, 100, candidates, 12)?.id).toBe("near");
  });

  it("includes candidates on the exact radiusPx boundary", () => {
    const candidates = [{ id: "edge", x: 112, y: 100 }];
    expect(pickNearest(100, 100, candidates, 12)?.id).toBe("edge");
  });

  it("prefers higher-priority candidates within radius even when lower-priority is closer", () => {
    const candidates = [
      { id: "station", kind: "station", x: 101, y: 100, priority: 1 },
      { id: "train", kind: "train", x: 107, y: 100, priority: 2 },
    ];
    expect(pickNearest(100, 100, candidates, 12)?.id).toBe("train");
  });

  it("falls back to in-radius lower-priority candidate if higher-priority is outside radius", () => {
    const candidates = [
      { id: "station", kind: "station", x: 102, y: 100, priority: 1 },
      { id: "train-far", kind: "train", x: 120, y: 100, priority: 2 },
    ];
    expect(pickNearest(100, 100, candidates, 12)?.id).toBe("station");
  });
});
