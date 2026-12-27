/** @vitest-environment jsdom */
import "@testing-library/jest-dom/vitest";
import { cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import Dashboard from "../components/Dashboard";
import { I18nProvider } from "../components/I18nProvider";
import { useDataContract } from "../hooks/useDataContract";
import { useRailData } from "../hooks/useRailData";
import { useTelemetry } from "../hooks/useTelemetry";
import { api } from "../lib/api";
import type { TrainDetail, TrainListItem } from "../lib/types";

vi.mock("next/dynamic", () => ({ default: () => () => <div data-testid="map" /> }));
vi.mock("../hooks/useRailData", () => ({ useRailData: vi.fn() }));
vi.mock("../hooks/useDataContract", () => ({ useDataContract: vi.fn() }));
vi.mock("../hooks/useTelemetry", () => ({ useTelemetry: vi.fn() }));

const baseDetail: TrainDetail = {
  train_number: "T001", train_name: "Detail name", category: "Express", origin: "A", destination: "B",
  zone: "Z", avg_speed_kmh: 60, status: "running", current_location: { lat: 20, lng: 78 },
  speed_kmh: 60, heading: 90, delay_minutes: 0, route_progress: 0.5, progress_km: 500, total_km: 1000,
  data_freshness: "fresh", last_updated: null, stops: [], route: [], trajectory: [], telemetry: {},
  route_source: "schematic",
};
const rosterTrain: TrainListItem = {
  ...baseDetail, train_name: "Fresh roster name", speed_kmh: 75,
};

function mockTrainRequests(detail: TrainDetail) {
  vi.spyOn(api, "train").mockResolvedValue(detail);
  vi.spyOn(api, "historical").mockResolvedValue({
    train_number: detail.train_number, basis: "unavailable", points: [],
  });
}

const railData = {
  overview: {
    mode: "DEMO", total_trains: 0, running_trains: 0, delayed_trains: 0,
    total_stations: 0, total_zones: 0, data_freshness: { fresh: 0 }, zone_breakdown: [],
    average_delay_minutes: null, on_time_pct: null,
  },
  trains: [], stations: [], alerts: [], routes: [], zones: [], analytics: null, feedStats: null,
  loading: false, error: false, failed: [], connected: true, lastUpdated: null,
  refresh: vi.fn(), refreshAll: vi.fn(),
} as unknown as ReturnType<typeof useRailData>;

beforeEach(() => {
  vi.mocked(useRailData).mockReturnValue(railData);
  vi.mocked(useDataContract).mockReturnValue({ meta: null, error: false, refresh: vi.fn() });
  vi.mocked(useTelemetry).mockReturnValue({ live: new Map(), connected: true, lastFrameAt: null, stale: false });
  window.history.replaceState({}, "", "/?q=delhi&status=running&zone=Z&foo=keep");
});

afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
  vi.restoreAllMocks();
  vi.clearAllMocks();
  window.history.replaceState({}, "", "/");
});

describe("dashboard interaction integration", () => {
  it("hydrates filters from the URL and keeps them in the shared link", async () => {
    const writeText = vi.fn().mockResolvedValue(undefined);
    vi.stubGlobal("navigator", { clipboard: { writeText } });
    render(<I18nProvider><Dashboard /></I18nProvider>);

    const search = document.getElementById("train-search") as HTMLInputElement;
    await waitFor(() => expect(search).toHaveValue("delhi"));
    expect(new URLSearchParams(window.location.search).get("foo")).toBe("keep");
    fireEvent.change(search, { target: { value: "mumbai" } });
    await waitFor(() => expect(new URLSearchParams(window.location.search).get("q")).toBe("mumbai"));

    fireEvent.click(screen.getByRole("button", { name: "Share view" }));
    await waitFor(() => expect(writeText).toHaveBeenCalled());
    const shared = writeText.mock.calls[0][0] as string;
    expect(shared).toContain("q=mumbai");
    expect(shared).toContain("status=running");
    expect(shared).toContain("foo=keep");
  });

  it("focuses search with the dashboard slash shortcut", async () => {
    render(<I18nProvider><Dashboard /></I18nProvider>);
    const search = document.getElementById("train-search") as HTMLInputElement;
    expect(search).toBeInTheDocument();
    fireEvent.keyDown(document.body, { key: "/" });
    expect(search).toHaveFocus();
  });

  it("opens a direct-link detail when the train is absent from the roster", async () => {
    window.history.replaceState({}, "", "/train/T999");
    mockTrainRequests({ ...baseDetail, train_number: "T999", train_name: "Detail Only" });
    render(<I18nProvider><Dashboard initialTrain="T999" /></I18nProvider>);

    expect(await screen.findByRole("heading", { name: "T999 Detail Only" })).toBeInTheDocument();
  });

  it("keeps fresh roster telemetry when an older detail response arrives", async () => {
    window.history.replaceState({}, "", "/");
    vi.mocked(useRailData).mockReturnValue({ ...railData, trains: [rosterTrain] });
    mockTrainRequests({
      ...baseDetail, train_name: "Stale detail name", speed_kmh: 10, route_source: "stale-route",
    });
    render(<I18nProvider><Dashboard initialTrain="T001" /></I18nProvider>);

    expect(await screen.findByText(/route: stale-route/)).toBeInTheDocument();
    expect(screen.getByRole("heading", { name: "T001 Fresh roster name" })).toBeInTheDocument();
    expect(screen.queryByRole("heading", { name: "T001 Stale detail name" })).not.toBeInTheDocument();
  });

  it("prefers an explicit URL train over the direct station route fallback", async () => {
    window.history.replaceState({}, "", "/station/NDLS?train=T999");
    mockTrainRequests({ ...baseDetail, train_number: "T999", train_name: "URL Train" });
    vi.spyOn(api, "station").mockRejectedValue(new Error("unexpected station request"));
    render(<I18nProvider><Dashboard initialStation="NDLS" /></I18nProvider>);

    expect(await screen.findByRole("heading", { name: "T999 URL Train" })).toBeInTheDocument();
  });

  it("shares the dashboard rather than a closed direct-route selection", async () => {
    window.history.replaceState({}, "", "/train/T999");
    mockTrainRequests({ ...baseDetail, train_number: "T999", train_name: "Direct Train" });
    const writeText = vi.fn().mockResolvedValue(undefined);
    vi.stubGlobal("navigator", { clipboard: { writeText } });
    vi.stubGlobal("requestAnimationFrame", (callback: FrameRequestCallback) => { callback(0); return 0; });
    render(<I18nProvider><Dashboard initialTrain="T999" /></I18nProvider>);

    fireEvent.click(await screen.findByRole("button", { name: "Close" }));
    await waitFor(() => expect(window.location.pathname).toBe("/"));
    fireEvent.click(screen.getByRole("button", { name: "Share view" }));
    await waitFor(() => expect(writeText).toHaveBeenCalled());
    const shared = new URL(writeText.mock.calls[0][0] as string);
    expect(shared.pathname).toBe("/");
    expect(shared.searchParams.get("train")).toBeNull();
  });
});
