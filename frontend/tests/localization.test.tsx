/** @vitest-environment jsdom */
import "@testing-library/jest-dom/vitest";
import { cleanup, fireEvent, render, screen } from "@testing-library/react";
import { afterEach, describe, expect, it } from "vitest";
import { I18nProvider, useI18n } from "../components/I18nProvider";
import AccessibleRailIndex from "../components/AccessibleRailIndex";
import { translations } from "../lib/translations";
import type { StationListItem, TrainListItem } from "../lib/types";

const train: TrainListItem = {
  train_number: "T001", train_name: "Test", category: "Express", origin: "A", destination: "B", zone: "Z",
  avg_speed_kmh: 50, status: "running", current_location: null, speed_kmh: 50, heading: 0, delay_minutes: 0,
  route_progress: 0, progress_km: 0, total_km: 100, data_freshness: "fresh", last_updated: null,
};
const station: StationListItem = {
  code: "S1", name: "Station", latitude: 20, longitude: 78, zone: "Z", zone_name: "Zone", division: "D",
  platform_count: 1, type: "station", trains_served: 1,
};

function Harness() {
  const { setLanguage } = useI18n();
  return (
    <>
      <button type="button" onClick={() => setLanguage("hi")}>Hindi</button>
      <AccessibleRailIndex trains={[train]} stations={[station]} onSelectTrain={() => {}} onSelectStation={() => {}} />
    </>
  );
}

afterEach(() => {
  cleanup();
  localStorage.clear();
});

describe("rendered localization", () => {
  it("updates visible component copy when the language changes", () => {
    render(<I18nProvider><Harness /></I18nProvider>);
    fireEvent.click(screen.getByText("Accessible train & station list"));
    expect(screen.getByPlaceholderText(translations.en.searchPlaceholder)).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "Hindi" }));
    expect(screen.getByText(translations.hi.accessibleList)).toBeInTheDocument();
    expect(screen.getByPlaceholderText(translations.hi.searchPlaceholder)).toBeInTheDocument();
    expect(document.documentElement.lang).toBe("hi");
  });
});
