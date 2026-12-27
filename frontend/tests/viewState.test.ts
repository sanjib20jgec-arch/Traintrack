import { describe, expect, it } from "vitest";
import { applyViewState, normalizeDashboardPath, readViewState } from "../lib/viewState";
import { filterStations, filterTrains } from "../lib/filters";
import type { StationListItem, TrainListItem } from "../lib/types";

const train = (number: string, name: string, zone = "Z"): TrainListItem => ({
  train_number: number, train_name: name, category: "Express", origin: "A", destination: "B",
  zone, avg_speed_kmh: 60, status: "running", current_location: null,
  speed_kmh: null, heading: null, delay_minutes: null, route_progress: 0,
  progress_km: 0, total_km: 100, data_freshness: "unknown", last_updated: null,
});

const station = (code: string, zone: string, division: string): StationListItem => ({
  code, name: `Station ${code}`, latitude: 20, longitude: 78, zone, zone_name: zone,
  division, platform_count: 2, type: "station", trains_served: 1,
});

describe("shareable view state", () => {
  it("reads filters and selection, including the legacy search parameter", () => {
    expect(readViewState("?train=123&station=NDLS&tab=stations&search=delhi&status=running&zone=Z&division=D")).toEqual({
      train: "123", station: "NDLS", tab: "stations", search: "delhi",
      status: "running", zone: "Z", division: "D",
    });
  });

  it("writes filters without dropping unrelated URL state", () => {
    const url = new URL("https://example.test/rail?foo=bar&search=old&tab=trains");
    applyViewState(url, {
      train: null, station: "NDLS", tab: "stations", search: "delhi",
      status: "running", zone: "", division: "D",
    });
    expect(url.searchParams.get("foo")).toBe("bar");
    expect(url.searchParams.get("q")).toBe("delhi");
    expect(url.searchParams.get("search")).toBeNull();
    expect(url.searchParams.get("train")).toBeNull();
    expect(url.searchParams.get("station")).toBe("NDLS");
    expect(url.searchParams.get("tab")).toBe("stations");
    expect(url.searchParams.get("status")).toBe("running");
    expect(url.searchParams.get("zone")).toBeNull();
    expect(url.searchParams.get("division")).toBe("D");
  });

  it("normalizes direct routes without losing unrelated parameters", () => {
    const url = new URL("https://example.test/train/old?foo=bar");
    normalizeDashboardPath(url, { train: "new train", station: null });
    expect(url.pathname).toBe("/train/new%20train");
    expect(url.searchParams.get("foo")).toBe("bar");
    normalizeDashboardPath(url, { train: null, station: null });
    expect(url.pathname).toBe("/");
  });
});

describe("shared rail filters", () => {
  it("uses the same fuzzy search and exact filter semantics for both lists", () => {
    const trains = [train("123", "Delhi Express", "Z1"), train("456", "Mumbai Express", "Z2")];
    expect(filterTrains(trains, { query: "delhi", status: "running", zone: "Z1" })).toHaveLength(1);
    expect(filterTrains(trains, { query: "", status: "delayed" })).toHaveLength(0);
    const stations = [station("NDLS", "Z1", "D1"), station("MMCT", "Z2", "D2")];
    expect(filterStations(stations, { query: "mmct", zone: "Z2", division: "D2" })).toHaveLength(1);
    expect(filterStations(stations, { query: "", division: "D1" })[0]?.code).toBe("NDLS");
  });
});
