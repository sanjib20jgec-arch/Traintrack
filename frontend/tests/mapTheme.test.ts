/** @vitest-environment jsdom */
import { afterEach, describe, expect, it, vi } from "vitest";
import { DEFAULT_MAP_PALETTE, readMapPalette, routeStrokeColor } from "../lib/mapTheme";

afterEach(() => vi.restoreAllMocks());

describe("canvas theme tokens", () => {
  it("reads the active CSS palette instead of using dark-only constants", () => {
    const values: Record<string, string> = {
      "--map-bg": "#101010", "--map-bg-center": "#202020", "--map-grid": "#303030",
      "--map-text": "#f0f0f0", "--muted": "#aaaaaa", "--accent": "#0369a1",
      "--orange": "#c2410c", "--green": "#047857", "--red": "#b91c1c", "--amber": "#a16207",
      "--map-outline": "#ffffff", "--map-label-bg": "#ffffff", "--map-station": "#0369a1",
      "--map-route-osm": "#4d7c0f", "--map-route-mixed": "#a16207", "--map-route-schematic": "#0369a1",
      "--zone-1": "#111111",
    };
    vi.spyOn(window, "getComputedStyle").mockReturnValue({
      getPropertyValue: (name: string) => values[name] ?? "",
    } as CSSStyleDeclaration);
    const palette = readMapPalette(document.documentElement);
    expect(palette.background).toBe("#101010");
    expect(palette.zoneColors[0]).toBe("#111111");
    expect(palette.zoneColors[1]).toBe(DEFAULT_MAP_PALETTE.zoneColors[1]);
    expect(routeStrokeColor("osm", palette)).toBe("#4d7c0f");
    expect(routeStrokeColor("schematic", palette)).toBe("#0369a1");
  });

  it("has a safe fallback outside the browser", () => {
    expect(readMapPalette()).toEqual(DEFAULT_MAP_PALETTE);
  });
});
