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
import type { MapSettings } from "./map/CesiumGlobe";

const CesiumGlobe = dynamic(() => import("./map/CesiumGlobe"), { ssr: false });

const DEFAULT_SETTINGS: MapSettings = {
  routes: true, stations: true, labels: true, boundary: true,
  zoneExtents: false, trainModels: false, station3d: false,
  followSelected: false, imagery: "esri",
};
const SETTINGS_KEY = "br3d-map-settings";

function loadSettings(): MapSettings {
  try {
    const raw = localStorage.getItem(SETTINGS_KEY);
    if (raw) return { ...DEFAULT_SETTINGS, ...JSON.parse(raw) };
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

  const selectTrain = useCallback((n: string) => {
    setSelectedTrain(n); setSelectedStation(null); setStationDetail(null);
    setFocusSignal((s) => s + 1);
  }, []);
  const selectStation = useCallback((c: string) => {
    setSelectedStation(c); setSelectedTrain(null); setTrainDetail(null); setReplayPosition(null);
    setFocusSignal((s) => s + 1);
  }, []);
  const closeDetail = useCallback(() => {
    setSelectedTrain(null); setSelectedStation(null);
    setTrainDetail(null); setStationDetail(null); setReplayPosition(null);
  }, []);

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
        <h1>🛤 Bharat Rail 3D</h1>
        <span className="demo-badge">DEMO · SIMULATED TELEMETRY</span>
        <span className="sub">National railway monitoring digital twin — not a live NTES feed</span>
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

      <div className="main-row">
        <Sidebar
          tab={tab} setTab={(t) => { setTab(t); if (t === "alerts") data.refresh(); }}
          trains={data.trains} stations={data.stations} alerts={data.alerts}
          analytics={data.analytics}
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
          <CesiumGlobe
            routes={data.routes} stations={data.stations} zones={data.zones}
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
              {layer("trainModels", "3D train models", "procedural loco+coaches by category, exaggerated scale")}
              {layer("station3d", "3D station blocks", "zoom in to see")}
              {layer("followSelected", "Camera follow", "track the selected train continuously")}
              <h3>Basemap</h3>
              <select className="select-input" value={settings.imagery}
                onChange={(e) => setSettings((s) => ({ ...s, imagery: e.target.value as MapSettings["imagery"] }))}>
                <option value="esri">Esri World Imagery</option>
                <option value="osm">OpenStreetMap</option>
              </select>
              <p className="muted">Settings saved in this browser.</p>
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
        <span>Reference data: RailGrid India snapshot 2026.12.15 (Datameet stations · eRail train catalogue) · Geometry © OpenStreetMap contributors (schematic until OSM import) · Imagery: Esri World Imagery · CesiumJS</span>
      </footer>
    </div>
  );
}
