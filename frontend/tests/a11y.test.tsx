/** @vitest-environment jsdom */
import "@testing-library/jest-dom/vitest";
import { cleanup, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { useState, type ComponentProps } from "react";
import { afterEach, describe, expect, it, vi } from "vitest";
import axe from "axe-core";
import { I18nProvider } from "../components/I18nProvider";
import Sidebar from "../components/Sidebar";
import AccessiblePanel from "../components/AccessiblePanel";
import AccessibleRailIndex from "../components/AccessibleRailIndex";
import { nextTabIndex, trapPanelTab } from "../lib/a11y";
import type { StationListItem, TrainListItem } from "../lib/types";

const train: TrainListItem = {
  train_number: "T001", train_name: "Test Express", category: "Express", origin: "A", destination: "B",
  zone: "Z", avg_speed_kmh: 60, status: "running", current_location: { lat: 20, lng: 78 },
  speed_kmh: 60, heading: 90, delay_minutes: 0, route_progress: 0.5, progress_km: 500, total_km: 1000,
  data_freshness: "fresh", last_updated: null,
};
const station: StationListItem = {
  code: "ST1", name: "Test Station", latitude: 20, longitude: 78, zone: "Z", zone_name: "Zone",
  division: "D", platform_count: 2, type: "station", trains_served: 4,
};

function sidebarProps(overrides: Partial<ComponentProps<typeof Sidebar>> = {}): ComponentProps<typeof Sidebar> {
  return {
    tab: "trains", setTab: vi.fn(), trains: [train], stations: [station], alerts: [], analytics: null,
    streamStale: false, loading: false, search: "", setSearch: vi.fn(), filterQuery: "",
    statusFilter: "", setStatusFilter: vi.fn(), zoneFilter: "", setZoneFilter: vi.fn(), zones: ["Z"],
    divisionFilter: "", setDivisionFilter: vi.fn(), divisions: ["D"], selectedTrain: null, selectedStation: null,
    onSelectTrain: vi.fn(), onSelectStation: vi.fn(), onResolveAlert: vi.fn(), ...overrides,
  };
}

function PanelHarness() {
  const [open, setOpen] = useState(false);
  return (
    <div className="app-shell">
      <button type="button" onClick={() => setOpen(true)}>Open settings</button>
      {open && (
        <AccessiblePanel id="test-panel" label="Map layers" onClose={() => setOpen(false)}>
          <label>Route <input data-autofocus aria-label="Route layer" /></label>
          <button type="button">Save</button>
        </AccessiblePanel>
      )}
    </div>
  );
}

afterEach(() => {
  cleanup();
  document.body.removeAttribute("inert");
  document.querySelector(".app-shell")?.removeAttribute("inert");
});

describe("keyboard and accessible UI", () => {
  it("wraps roving tab indices and keeps modal Tab focus inside", () => {
    expect(nextTabIndex(0, 4, 1)).toBe(1);
    expect(nextTabIndex(0, 4, -1)).toBe(3);
    document.body.innerHTML = '<div id="panel" tabindex="-1"><button id="first">First</button><button id="last">Last</button></div><button id="outside">Outside</button>';
    const panel = document.getElementById("panel") as HTMLElement;
    const last = document.getElementById("last") as HTMLButtonElement;
    last.focus();
    const event = new KeyboardEvent("keydown", { key: "Tab", bubbles: true, cancelable: true });
    trapPanelTab(event, panel);
    expect(event.defaultPrevented).toBe(true);
    expect(document.getElementById("first")).toHaveFocus();
  });

  it("supports arrow-key tab navigation with roving focus", () => {
    const setTab = vi.fn();
    render(<I18nProvider><Sidebar {...sidebarProps({ setTab })} /></I18nProvider>);
    const trainsTab = screen.getByRole("tab", { name: /Trains/ });
    trainsTab.focus();
    fireEvent.keyDown(trainsTab, { key: "ArrowRight" });
    expect(setTab).toHaveBeenCalledWith("stations");
    expect(screen.getByRole("tab", { name: /Stations/ })).toHaveFocus();
  });

  it("moves focus into a panel, closes on Escape, and restores the trigger", async () => {
    const user = userEvent.setup();
    render(<I18nProvider><PanelHarness /></I18nProvider>);
    const trigger = screen.getByRole("button", { name: "Open settings" });
    await user.click(trigger);
    const dialog = await screen.findByRole("dialog", { name: "Map layers" });
    expect(dialog).toBeInTheDocument();
    expect(screen.getByRole("textbox", { name: "Route layer" })).toHaveFocus();
    await user.keyboard("{Escape}");
    await waitFor(() => expect(screen.queryByRole("dialog")).not.toBeInTheDocument());
    expect(trigger).toHaveFocus();
    expect(document.querySelector(".app-shell")).not.toHaveAttribute("inert");
  });

  it("pages the DOM alternative instead of silently dropping large rosters", async () => {
    const user = userEvent.setup();
    const trains = Array.from({ length: 205 }, (_, index) => ({
      ...train, train_number: `T${String(index).padStart(3, "0")}`, train_name: `Train ${index}`,
    }));
    const stations = Array.from({ length: 101 }, (_, index) => ({ ...station, code: `S${index}`, name: `Station ${index}` }));
    render(<I18nProvider><AccessibleRailIndex trains={trains} stations={stations} onSelectTrain={vi.fn()} onSelectStation={vi.fn()} /></I18nProvider>);
    fireEvent.click(screen.getByText("Accessible train & station list"));
    expect(document.querySelectorAll("tbody tr")).toHaveLength(200);
    const trainSection = screen.getByRole("heading", { name: "Trains (205)" }).closest("section") as HTMLElement;
    await user.click(within(trainSection).getByRole("button", { name: "Next" }));
    expect(within(trainSection).getByText(/T100/)).toBeInTheDocument();
    await user.click(within(trainSection).getByRole("button", { name: "Next" }));
    expect(within(trainSection).getByText(/T200/)).toBeInTheDocument();
    expect(document.querySelectorAll("tbody tr")).toHaveLength(105);
    const stationSection = screen.getByRole("heading", { name: "Stations (101)" }).closest("section") as HTMLElement;
    await user.click(within(stationSection).getByRole("button", { name: "Next" }));
    expect(within(stationSection).getByText(/S100/)).toBeInTheDocument();
    expect(document.querySelectorAll("tbody tr")).toHaveLength(6);
  });

  it("virtualizes a large sidebar roster without removing the accessible index", async () => {
    const trains = Array.from({ length: 205 }, (_, index) => ({
      ...train, train_number: `T${String(index).padStart(3, "0")}`, train_name: `Train ${index}`,
    }));
    render(<I18nProvider><Sidebar {...sidebarProps({ trains })} /></I18nProvider>);
    const virtualized = document.querySelector(".virtualized-train-list");
    expect(virtualized).toBeInTheDocument();
    const renderedRows = virtualized?.querySelectorAll(".list-item") ?? [];
    expect(renderedRows.length).toBeGreaterThan(0);
    expect(renderedRows.length).toBeLessThan(trains.length);
    const results = await axe.run(document.body, { rules: { "color-contrast": { enabled: false } } });
    const severe = results.violations.filter((violation) => ["serious", "critical"].includes(violation.impact ?? ""));
    expect(severe.map((violation) => ({ id: violation.id, nodes: violation.nodes.map((node) => node.target) }))).toEqual([]);
  });

  it("moves train focus with arrow keys and exposes removable filter chips", async () => {
    const second = { ...train, train_number: "T002", train_name: "Second Express" };
    const setSearch = vi.fn();
    render(<I18nProvider><Sidebar {...sidebarProps({ trains: [train, second], search: "T001", filterQuery: "", setSearch })} /></I18nProvider>);
    const first = screen.getByText("T001 · Test Express").closest("button") as HTMLButtonElement;
    const next = screen.getByText("T002 · Second Express").closest("button") as HTMLButtonElement;
    first.focus();
    fireEvent.keyDown(first, { key: "ArrowDown" });
    await waitFor(() => expect(next).toHaveFocus());
    fireEvent.click(screen.getByRole("button", { name: "Remove Search train number, name, or station filter" }));
    expect(setSearch).toHaveBeenCalledWith("");
  });

  it("reports no serious or critical axe issues in the core sidebar/index flow", async () => {
    render(<I18nProvider><div className="app-shell"><Sidebar {...sidebarProps()} /><AccessibleRailIndex trains={[train]} stations={[station]} onSelectTrain={vi.fn()} onSelectStation={vi.fn()} /></div></I18nProvider>);
    const results = await axe.run(document.body, { rules: { "color-contrast": { enabled: false } } });
    const severe = results.violations.filter((violation) => ["serious", "critical"].includes(violation.impact ?? ""));
    expect(severe.map((violation) => ({ id: violation.id, nodes: violation.nodes.map((node) => node.target) }))).toEqual([]);
  });

  it("matches alphanumeric train numbers case-insensitively in the accessible index", () => {
    render(<I18nProvider><AccessibleRailIndex trains={[train]} stations={[station]} onSelectTrain={vi.fn()} onSelectStation={vi.fn()} /></I18nProvider>);
    fireEvent.click(screen.getByText("Accessible train & station list"));
    const input = document.getElementById("accessible-rail-search") as HTMLInputElement;
    expect(screen.getByRole("textbox", { name: "Search accessible train and station list" })).toBe(input);
    fireEvent.change(input, { target: { value: "t001" } });
    expect(screen.getByRole("button", { name: /T001 · Test Express/ })).toBeInTheDocument();
  });

  it("shows early trains as early rather than on time", () => {
    render(<I18nProvider><Sidebar {...sidebarProps({ trains: [{ ...train, delay_minutes: -5 }] })} /></I18nProvider>);
    expect(screen.getByText("5m early")).toBeInTheDocument();
    expect(screen.queryByText("On time")).not.toBeInTheDocument();
  });
});
