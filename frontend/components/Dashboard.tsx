"use client";
import { useCallback, useEffect, useMemo, useState } from "react";
import dynamic from "next/dynamic";
import Sidebar, { type Tab } from "./Sidebar";
import DetailPanel from "./DetailPanel";
import { useRailData } from "../hooks/useRailData";
import { useTelemetry } from "../hooks/useTelemetry";
import { useDebouncedValue } from "../hooks/useDebouncedValue";
import { api } from "../lib/api";
import { mergeHeadings, mergePositions } from "../lib/positions";
import type { LatLng, StationDetail, TrainDetail } from "../lib/types";
import type { MapSettings } from "./map/IndiaVectorMap";
import { useI18n } from "./I18nProvider";
import AccessibleRailIndex from "./AccessibleRailIndex";

const IndiaVectorMap = dynamic(() => import("./map/IndiaVectorMap"), { ssr: false });

const DEFAULT_SETTINGS: MapSettings = {
  routes: true,
  stations: true,
  labels: true,
  boundary: true,
  zoneExtents: false,
  heatmaps: false,
  followSelected: false,
};
const SETTINGS_KEY = "br3d-map-settings";

function loadSettings(): MapSettings {
  try {
    const raw = localStorage.getItem(SETTINGS_KEY);
    if (raw) {
      const p = JSON.parse(raw) as Record<string, unknown>;
      return {
        routes: typeof p.routes === "boolean" ? p.routes : DEFAULT_SETTINGS.routes,
        stations: typeof p.stations === "boolean" ? p.stations : DEFAULT_SETTINGS.stations,
        labels: typeof p.labels === "boolean" ? p.labels : DEFAULT_SETTINGS.labels,
        boundary: typeof p.boundary === "boolean" ? p.boundary : DEFAULT_SETTINGS.boundary,
        zoneExtents: typeof p.zoneExtents === "boolean" ? p.zoneExtents : DEFAULT_SETTINGS.zoneExtents,
        heatmaps: typeof p.heatmaps === "boolean" ? p.heatmaps : DEFAULT_SETTINGS.heatmaps,
        followSelected: typeof p.followSelected === "boolean" ? p.followSelected : DEFAULT_SETTINGS.followSelected,
      };
    }
  } catch { /* ignore */ }
  return DEFAULT_SETTINGS;
}

interface Props {
  initialTrain?: string | null;
  initialStation?: string | null;
  initialTab?: Tab;
  initialAutoPlayReplay?: boolean;
}

