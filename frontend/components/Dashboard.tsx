"use client";
import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import dynamic from "next/dynamic";
import Sidebar, { type Tab } from "./Sidebar";
import DetailPanel from "./DetailPanel";
import AccessiblePanel from "./AccessiblePanel";
import { useRailData } from "../hooks/useRailData";
import { useTelemetry } from "../hooks/useTelemetry";
import { useDebouncedValue } from "../hooks/useDebouncedValue";
import { useDataContract } from "../hooks/useDataContract";
import { useKeyboardShortcuts } from "../hooks/useKeyboardShortcuts";
import { api } from "../lib/api";
import { mergeHeadings, mergePositions } from "../lib/positions";
import { applyViewState, normalizeDashboardPath, readViewState } from "../lib/viewState";
import type { LatLng, StationDetail, TrainDetail } from "../lib/types";
import type { TranslationValues } from "../lib/i18nTypes";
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
// Keep the original key so existing operators do not lose their saved layers.
const SETTINGS_KEY = "br3d-map-settings";

type Notice = { key: string; values?: TranslationValues } | null;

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
  const [searchActive, setSearchActive] = useState(false);
  const [replayPlaying, setReplayPlaying] = useState(false);
  const refreshPaused = searchActive || replayPlaying;
  const data = useRailData(refreshPaused);
  const { meta: dataContract, error: dataContractError } = useDataContract(refreshPaused);
  const activeTrainNumbers = useMemo(
    () => new Set(data.trains.map((train) => train.train_number)),
    [data.trains],
  );
  const telemetry = useTelemetry(activeTrainNumbers);
  const [urlReady, setUrlReady] = useState(false);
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
  const [notice, setNotice] = useState<Notice>(null);
  const selectionReturnRef = useRef<HTMLElement | null>(null);
  const refreshPausedRef = useRef(refreshPaused);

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
    const map = new Map<string, number | null>();
    for (const t of data.trains) map.set(t.train_number, t.delay_minutes);
    telemetry.live.forEach((f, n) => {
      if (map.has(n)) map.set(n, f.delay_minutes);
    });
    return map;
  }, [data.trains, telemetry.live]);

  useEffect(() => { refreshPausedRef.current = refreshPaused; }, [refreshPaused]);

  useEffect(() => {
    const view = readViewState(window.location.search);
    const hasTrainParam = view.train !== null;
    const hasStationParam = view.station !== null;
    // A route prop is only a fallback when the URL has no explicit selection.
    // Otherwise `/station/NDLS?train=T001` would incorrectly reopen NDLS.
    const queryTrain = hasTrainParam ? view.train : !hasStationParam ? initialTrain ?? null : null;
    const queryStation = hasStationParam ? view.station : !hasTrainParam ? initialStation ?? null : null;
    if (queryTrain) { setSelectedTrain(queryTrain); setSelectedStation(null); }
    else if (queryStation) { setSelectedStation(queryStation); setSelectedTrain(null); }
    if (view.tab && ["trains", "stations", "alerts", "analytics"].includes(view.tab)) setTab(view.tab as Tab);
    setSearch(view.search);
    setStatusFilter(view.status);
    setZoneFilter(view.zone);
    setDivisionFilter(view.division);
    setUrlReady(true);
    // Read the initial deep link once; later changes are written with replaceState.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  useEffect(() => {
    if (!urlReady || typeof window === "undefined") return;
    const url = new URL(window.location.href);
    const originalPath = `${url.pathname}${url.search}${url.hash}`;
    const viewState = {
      train: selectedTrain, station: selectedStation, tab,
      search, status: statusFilter, zone: zoneFilter, division: divisionFilter,
    };
    applyViewState(url, viewState);
    normalizeDashboardPath(url, viewState);
    const next = `${url.pathname}${url.search}${url.hash}`;
    if (next !== originalPath) window.history.replaceState({}, "", next);
  }, [urlReady, selectedTrain, selectedStation, tab, search, statusFilter, zoneFilter, divisionFilter]);

  const changeTab = useCallback((next: Tab) => { setTab(next); }, []);

  useEffect(() => {
    if (!rulesOpen) return;
    api.rules().then((r) => setRules(r.rules)).catch(() => setNotice({ key: "rulesLoadError" }));
  }, [rulesOpen]);

  const rememberSelectionFocus = useCallback(() => {
    if (typeof document === "undefined") return;
    const active = document.activeElement;
    if (active instanceof HTMLElement && !active.closest(".detail-panel")) selectionReturnRef.current = active;
  }, []);

  const selectTrain = useCallback((n: string) => {
    rememberSelectionFocus();
    setSelectedTrain(n); setSelectedStation(null); setTrainDetail(null); setStationDetail(null); setReplayPlaying(false);
    setFocusSignal((s) => s + 1);
  }, [rememberSelectionFocus]);
  const selectStation = useCallback((c: string) => {
    rememberSelectionFocus();
    setSelectedStation(c); setSelectedTrain(null); setTrainDetail(null); setStationDetail(null); setReplayPosition(null); setReplayPlaying(false);
    setFocusSignal((s) => s + 1);
  }, [rememberSelectionFocus]);
  const closeDetail = useCallback(() => {
    setSelectedTrain(null); setSelectedStation(null);
    setTrainDetail(null); setStationDetail(null); setReplayPosition(null); setReplayPlaying(false);
    if (typeof window !== "undefined") {
      window.requestAnimationFrame(() => {
        if (selectionReturnRef.current?.isConnected) selectionReturnRef.current.focus();
        selectionReturnRef.current = null;
      });
    }
  }, []);

  const focusSearch = useCallback(() => {
    if (typeof document === "undefined") return;
    const input = document.getElementById("train-search");
    if (input instanceof HTMLInputElement) {
      input.focus();
      input.select();
    }
  }, []);
  const handlePlaybackChange = useCallback((playing: boolean) => setReplayPlaying(playing), []);
  useKeyboardShortcuts({
    onSearch: focusSearch, onCloseDetail: closeDetail,
    detailOpen: Boolean(selectedTrain || selectedStation),
  });

  const shareView = async () => {
    try {
      const url = new URL(window.location.href);
      const viewState = {
        train: selectedTrain, station: selectedStation, tab,
        search, status: statusFilter, zone: zoneFilter, division: divisionFilter,
      };
      applyViewState(url, viewState);
      normalizeDashboardPath(url, viewState);
      await navigator.clipboard.writeText(url.toString());
      setNotice({ key: "shareLinkCopied" });
    } catch {
      setNotice({ key: "copyLink" });
    }
  };

  useEffect(() => {
    if (!selectedTrain) { setTrainDetail(null); return; }
    let alive = true;
    const load = () => api.train(selectedTrain)
      .then((d) => { if (alive) setTrainDetail(d); }).catch(() => {});
    load();
    const t = setInterval(() => { if (!refreshPausedRef.current) load(); }, 5000);
    return () => { alive = false; clearInterval(t); };
  }, [selectedTrain]);

  useEffect(() => {
    if (!selectedStation) { setStationDetail(null); return; }
    let alive = true;
    const load = () => api.station(selectedStation)
      .then((d) => { if (alive) setStationDetail(d); }).catch(() => {});
    load();
    const t = setInterval(() => { if (!refreshPausedRef.current) load(); }, 5000);
    return () => { alive = false; clearInterval(t); };
  }, [selectedStation]);

  const liveSelected = selectedTrain
    ? data.trains.find((t) => t.train_number === selectedTrain) : undefined;
  const matchingDetail = trainDetail?.train_number === selectedTrain ? trainDetail : null;
  const trainBase = liveSelected ?? matchingDetail;
  const shownTrain: TrainDetail | null = trainBase
    ? {
        // Live roster values are the freshest telemetry. Detail-only responses
        // provide stops/route metadata, and can also open a direct-link sheet
        // when the train is absent from the current roster.
        ...matchingDetail, ...trainBase,
        stops: matchingDetail?.stops ?? [], route: matchingDetail?.route ?? [],
        route_source: matchingDetail?.route_source ?? "unknown",
        trajectory: matchingDetail?.trajectory ?? [], telemetry: matchingDetail?.telemetry ?? {},
      }
    : null;

  const ov = data.overview;
  const liveMode = Boolean(ov?.mode.toUpperCase().startsWith("LIVE"));
  const pendingMode = Boolean(ov?.mode.toUpperCase().startsWith("PENDING"));
  const feedMode = liveMode || pendingMode;
  const layer = (k: keyof MapSettings, labelKey: string, hintKey?: string) => (
    <label className="layer-row">
      <input type="checkbox" data-autofocus={k === "routes" ? true : undefined} checked={Boolean(settings[k])} onChange={() => toggle(k)} />
      <span>{t(labelKey)}{hintKey && <span className="muted"> — {t(hintKey)}</span>}</span>
    </label>
  );
  const toggleSettings = () => {
    setRulesOpen(false);
    setSettingsOpen((value) => !value);
  };
  const toggleRules = () => {
    setSettingsOpen(false);
    setRulesOpen((value) => !value);
  };
  const locale = language === "en" ? "en-IN" : language;
  const number = (value: number | null | undefined) =>
    value === null || value === undefined ? "—" : value.toLocaleString(locale);
  const ruleFields: [string, string][] = [
    ["delay_warning_min", "delayWarningMin"],
    ["delay_critical_min", "delayCriticalMin"],
    ["deviation_km", "deviationKm"],
    ["data_gap_seconds", "dataGapSeconds"],
  ];

  return (
    <div className="app-shell">
      <header className="topbar">
        <h1><span aria-hidden="true">🛤 </span>{t("appTitle")}</h1>
        <span className={liveMode ? "demo-badge live-badge" : pendingMode ? "demo-badge pending-badge" : "demo-badge"}>
          {liveMode ? t("liveBadge") : pendingMode ? t("pendingBadge") : t("demoBadge")}
        </span>
        <span className="sub">{liveMode ? t("liveSubtitle") : pendingMode ? t("pendingSubtitle") : t("subtitle")}</span>
        <button type="button" className="small-btn" onClick={shareView}>{t("shareView")}</button>
        <button type="button" className="small-btn" onClick={toggleRules} aria-expanded={rulesOpen} aria-controls="alert-rules-panel" aria-haspopup="dialog">{t("alertRules")}</button>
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
        <span className="stat-chip connection-chip" aria-label={t("connectionStatus", { rest: t(data.connected ? "connected" : "offline"), ws: t(telemetry.connected ? "connected" : "offline") })}>
          <span className={`conn-dot${data.connected ? " on" : ""}`} aria-hidden="true" /> REST{" "}
          <span className={`conn-dot${telemetry.connected ? " on" : ""}`} aria-hidden="true" /> WS
        </span>
        {ov && <span className="stat-chip">{t("overviewStats", { total: number(ov.total_trains), onTime: number(ov.on_time_pct), average: number(ov.average_delay_minutes) })}</span>}
        {data.feedStats?.available && (
          <span className="stat-chip" title={t("realNetworkTitle", { snapshot: data.feedStats.snapshot })}>
            {t("realNetwork", { services: number(data.feedStats.train_services), stations: number(data.feedStats.railgrid_station_codes) })}
          </span>
        )}
        {data.failed.length > 0 && (
          <span className="stat-chip warn" title={t("sourceFailureTitle", { sources: data.failed.join(", ") })}>
            ⚠ {t("sourceFailure", { count: data.failed.length, s: data.failed.length > 1 ? "s" : "" })}
          </span>
        )}
        <span className="stat-chip">{data.lastUpdated ? data.lastUpdated.toLocaleTimeString(locale) : "…"}</span>
      </header>

      <div aria-live="polite" className="status-banners">
        {(telemetry.stale || (!telemetry.connected && data.trains.length > 0)) && (
          <div className="status-banner warn" role="status">
            {t("staleStream")}
          </div>
        )}
        {!data.loading && !data.connected && !data.lastUpdated && (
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
        {data.error && data.lastUpdated && (
          <div className="status-banner error" role="alert">
            {t("error")}
            <button type="button" className="small-btn" onClick={data.refreshAll}>{t("retry")}</button>
          </div>
        )}
        {notice && <div className="status-banner" role="status">{t(notice.key, notice.values)}<button type="button" className="small-btn" onClick={() => setNotice(null)}>{t("dismiss")}</button></div>}
      </div>

      <div className="main-row">
        <Sidebar
          tab={tab} setTab={(next) => { changeTab(next); if (next === "alerts") data.refresh(); }}
          trains={data.trains} stations={data.stations} alerts={data.alerts}
          analytics={data.analytics}
          streamStale={telemetry.stale || !telemetry.connected}
          loading={data.loading}
          liveMode={feedMode}
          search={search} setSearch={setSearch} filterQuery={debouncedSearch}
          onSearchFocus={() => setSearchActive(true)} onSearchBlur={() => setSearchActive(false)}
          statusFilter={statusFilter} setStatusFilter={setStatusFilter}
          zoneFilter={zoneFilter} setZoneFilter={setZoneFilter}
          zones={zones}
          divisionFilter={divisionFilter} setDivisionFilter={setDivisionFilter}
          divisions={divisions}
          selectedTrain={selectedTrain} selectedStation={selectedStation}
          onSelectTrain={selectTrain} onSelectStation={selectStation}
          onResolveAlert={(id) => { api.resolveAlert(id).then(() => data.refresh()).catch(() => {}); }}
        />

        <main className="map-wrap" aria-label={t("mapRegion")} aria-busy={data.loading}>
          <IndiaVectorMap
            routes={data.routes} stations={data.stations} zones={data.zones} analytics={data.analytics}
            positions={positions} headings={headings} delays={delays}
            selectedTrain={selectedTrain} selectedStation={selectedStation}
            replayPosition={replayPosition}
            focusSignal={focusSignal}
            settings={settings}
            onSelectTrain={selectTrain} onSelectStation={selectStation}
          />
          <button type="button" className="map-settings-btn" onClick={toggleSettings} aria-expanded={settingsOpen} aria-controls="map-settings-panel" aria-haspopup="dialog">
            <span aria-hidden="true">⚙ </span>{t("mapSettings")}
          </button>
          {settingsOpen && (
            <AccessiblePanel id="map-settings-panel" label={t("mapLayers")} onClose={() => setSettingsOpen(false)}>
              <h3>{t("mapLayers")}</h3>
              {layer("routes", "routes")}
              {layer("stations", "stationLayer")}
              {layer("labels", "labels")}
              {layer("boundary", "boundary")}
              {layer("zoneExtents", "zoneExtents", "zoneExtentsHint")}
              {layer("heatmaps", "heatmaps", "heatmapHint")}
              {layer("followSelected", "cameraFollow", "cameraFollowHint")}
              <p className="muted">{t("settingsSaved")}</p>
            </AccessiblePanel>
          )}
          {rulesOpen && (
            <AccessiblePanel id="alert-rules-panel" className="rules-panel" label={t("configurableAlertRules")} onClose={() => setRulesOpen(false)}>
              <h3>{t("alertRulesDemo")}</h3>
              <p className="muted">{t("rulesBackendNote")}</p>
              {ruleFields.map(([key, labelKey]) => (
                <label className="rule-row" key={key}>
                  <span>{t(labelKey)}</span>
                  <input
                    type="number" min="0" step="any" value={rules[key] ?? ""} aria-label={t(labelKey)}
                    data-autofocus={key === "delay_warning_min" ? true : undefined}
                    onChange={(e) => setRules((r) => ({ ...r, [key]: Number(e.target.value) }))}
                  />
                </label>
              ))}
              <button
                type="button" className="action-btn secondary"
                onClick={async () => {
                  try {
                    const keys = ruleFields.map(([key]) => key);
                    const updated = await Promise.all(keys.map((key) => api.updateRule(key, rules[key])));
                    setRules(updated[updated.length - 1].rules);
                    setNotice({ key: "rulesSaved" });
                  } catch { setNotice({ key: "rulesSaveError" }); }
                }}
              >{t("saveRules")}</button>
              <a className="small-btn" href={api.exportUrl("json")} download>{t("exportJsonReport")}</a>
            </AccessiblePanel>
          )}
        </main>

        <DetailPanel
          train={shownTrain} station={stationDetail} overview={ov} loading={data.loading}
          liveMode={feedMode} meta={dataContract} metaError={dataContractError}
          focusSignal={focusSignal} onPlaybackChange={handlePlaybackChange}
          autoPlayReplay={Boolean(initialAutoPlayReplay && selectedTrain === initialTrain)}
          onClose={closeDetail} onSelectStation={selectStation}
          onReplay={setReplayPosition} onRaisedAlert={data.refresh}
        />
      </div>

      <AccessibleRailIndex
        loading={data.loading}
        trains={data.trains} stations={data.stations}
        onSelectTrain={selectTrain} onSelectStation={selectStation}
      />

      <footer className="bottombar">
        <span>{t("footerTrains", { value: ov?.total_trains ?? "—" })}</span>
        <span>{t("footerRunning", { value: ov?.running_trains ?? "—" })}</span>
        <span>{t("footerDelayed", { value: ov?.delayed_trains ?? "—" })}</span>
        <span>{t("footerStations", { value: ov?.total_stations ?? "—" })}</span>
        <span>{t("footerZones", { value: ov?.total_zones ?? "—" })}</span>
        <span>{t("footerFresh", { value: ov?.data_freshness?.fresh ?? "—" })}</span>
        {data.feedStats?.available && (
          <>
            <span>{t("footerRealServices", { value: number(data.feedStats.train_services), snapshot: data.feedStats.snapshot })}</span>
            <span>{t("footerActiveFriday", { value: number(data.feedStats.active_scheduled_friday) })}</span>
          </>
        )}
        <span className="spacer" />
        <span>{t("referenceData", { snapshot: data.feedStats?.snapshot ?? "—" })}</span>
      </footer>
    </div>
  );
}
