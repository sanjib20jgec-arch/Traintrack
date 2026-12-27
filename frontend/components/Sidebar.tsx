"use client";
import { useEffect, useRef, useState, type KeyboardEvent as ReactKeyboardEvent } from "react";
import { Virtuoso, type VirtuosoHandle } from "react-virtuoso";
import { filterStations, filterTrains } from "../lib/filters";
import type { Analytics, RailAlert, StationListItem, TrainListItem } from "../lib/types";
import { BarList } from "./Charts";
import { useI18n } from "./I18nProvider";
import { AlertIcon, ChartIcon, PinIcon, TrainIcon } from "./Icons";

export type Tab = "trains" | "stations" | "alerts" | "analytics";

const VIRTUALIZE_THRESHOLD = 200;

function FilterChip({ label, ariaLabel, onClear }: { label: string; ariaLabel: string; onClear: () => void }) {
  return (
    <button type="button" className="small-btn filter-chip" aria-label={ariaLabel} onClick={onClear}>
      {label} <span aria-hidden="true">×</span>
    </button>
  );
}

interface Props {
  tab: Tab; setTab: (t: Tab) => void;
  trains: TrainListItem[]; stations: StationListItem[];
  alerts: RailAlert[]; analytics: Analytics | null;
  streamStale: boolean;
  loading?: boolean;
  liveMode?: boolean;
  search: string; setSearch: (s: string) => void;
  onSearchFocus?: () => void;
  onSearchBlur?: () => void;
  /** Debounced copy of `search` used for filtering. */
  filterQuery: string;
  statusFilter: string; setStatusFilter: (s: string) => void;
  zoneFilter: string; setZoneFilter: (s: string) => void;
  zones: string[];
  divisionFilter: string; setDivisionFilter: (s: string) => void;
  divisions: string[];
  selectedTrain: string | null; selectedStation: string | null;
  onSelectTrain: (n: string) => void; onSelectStation: (c: string) => void;
  onResolveAlert: (id: number) => void;
}

const tabDefinitions: { id: Tab; label: string; icon: typeof TrainIcon }[] = [
  { id: "trains", label: "trains", icon: TrainIcon },
  { id: "stations", label: "stations", icon: PinIcon },
  { id: "alerts", label: "alerts", icon: AlertIcon },
  { id: "analytics", label: "analytics", icon: ChartIcon },
];