export default function Dashboard({ initialTrain, initialStation, initialTab, initialAutoPlayReplay }: Props) {
  const { t, language, setLanguage, theme, setTheme } = useI18n();
  const data = useRailData();
  const telemetry = useTelemetry();
  const [tab, setTab] = useState<Tab>(initialTab ?? "trains");
  const [search, setSearch] = useState("");
  const debouncedSearch = useDebouncedValue(search, 300);
  const [statusFilter, setStatusFilter] = useState("");
  const [zoneFilter, setZoneFilter] = useState("");
  const [divisionFilter, setDivisionFilter] = useState("");
  const [selectedTrain, setSelectedTrain] = useState<string | null>(initialTrain ?? null);
  const [selectedStation, setSelectedStation] = useState<string | null>(initialStation ?? null);
  const [trainDetail, setTrainDetail] = useState<TrainDetail | null>(null);
  const [stationDetail, setStationDetail] = useState<StationDetail | null>(null);
  const [replayPosition, setReplayPosition] = useState<(LatLng & { train_number: string }) | null>(null);
  const [focusSignal, setFocusSignal] = useState(0);
  const [settings, setSettings] = useState<MapSettings>(DEFAULT_SETTINGS);
  const [settingsOpen, setSettingsOpen] = useState(false);
  const [rulesOpen, setRulesOpen] = useState(false);
  const [rules, setRules] = useState<Record<string, number>>({});
  const [notice, setNotice] = useState("");

  useEffect(() => { setSettings(loadSettings()); }, []);
  useEffect(() => {
    try { localStorage.setItem(SETTINGS_KEY, JSON.stringify(settings)); } catch { /* ignore */ }
  }, [settings]);
  const toggle = (k: keyof MapSettings) =>
    setSettings((s) => ({ ...s, [k]: !s[k] }));

  const zones = useMemo(
    () => Array.from(new Set(data.trains.map((t) => t.zone))).sort(), [data.trains]);
  const divisions = useMemo(
    () => Array.from(new Set(data.stations.map((s) => s.division).filter(Boolean))).sort(), [data.stations]);

  const positions = useMemo(
    () => mergePositions(data.trains, telemetry.live), [data.trains, telemetry.live]);
  const headings = useMemo(
    () => mergeHeadings(data.trains, telemetry.live), [data.trains, telemetry.live]);
  const delays = useMemo(() => {
    const map = new Map<string, number>();
    for (const t of data.trains) map.set(t.train_number, t.delay_minutes);
    telemetry.live.forEach((f, n) => map.set(n, f.delay_minutes));
    return map;
  }, [data.trains, telemetry.live]);

  const writeSelection = useCallback((train: string | null, station: string | null, currentTab = tab) => {
    if (typeof window === "undefined") return;
    const url = new URL(window.location.href);
    if (train) url.searchParams.set("train", train); else url.searchParams.delete("train");
    if (station) url.searchParams.set("station", station); else url.searchParams.delete("station");
    if (currentTab !== "trains") url.searchParams.set("tab", currentTab); else url.searchParams.delete("tab");
    window.history.replaceState({}, "", `${url.pathname}${url.search}${url.hash}`);
  }, [tab]);

  useEffect(() => {
    const params = new URLSearchParams(window.location.search);
    const queryTrain = params.get("train") || initialTrain || null;
    const queryStation = params.get("station") || initialStation || null;
    const queryTab = params.get("tab") as Tab | null;
    if (queryTrain) { setSelectedTrain(queryTrain); setSelectedStation(null); }
    if (queryStation) { setSelectedStation(queryStation); setSelectedTrain(null); }
    if (queryTab && ["trains", "stations", "alerts", "analytics"].includes(queryTab)) setTab(queryTab);
    // Only read the initial deep link; subsequent selections write with replaceState.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  const changeTab = useCallback((next: Tab) => {
    setTab(next);
    writeSelection(selectedTrain, selectedStation, next);
  }, [writeSelection, selectedTrain, selectedStation]);

  useEffect(() => {
    if (!rulesOpen) return;
    api.rules().then((r) => setRules(r.rules)).catch(() => setNotice("Could not load alert rules."));
  }, [rulesOpen]);

  const selectTrain = useCallback((n: string) => {
    setSelectedTrain(n); setSelectedStation(null); setStationDetail(null);
    setFocusSignal((s) => s + 1);
    writeSelection(n, null);
  }, [writeSelection]);
  const selectStation = useCallback((c: string) => {
    setSelectedStation(c); setSelectedTrain(null); setTrainDetail(null); setReplayPosition(null);
    setFocusSignal((s) => s + 1);
    writeSelection(null, c);
  }, [writeSelection]);
  const closeDetail = useCallback(() => {
    setSelectedTrain(null); setSelectedStation(null);
    setTrainDetail(null); setStationDetail(null); setReplayPosition(null);
    writeSelection(null, null);
  }, [writeSelection]);

  const shareView = async () => {
    try {
      await navigator.clipboard.writeText(window.location.href);
      setNotice("Share link copied.");
    } catch {
      setNotice("Copy the URL from your browser to share this view.");
    }
  };

  useEffect(() => {
    if (!selectedTrain) { setTrainDetail(null); return; }
    let alive = true;
    const load = () => api.train(selectedTrain)
      .then((d) => { if (alive) setTrainDetail(d); }).catch(() => {});
    load();
    const t = setInterval(load, 5000);
    return () => { alive = false; clearInterval(t); };
  }, [selectedTrain]);

  useEffect(() => {
    if (!selectedStation) { setStationDetail(null); return; }
    let alive = true;
    const load = () => api.station(selectedStation)
      .then((d) => { if (alive) setStationDetail(d); }).catch(() => {});
    load();
    const t = setInterval(load, 5000);
    return () => { alive = false; clearInterval(t); };
  }, [selectedStation]);

  const liveSelected = selectedTrain
    ? data.trains.find((t) => t.train_number === selectedTrain) : undefined;
  const shownTrain: TrainDetail | null = trainDetail && liveSelected
    ? { ...trainDetail, ...liveSelected, stops: trainDetail.stops, route: trainDetail.route,
        route_source: trainDetail.route_source, trajectory: trainDetail.trajectory, telemetry: trainDetail.telemetry }
    : trainDetail;

  const ov = data.overview;
  const layer = (k: keyof MapSettings, label: string, hint?: string) => (
    <label className="layer-row">
      <input type="checkbox" checked={Boolean(settings[k])} onChange={() => toggle(k)} />
      <span>{label}{hint && <span className="muted"> — {hint}</span>}</span>
    </label>
  );

  return (
    <div className="app-shell">
      <header className="topbar">
        <h1>🛤 {t("appTitle")}</h1>
        <span className="demo-badge">{t("demoBadge")}</span>
        <span className="sub">{t("subtitle")}</span>
        <button type="button" className="small-btn" onClick={shareView}>{t("shareView")}</button>
        <button type="button" className="small-btn" onClick={() => setRulesOpen((v) => !v)}>{t("alertRules")}</button>
        <a className="small-btn" href={api.exportUrl("csv")} download>{t("exportCsv")}</a>
        <label className="topbar-select"><span className="sr-only">{t("language")}</span>
          <select aria-label={t("language")} value={language} onChange={(e) => setLanguage(e.target.value as typeof language)}>
            <option value="en">English</option><option value="hi">हिन्दी</option><option value="bn">বাংলা</option>
          </select>
        </label>
        <label className="topbar-select"><span className="sr-only">{t("theme")}</span>
          <select aria-label={t("theme")} value={theme} onChange={(e) => setTheme(e.target.value as typeof theme)}>
            <option value="dark">{t("dark")}</option><option value="light">{t("light")}</option><option value="high-contrast">{t("highContrast")}</option>
          </select>
        </label>
        <span className="spacer" />
        <span className="stat-chip">
          <span className={`conn-dot${data.connected ? " on" : ""}`} /> REST{" "}
          <span className={`conn-dot${telemetry.connected ? " on" : ""}`} /> WS
        </span>
        {ov && <span className="stat-chip"><b>{ov.total_trains}</b> trains · <b>{ov.on_time_pct}%</b> on-time · avg <b>{ov.average_delay_minutes}m</b></span>}
        {data.feedStats?.available && (
          <span className="stat-chip" title={`Verified real network — RailGrid India snapshot ${data.feedStats.snapshot}. Reference/timetable data; live positions shown are the DEMO simulator fleet only.`}>
            Real network: <b>{data.feedStats.train_services.toLocaleString()}</b> services · <b>{data.feedStats.railgrid_station_codes.toLocaleString()}</b> stations
          </span>
        )}
        {data.failed.length > 0 && (
          <span className="stat-chip warn" title={`REST sources failing: ${data.failed.join(", ")}`}>
            ⚠ {data.failed.length} source{data.failed.length > 1 ? "s" : ""} failing
          </span>
        )}
        <span className="stat-chip">{data.lastUpdated ? data.lastUpdated.toLocaleTimeString() : "…"}</span>
      </header>

      <div aria-live="polite" className="status-banners">
        {(telemetry.stale || (!telemetry.connected && data.trains.length > 0)) && (
          <div className="status-banner warn" role="status">
            {t("staleStream")}
          </div>
        )}
        {!data.connected && !data.lastUpdated && (
          <div className="status-banner error" role="alert">
            {t("telemetryUnavailable")}
            <button type="button" className="small-btn" onClick={data.refreshAll}>{t("retry")}</button>
          </div>
        )}
        {data.failed.length > 0 && data.lastUpdated && (
          <div className="status-banner warn" role="status">
            {t("someSourcesFailed")} ({data.failed.join(", ")})
            <button type="button" className="small-btn" onClick={data.refreshAll}>{t("retryAll")}</button>
          </div>
        )}
        {notice && <div className="status-banner" role="status">{notice}<button type="button" className="small-btn" onClick={() => setNotice("")}>{t("dismiss")}</button></div>}
      </div>

      <div className="main-row">
        <Sidebar
          tab={tab} setTab={(next) => { changeTab(next); if (next === "alerts") data.refresh(); }}
          trains={data.trains} stations={data.stations} alerts={data.alerts}
          analytics={data.analytics}
          streamStale={telemetry.stale || !telemetry.connected}
          search={search} setSearch={setSearch} filterQuery={debouncedSearch}
          statusFilter={statusFilter} setStatusFilter={setStatusFilter}
          zoneFilter={zoneFilter} setZoneFilter={setZoneFilter}
          zones={zones}
          divisionFilter={divisionFilter} setDivisionFilter={setDivisionFilter}
          divisions={divisions}
          selectedTrain={selectedTrain} selectedStation={selectedStation}
          onSelectTrain={selectTrain} onSelectStation={selectStation}
          onResolveAlert={(id) => { api.resolveAlert(id).then(() => data.refresh()).catch(() => {}); }}
        />

        <main className="map-wrap">
          <IndiaVectorMap
            routes={data.routes} stations={data.stations} zones={data.zones} analytics={data.analytics}
            positions={positions} headings={headings} delays={delays}
            selectedTrain={selectedTrain} selectedStation={selectedStation}
            replayPosition={replayPosition}
            focusSignal={focusSignal}
            settings={settings}
            onSelectTrain={selectTrain} onSelectStation={selectStation}
          />
          <button className="map-settings-btn" onClick={() => setSettingsOpen((v) => !v)}>
            ⚙ Map settings
          </button>
          {settingsOpen && (
            <div className="map-settings-panel">
              <h3>Map layers</h3>
              {layer("routes", "Routes")}
              {layer("stations", "Stations")}
              {layer("labels", "Train labels")}
              {layer("boundary", "India boundary")}
              {layer("zoneExtents", "Zone extents", "indicative station hulls, not official boundaries")}
              {layer("heatmaps", "Delay heatmap", "live DEMO zone delay + recorded bottlenecks")}
              {layer("followSelected", "Camera follow", "track the selected train continuously")}
              <p className="muted">Settings saved in this browser.</p>
            </div>
          )}
          {rulesOpen && (
            <div className="map-settings-panel rules-panel" aria-label="Configurable alert rules">
              <h3>Alert rules · DEMO thresholds</h3>
              <p className="muted">Saved on the backend; invalid values are rejected.</p>
              {[
                ["delay_warning_min", "Delay warning (min)"],
                ["delay_critical_min", "Delay critical (min)"],
                ["deviation_km", "Route deviation (km)"],
                ["data_gap_seconds", "Telemetry gap (sec)"],
              ].map(([key, label]) => (
                <label className="rule-row" key={key}>
                  <span>{label}</span>
                  <input
                    type="number" min="0" step="any" value={rules[key] ?? ""}
                    onChange={(e) => setRules((r) => ({ ...r, [key]: Number(e.target.value) }))}
                  />
                </label>
              ))}
              <button
                type="button" className="action-btn secondary"
                onClick={async () => {
                  try {
                    const keys = ["delay_warning_min", "delay_critical_min", "deviation_km", "data_gap_seconds"];
                    const updated = await Promise.all(keys.map((key) => api.updateRule(key, rules[key])));
                    setRules(updated[updated.length - 1].rules);
                    setNotice("Alert rules saved.");
                  } catch { setNotice("Could not save rules — check values and permissions."); }
                }}
              >Save rules</button>
              <a className="small-btn" href={api.exportUrl("json")} download>Export JSON report</a>
            </div>
          )}
        </main>

        <DetailPanel
          train={shownTrain} station={stationDetail} overview={ov}
          autoPlayReplay={Boolean(initialAutoPlayReplay && selectedTrain === initialTrain)}
          onClose={closeDetail} onSelectStation={selectStation}
          onReplay={setReplayPosition} onRaisedAlert={data.refresh}
        />
      </div>

      <AccessibleRailIndex
        trains={data.trains} stations={data.stations}
        onSelectTrain={selectTrain} onSelectStation={selectStation}
      />

      <footer className="bottombar">
        <span><b>{ov?.total_trains ?? "—"}</b> trains</span>
        <span><b>{ov?.running_trains ?? "—"}</b> running</span>
        <span><b>{ov?.delayed_trains ?? "—"}</b> delayed 30m+</span>
        <span><b>{ov?.total_stations ?? "—"}</b> stations</span>
        <span><b>{ov?.total_zones ?? "—"}</b> zones</span>
        <span>Fresh: <b>{ov?.data_freshness?.fresh ?? "—"}</b></span>
        {data.feedStats?.available && (
          <>
            <span><b>{data.feedStats.train_services.toLocaleString()}</b> real train services (RailGrid {data.feedStats.snapshot})</span>
            <span><b>{data.feedStats.active_scheduled_friday.toLocaleString()}</b> active Fri (real timetable)</span>
          </>
        )}
        <span className="spacer" />
        <span>Reference data: RailGrid India snapshot 2026.12.15 (Datameet stations · eRail train catalogue) · Geometry © OpenStreetMap contributors (schematic until OSM import)</span>
      </footer>
    </div>
  );
}
