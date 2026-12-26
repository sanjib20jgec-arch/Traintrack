/** @vitest-environment jsdom */
import "@testing-library/jest-dom/vitest";
import { cleanup, render, screen } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";
import { I18nProvider } from "../components/I18nProvider";
import DetailPanel from "../components/DetailPanel";
import { api } from "../lib/api";
import type { HistoricalSession, TrainDetail } from "../lib/types";

vi.mock("../lib/api", () => ({
  api: { historical: vi.fn(), weather: vi.fn(), createAlert: vi.fn() },
}));

const train: TrainDetail = {
  train_number: "T001", train_name: "Motion Test", category: "Express", origin: "A", destination: "B",
  zone: "Z", avg_speed_kmh: 60, status: "running", current_location: { lat: 20, lng: 78 },
  speed_kmh: 60, heading: 90, delay_minutes: 0, route_progress: 0.5, progress_km: 500, total_km: 1000,
  data_freshness: "fresh", last_updated: null, stops: [], route: [], trajectory: [], telemetry: {}, route_source: "schematic",
};
const history: HistoricalSession = {
  train_number: "T001", basis: "recorded", complete: true, points: [
    { lat: 20, lng: 78, speed_kmh: 60, heading: 90, delay_minutes: 0, timestamp: "2026-12-26T00:00:00Z" },
    { lat: 21, lng: 79, speed_kmh: 60, heading: 90, delay_minutes: 0, timestamp: "2026-12-26T00:01:00Z" },
  ],
};

function motionPreference(matches: boolean) {
  const listeners = new Set<() => void>();
  vi.stubGlobal("matchMedia", vi.fn().mockImplementation(() => ({
    matches,
    addEventListener: (_name: string, listener: () => void) => listeners.add(listener),
    removeEventListener: (_name: string, listener: () => void) => listeners.delete(listener),
  })));
}

afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
  vi.clearAllMocks();
});

describe("replay motion preference", () => {
  it("does not auto-play when reduced motion is requested", async () => {
    motionPreference(true);
    vi.mocked(api.historical).mockResolvedValue(history);
    render(<I18nProvider><DetailPanel train={train} station={null} overview={null} autoPlayReplay onClose={vi.fn()} onSelectStation={vi.fn()} onReplay={vi.fn()} onRaisedAlert={vi.fn()} /></I18nProvider>);
    expect(await screen.findByRole("button", { name: "Play" })).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Pause" })).not.toBeInTheDocument();
  });

  it("retains automatic replay when motion is allowed", async () => {
    motionPreference(false);
    vi.mocked(api.historical).mockResolvedValue(history);
    render(<I18nProvider><DetailPanel train={train} station={null} overview={null} autoPlayReplay onClose={vi.fn()} onSelectStation={vi.fn()} onReplay={vi.fn()} onRaisedAlert={vi.fn()} /></I18nProvider>);
    expect(await screen.findByRole("button", { name: "Pause" })).toBeInTheDocument();
  });
});
