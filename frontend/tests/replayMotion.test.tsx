/** @vitest-environment jsdom */
import "@testing-library/jest-dom/vitest";
import { act, cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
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

  it("reports replay playback state for refresh scheduling", async () => {
    motionPreference(false);
    vi.mocked(api.historical).mockResolvedValue(history);
    const onPlaybackChange = vi.fn();
    render(<I18nProvider><DetailPanel train={train} station={null} overview={null} autoPlayReplay onPlaybackChange={onPlaybackChange} onClose={vi.fn()} onSelectStation={vi.fn()} onReplay={vi.fn()} onRaisedAlert={vi.fn()} /></I18nProvider>);
    expect(await screen.findByRole("button", { name: "Pause" })).toBeInTheDocument();
    await waitFor(() => expect(onPlaybackChange).toHaveBeenLastCalledWith(true));
    fireEvent.click(screen.getByRole("button", { name: "Pause" }));
    await waitFor(() => expect(onPlaybackChange).toHaveBeenLastCalledWith(false));
  });

  it("does not draw a zero-speed needle for unknown telemetry", async () => {
    motionPreference(true);
    vi.mocked(api.historical).mockResolvedValue(history);
    const { container } = render(<I18nProvider><DetailPanel train={{ ...train, speed_kmh: null }} station={null} overview={null} onClose={vi.fn()} onSelectStation={vi.fn()} onReplay={vi.fn()} onRaisedAlert={vi.fn()} /></I18nProvider>);
    const gauge = container.querySelector<HTMLElement>(".gauge-wrap") as HTMLElement;
    expect(gauge).toHaveTextContent("—");
    expect(gauge).not.toHaveTextContent("0");
    expect(gauge.querySelector("path[stroke='var(--orange)']")).toBeNull();
  });

  it("focuses a mobile detail sheet for a new selection", async () => {
    vi.stubGlobal("matchMedia", vi.fn().mockImplementation((query: string) => ({
      matches: query.includes("max-width"), addEventListener: vi.fn(), removeEventListener: vi.fn(),
    })));
    vi.mocked(api.historical).mockResolvedValue(history);
    const { container } = render(<I18nProvider><DetailPanel train={train} station={null} overview={null} focusSignal={1} onClose={vi.fn()} onSelectStation={vi.fn()} onReplay={vi.fn()} onRaisedAlert={vi.fn()} /></I18nProvider>);
    const panel = container.querySelector<HTMLElement>(".detail-panel") as HTMLElement;
    await waitFor(() => expect(panel).toHaveFocus());
    expect(panel).toHaveClass("selection-open");
  });

  it("does not emit a replay update for an equivalent train object", async () => {
    motionPreference(true);
    vi.mocked(api.historical).mockResolvedValue(history);
    const onReplay = vi.fn();
    const onClose = vi.fn();
    const onSelectStation = vi.fn();
    const onRaisedAlert = vi.fn();
    const panel = (value: TrainDetail) => (
      <I18nProvider><DetailPanel train={value} station={null} overview={null} onClose={onClose}
        onSelectStation={onSelectStation} onReplay={onReplay} onRaisedAlert={onRaisedAlert} /></I18nProvider>
    );
    const { rerender } = render(panel(train));
    await waitFor(() => expect(onReplay).toHaveBeenCalledWith(
      expect.objectContaining({ train_number: "T001", lat: 21 }),
    ));
    onReplay.mockClear();

    rerender(panel({ ...train }));
    await act(async () => { await Promise.resolve(); });
    expect(onReplay).not.toHaveBeenCalled();
  });
});