export default function Sidebar(p: Props) {
  const { t, localize, localizeSeverity } = useI18n();
  const [savedSearches, setSavedSearches] = useState<string[]>([]);
  useEffect(() => {
    try {
      const saved = JSON.parse(localStorage.getItem("br3d-saved-searches") || "[]") as unknown;
      if (Array.isArray(saved)) setSavedSearches(saved.filter((item): item is string => typeof item === "string").slice(0, 10));
    } catch { /* ignore malformed local state */ }
  }, []);
  const q = p.filterQuery.trim();
  const listRef = useRef<HTMLDivElement>(null);
  const virtuosoRef = useRef<VirtuosoHandle>(null);
  const formatDelay = (value: number | null) =>
    value === null ? t("unknown") :
      value < 0 ? t("earlyValue", { value: Math.abs(value) }) :
        value >= 30 ? t("delayValue", { value }) : t("onTime");
  const trains = filterTrains(p.trains, { query: q, status: p.statusFilter, zone: p.zoneFilter });
  const stations = filterStations(p.stations, {
    query: q, zone: p.zoneFilter, division: p.divisionFilter,
  });
  // The full network has ~9.7k stations; cap DOM rows and prompt to refine.
  const shownStations = stations.slice(0, 300);
  const saveSearch = () => {
    const value = p.search.trim();
    if (!value) return;
    const next = [value, ...savedSearches.filter((item) => item !== value)].slice(0, 10);
    setSavedSearches(next);
    try { localStorage.setItem("br3d-saved-searches", JSON.stringify(next)); } catch { /* storage disabled */ }
  };
  const clearFilters = () => {
    p.setSearch(""); p.setStatusFilter(""); p.setZoneFilter(""); p.setDivisionFilter("");
  };
  const hasActiveFilters = Boolean(q || p.search.trim() || p.statusFilter || p.zoneFilter || p.divisionFilter);
  const handleTabKeyDown = (event: ReactKeyboardEvent<HTMLButtonElement>, index: number) => {
    let next = index;
    if (event.key === "ArrowRight") next = (index + 1) % tabDefinitions.length;
    else if (event.key === "ArrowLeft") next = (index - 1 + tabDefinitions.length) % tabDefinitions.length;
    else if (event.key === "Home") next = 0;
    else if (event.key === "End") next = tabDefinitions.length - 1;
    else return;
    event.preventDefault();
    p.setTab(tabDefinitions[next].id);
    const buttons = event.currentTarget.parentElement?.querySelectorAll<HTMLButtonElement>('[role="tab"]');
    buttons?.[next]?.focus();
  };

  const focusTrainAt = (index: number) => {
    const virtualized = trains.length > VIRTUALIZE_THRESHOLD;
    if (virtualized) virtuosoRef.current?.scrollToIndex(index);
    const focus = (attempt = 0) => {
      const button = listRef.current?.querySelector<HTMLButtonElement>(`[data-train-index="${index}"]`);
      if (button) { button.focus(); return; }
      // Virtuoso renders the destination after its scroll update; retry briefly
      // instead of leaving keyboard focus on an off-screen row.
      if (virtualized && attempt < 10) window.setTimeout(() => focus(attempt + 1), 50);
    };
    if (virtualized) window.setTimeout(() => focus(), 0);
    else if (typeof window.requestAnimationFrame === "function") window.requestAnimationFrame(() => focus());
    else focus();
  };
  const handleTrainKeyDown = (event: ReactKeyboardEvent<HTMLButtonElement>, index: number) => {
    if (!["ArrowDown", "ArrowUp", "Home", "End"].includes(event.key)) return;
    event.preventDefault();
    let nextIndex = index;
    if (event.key === "ArrowDown") nextIndex = Math.min(index + 1, trains.length - 1);
    if (event.key === "ArrowUp") nextIndex = Math.max(index - 1, 0);
    if (event.key === "Home") nextIndex = 0;
    if (event.key === "End") nextIndex = trains.length - 1;
    if (nextIndex !== index) focusTrainAt(nextIndex);
  };
  const renderTrain = (train: TrainListItem, index: number) => (
    <button key={train.train_number} type="button" data-train-index={index}
      aria-pressed={p.selectedTrain === train.train_number} aria-keyshortcuts="ArrowUp ArrowDown Home End"
      className={`list-item${p.selectedTrain === train.train_number ? " selected" : ""}`}
      onClick={() => p.onSelectTrain(train.train_number)}
      onKeyDown={(event) => handleTrainKeyDown(event, index)}>
      <div className="tt">
        <span>{train.train_number} · {train.train_name}</span>
        <span className={`pill ${train.delay_minutes === null ? "grey" : train.delay_minutes >= 30 ? "red" : "green"}`}>
          {formatDelay(train.delay_minutes)}
        </span>
        {(p.streamStale || train.data_freshness === "stale") && <span className="pill red">{t("stale")}</span>}
      </div>
      <div className="tm">{train.origin} → {train.destination} · {train.zone} · {train.category}</div>
      <div className="tm">{train.speed_kmh === null ? "—" : `${Math.round(train.speed_kmh)} km/h`} · {Math.round(train.route_progress * 100)}% · {localize(train.data_freshness)}</div>
      {Boolean(train.anomaly_types?.length) && <div className="tm anomaly-text">⚠ {train.anomaly_types?.map((type) => localize(type)).join(", ")}</div>}
    </button>
  );

  return (
    <aside className="sidebar">
      <div className="tabs" role="tablist" aria-label={t("navigationTabs")}>
        {tabDefinitions.map(({ id, label, icon: Icon }, index) => (
          <button
            key={id} id={`rail-tab-${id}`} role="tab" aria-selected={p.tab === id} aria-controls={`rail-panel-${id}`}
            tabIndex={p.tab === id ? 0 : -1} className={`tab-btn${p.tab === id ? " active" : ""}`}
            onClick={() => p.setTab(id)} onKeyDown={(event) => handleTabKeyDown(event, index)}
          >
            <Icon size={13} /> {t(label)}{id === "alerts" && p.alerts.some((a) => a.status === "active") ? " ●" : ""}
          </button>
        ))}
      </div>

      <div className="side-tools">
        <label className="sr-only" htmlFor="train-search">{t("searchLabel")}</label>
        <input id="train-search" className="search-input" placeholder={t("searchPlaceholder")}
          aria-keyshortcuts="/" value={p.search} onChange={(e) => p.setSearch(e.target.value)}
          onFocus={p.onSearchFocus} onBlur={p.onSearchBlur} />
        <div className="filter-row">
          <button className="small-btn" onClick={saveSearch} disabled={!p.search.trim()}>{t("saveSearch")}</button>
          <button className="small-btn" onClick={clearFilters}>{t("clearFilters")}</button>
        </div>
        <div className="saved-searches" role="group" aria-label={t("savedSearches")}>
          {savedSearches.map((value) => <button key={value} className="small-btn" onClick={() => p.setSearch(value)}>{value}</button>)}
        </div>
        <div className="filter-row">
          <select className="select-input" aria-label={t("statusFilterLabel")} value={p.statusFilter} onChange={(e) => p.setStatusFilter(e.target.value)}>
            <option value="">{t("allStatuses")}</option>
            <option value="running">{t("running")}</option>
            <option value="delayed">{t("delayed")}</option>
          </select>
          <select className="select-input" aria-label={t("zoneFilterLabel")} value={p.zoneFilter} onChange={(e) => p.setZoneFilter(e.target.value)}>
            <option value="">{t("allZones")}</option>
            {p.zones.map((z) => <option key={z} value={z}>{z}</option>)}
          </select>
        </div>
        {p.tab === "stations" && (
          <select className="select-input" aria-label={t("divisionFilterLabel")} value={p.divisionFilter}
            onChange={(e) => p.setDivisionFilter(e.target.value)}>
            <option value="">{t("allDivisions")}</option>
            {p.divisions.map((d) => <option key={d} value={d}>{d}</option>)}
          </select>
        )}
        {hasActiveFilters && (
          <div className="active-filters" aria-label={t("activeFilters")}>
            {p.search.trim() && <FilterChip label={`${t("searchLabel")}: ${p.search.trim()}`}
              ariaLabel={t("removeFilter", { filter: t("searchLabel") })} onClear={() => p.setSearch("")} />}
            {p.statusFilter && <FilterChip label={`${t("alertStatus")}: ${localize(p.statusFilter)}`}
              ariaLabel={t("removeFilter", { filter: t("alertStatus") })} onClear={() => p.setStatusFilter("")} />}
            {p.zoneFilter && <FilterChip label={`${t("zone")}: ${p.zoneFilter}`}
              ariaLabel={t("removeFilter", { filter: t("zone") })} onClear={() => p.setZoneFilter("")} />}
            {p.divisionFilter && <FilterChip label={`${t("division")}: ${p.divisionFilter}`}
              ariaLabel={t("removeFilter", { filter: t("division") })} onClear={() => p.setDivisionFilter("")} />}
          </div>
        )}
        {p.tab === "trains" && <p className="muted keyboard-hint">{t("keyboardHint")}</p>}
      </div>

      <>
      <div
        ref={listRef} className="side-list" id={`rail-panel-${p.tab}`} role="tabpanel" aria-labelledby={`rail-tab-${p.tab}`} aria-busy={p.loading}
      >
        <div className="sr-only" aria-live="polite" aria-atomic="true">
          {p.tab === "trains" ? t("trainResultCount", { count: trains.length }) :
            p.tab === "stations" ? t("stationResultCount", { count: stations.length }) : ""}
        </div>
        {p.loading && ((p.tab === "trains" && trains.length === 0) || (p.tab === "stations" && stations.length === 0) || (p.tab === "alerts" && p.alerts.length === 0) || (p.tab === "analytics" && !p.analytics)) && (
          <p className="muted loading-state" role="status">{t("loading")}</p>
        )}
        {p.tab === "trains" && (
          <>
            <p className="muted">
              {t(p.liveMode ? "liveTrainListSummary" : "trainListSummary", { count: trains.length })}
            </p>
            {trains.length > VIRTUALIZE_THRESHOLD ? (
              <Virtuoso
                ref={virtuosoRef}
                data={trains}
                computeItemKey={(_, train) => train.train_number}
                itemContent={(index, train) => renderTrain(train, index)}
                increaseViewportBy={100}
                initialItemCount={20}
                className="virtualized-train-list"
                style={{ height: 420 }}
              />
            ) : trains.map((train, index) => renderTrain(train, index))}
            {trains.length === 0 && !p.loading && (
              <div className="empty-state">
                <p className="muted">{hasActiveFilters ? t("noTrains") : t("noTrainsBackend")}</p>
                {hasActiveFilters && <button type="button" className="small-btn" onClick={clearFilters}>{t("clearFilters")}</button>}
              </div>
            )}
          </>
        )}

        {p.tab === "stations" && (
          <>
            <p className="muted">{t("stationListSummary", { count: stations.length.toLocaleString() })}
              {stations.length > shownStations.length && ` · ${t("showingFirst", { shown: shownStations.length })}`}</p>
            {shownStations.map((station) => (
              <button key={station.code} type="button" aria-pressed={p.selectedStation === station.code}
                className={`list-item${p.selectedStation === station.code ? " selected" : ""}`}
                onClick={() => p.onSelectStation(station.code)}>
                <div className="tt"><span>{station.code} · {station.name}</span>
                  <span className="pill blue" aria-label={t("trainsServed", { count: station.trains_served })}>{station.trains_served}</span></div>
                <div className="tm">{t("stationListMeta", { zone: station.zone_name || station.zone, division: station.division, suffix: t("divisionSuffix") })}</div>
              </button>
            ))}
            {stations.length === 0 && !p.loading && (
              <div className="empty-state">
                <p className="muted">{t("noStations")}</p>
                {hasActiveFilters && <button type="button" className="small-btn" onClick={clearFilters}>{t("clearFilters")}</button>}
              </div>
            )}
          </>
        )}

        {p.tab === "alerts" && (
          <>
            {p.alerts.map((alert) => (
              <div key={alert.id} className={`alert-card ${alert.severity}${alert.status === "resolved" ? " resolved" : ""}`}>
                <div className="tt alert-card-heading">
                  <b>{alert.title}</b>
                  <span className={`pill ${alert.status === "active" ? "amber" : "grey"}`}>{localize(alert.status)}</span>
                </div>
                <div className="tm muted">{localize(alert.reference_type)} {alert.reference_id} · {localize(alert.alert_type)} · {localizeSeverity(alert.severity)}</div>
                {alert.description && <div className="alert-description">{alert.description}</div>}
                {alert.status === "active" && (
                  <button type="button" className="small-btn alert-resolve" aria-label={t("resolveAlert")}
                    onClick={() => p.onResolveAlert(alert.id)}>{t("resolve")}</button>
                )}
              </div>
            ))}
            {p.alerts.length === 0 && !p.loading && <p className="muted">{t("noAlerts")}</p>}
          </>
        )}

        {p.tab === "analytics" && p.analytics && (
          <div className="analytics-panel">
            <BarList title={t("delayDistribution")} rows={p.analytics.delay_distribution.map((d) => ({ label: d.label, value: d.count }))} orange />
            <BarList title={t("trainsByZone")} rows={p.analytics.zone_distribution.map((d) => ({ label: d.zone, value: d.trains }))} />
            <BarList title={t("trainsByCategory")} rows={p.analytics.category_distribution.map((d) => ({ label: d.category, value: d.trains }))} />
            <BarList title={t("busiestStations")} rows={p.analytics.station_traffic.map((d) => ({ label: d.code, value: d.trains }))} />
            <BarList title={t("dataFreshnessChart")} rows={Object.entries(p.analytics.data_freshness).map(([k, v]) => ({ label: localize(k), value: v }))} />
            {Boolean(p.analytics.corridors?.length) && (
              <BarList title={t("mostDelayedCorridors")} rows={(p.analytics.corridors ?? []).map((c) => ({
                label: `${c.origin}→${c.destination}`, value: c.average_delay_minutes,
              }))} orange />
            )}
            {Boolean(p.analytics.bottleneck_stations?.length) && (
              <BarList title={t("delayBottlenecks")} rows={(p.analytics.bottleneck_stations ?? []).map((s) => ({
                label: s.code, value: s.delayed_trains,
              }))} orange />
            )}
            {Boolean(p.analytics.delay_heatmap?.length) && (
              <BarList title={t("zoneDelayHeat")} rows={(p.analytics.delay_heatmap ?? []).map((z) => ({
                label: z.zone, value: z.average_delay_minutes,
              }))} orange />
            )}
            <p className="muted">{t("punctualitySummary", {
              onTime: p.analytics.punctuality.on_time_pct ?? "—",
              average: p.analytics.punctuality.average_delay_minutes ?? "—",
              maximum: p.analytics.punctuality.max_delay_minutes ?? "—",
            })}</p>
            {p.analytics.analytics_basis && <p className="muted">{localize(p.analytics.analytics_basis)}</p>}
          </div>
        )}
        {p.tab === "analytics" && !p.analytics && !p.loading && <p className="muted">{t("noData")}</p>}
      </div>
      {tabDefinitions.filter(({ id }) => id !== p.tab).map(({ id }) => (
        <div key={id} id={`rail-panel-${id}`} role="tabpanel" aria-labelledby={`rail-tab-${id}`} hidden />
      ))}
      </>
    </aside>
  );
}
