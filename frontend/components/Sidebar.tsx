"use client";
import { useEffect, useState } from "react";
import type { Analytics, RailAlert, StationListItem, TrainListItem } from "../lib/types";
import { fuzzyMatch } from "../lib/search";
import { BarList } from "./Charts";
import { useI18n } from "./I18nProvider";
import { AlertIcon, ChartIcon, PinIcon, TrainIcon } from "./Icons";

export type Tab = "trains" | "stations" | "alerts" | "analytics";

interface Props {
  tab: Tab; setTab: (t: Tab) => void;
  trains: TrainListItem[]; stations: StationListItem[];
  alerts: RailAlert[]; analytics: Analytics | null;
  streamStale: boolean;
  search: string; setSearch: (s: string) => void;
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

export default function Sidebar(p: Props) {
  const { t } = useI18n();
  const [savedSearches, setSavedSearches] = useState<string[]>([]);
  useEffect(() => {
    try {
      const saved = JSON.parse(localStorage.getItem("br3d-saved-searches") || "[]") as unknown;
      if (Array.isArray(saved)) setSavedSearches(saved.filter((item): item is string => typeof item === "string").slice(0, 10));
    } catch { /* ignore malformed local state */ }
  }, []);
  const q = p.filterQuery.trim();
  const trains = p.trains.filter((t) =>
    fuzzyMatch(q, `${t.train_number} ${t.train_name} ${t.origin} ${t.destination}`) &&
    (!p.statusFilter || t.status === p.statusFilter) &&
    (!p.zoneFilter || t.zone === p.zoneFilter));
  const stations = p.stations.filter((s) =>
    fuzzyMatch(q, `${s.code} ${s.name}`) &&
    (!p.zoneFilter || s.zone === p.zoneFilter) &&
    (!p.divisionFilter || s.division === p.divisionFilter));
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

  return (
    <aside className="sidebar">
      <div className="tabs" role="tablist" aria-label={t("analytics")}>
        <button role="tab" aria-selected={p.tab === "trains"} className={`tab-btn${p.tab === "trains" ? " active" : ""}`} onClick={() => p.setTab("trains")}>
          <TrainIcon size={13} /> {t("trains")}
        </button>
        <button role="tab" aria-selected={p.tab === "stations"} className={`tab-btn${p.tab === "stations" ? " active" : ""}`} onClick={() => p.setTab("stations")}>
          <PinIcon size={13} /> {t("stations")}
        </button>
        <button role="tab" aria-selected={p.tab === "alerts"} className={`tab-btn${p.tab === "alerts" ? " active" : ""}`} onClick={() => p.setTab("alerts")}>
          <AlertIcon size={13} /> {t("alerts")}{p.alerts.some((a) => a.status === "active") ? " ●" : ""}
        </button>
        <button role="tab" aria-selected={p.tab === "analytics"} className={`tab-btn${p.tab === "analytics" ? " active" : ""}`} onClick={() => p.setTab("analytics")}>
          <ChartIcon size={13} /> {t("analytics")}
        </button>
      </div>

      <div className="side-tools">
        <label className="sr-only" htmlFor="train-search">Search train number, name, or station</label>
        <input id="train-search" className="search-input" placeholder="Search train no/name or station…"
          value={p.search} onChange={(e) => p.setSearch(e.target.value)} />
        <div className="filter-row">
          <button className="small-btn" onClick={saveSearch} disabled={!p.search.trim()}>{t("saveSearch")}</button>
          <button className="small-btn" onClick={clearFilters}>{t("clearFilters")}</button>
        </div>
        <div className="saved-searches" aria-label={t("savedSearches")}>
          {savedSearches.map((value) => <button key={value} className="small-btn" onClick={() => p.setSearch(value)}>{value}</button>)}
        </div>
        <div className="filter-row">
          <select className="select-input" value={p.statusFilter} onChange={(e) => p.setStatusFilter(e.target.value)}>
            <option value="">All statuses</option>
            <option value="running">Running</option>
            <option value="delayed">Delayed (30m+)</option>
          </select>
          <select className="select-input" value={p.zoneFilter} onChange={(e) => p.setZoneFilter(e.target.value)}>
            <option value="">All zones</option>
            {p.zones.map((z) => <option key={z} value={z}>{z}</option>)}
          </select>
        </div>
        {p.tab === "stations" && (
          <select className="select-input" value={p.divisionFilter}
            onChange={(e) => p.setDivisionFilter(e.target.value)}>
            <option value="">All divisions</option>
            {p.divisions.map((d) => <option key={d} value={d}>{d}</option>)}
          </select>
        )}
      </div>

      <div className="side-list">
        {p.tab === "trains" && (
          <>
            <p className="muted" aria-live="polite">{trains.length} {t("trains")} · DEMO simulator positions</p>
            {trains.map((t) => (
              <button key={t.train_number}
                className={`list-item${p.selectedTrain === t.train_number ? " selected" : ""}`}
                onClick={() => p.onSelectTrain(t.train_number)}>
                <div className="tt">
                  <span>{t.train_number} · {t.train_name}</span>
                  <span className={`pill ${t.delay_minutes >= 30 ? "red" : "green"}`}>
                    {t.delay_minutes >= 30 ? `+${t.delay_minutes}m` : "on time"}
                  </span>
                  {(p.streamStale || t.data_freshness === "stale") && <span className="pill red">stale</span>}
                </div>
                <div className="tm">{t.origin} → {t.destination} · {t.zone} · {t.category}</div>
                <div className="tm">{Math.round(t.speed_kmh)} km/h · {Math.round(t.route_progress * 100)}% · {t.data_freshness}</div>
                {Boolean(t.anomaly_types?.length) && <div className="tm anomaly-text">⚠ {t.anomaly_types?.join(", ")}</div>}
              </button>
            ))}
            {trains.length === 0 && <p className="muted">No trains match. Is the backend running on :8000?</p>}
          </>
        )}

        {p.tab === "stations" && (
          <>
            <p className="muted">{stations.length.toLocaleString()} stations
              {stations.length > shownStations.length && ` · showing first ${shownStations.length} — refine search or filters`}</p>
            {shownStations.map((s) => (
              <button key={s.code}
                className={`list-item${p.selectedStation === s.code ? " selected" : ""}`}
                onClick={() => p.onSelectStation(s.code)}>
                <div className="tt"><span>{s.code} · {s.name}</span>
                  <span className="pill blue">{s.trains_served}</span></div>
                <div className="tm">{s.zone_name} · {s.division} division</div>
              </button>
            ))}
          </>
        )}

        {p.tab === "alerts" && (
          <>
            {p.alerts.map((a) => (
              <div key={a.id} className={`alert-card ${a.severity}${a.status === "resolved" ? " resolved" : ""}`}>
                <div className="tt" style={{ display: "flex", justifyContent: "space-between", gap: 8 }}>
                  <b>{a.title}</b>
                  <span className={`pill ${a.status === "active" ? "amber" : "grey"}`}>{a.status}</span>
                </div>
                <div className="tm muted">{a.reference_type} {a.reference_id} · {a.alert_type} · {a.severity}</div>
                {a.description && <div style={{ marginTop: 4 }}>{a.description}</div>}
                {a.status === "active" && (
                  <button className="small-btn" style={{ marginTop: 6 }}
                    onClick={() => p.onResolveAlert(a.id)}>Resolve</button>
                )}
              </div>
            ))}
            {p.alerts.length === 0 && <p className="muted">No alerts.</p>}
          </>
        )}

        {p.tab === "analytics" && p.analytics && (
          <div style={{ padding: "2px 4px" }}>
            <BarList title="Delay distribution"
              rows={p.analytics.delay_distribution.map((d) => ({ label: d.label, value: d.count }))} orange />
            <BarList title="Trains by zone"
              rows={p.analytics.zone_distribution.map((d) => ({ label: d.zone, value: d.trains }))} />
            <BarList title="Trains by category"
              rows={p.analytics.category_distribution.map((d) => ({ label: d.category, value: d.trains }))} />
            <BarList title="Busiest stations (trains served)"
              rows={p.analytics.station_traffic.map((d) => ({ label: d.code, value: d.trains }))} />
            <BarList title="Data freshness"
              rows={Object.entries(p.analytics.data_freshness).map(([k, v]) => ({ label: k, value: v }))} />
            {Boolean(p.analytics.corridors?.length) && (
              <BarList title="Most-delayed corridors"
                rows={(p.analytics.corridors ?? []).map((c) => ({
                  label: `${c.origin}→${c.destination}`, value: c.average_delay_minutes,
                }))} orange />
            )}
            {Boolean(p.analytics.bottleneck_stations?.length) && (
              <BarList title="Delay bottlenecks (stations)"
                rows={(p.analytics.bottleneck_stations ?? []).map((s) => ({
                  label: s.code, value: s.delayed_trains,
                }))} orange />
            )}
            {Boolean(p.analytics.delay_heatmap?.length) && (
              <BarList title="Zone delay heat"
                rows={(p.analytics.delay_heatmap ?? []).map((z) => ({
                  label: z.zone, value: z.average_delay_minutes,
                }))} orange />
            )}
            <p className="muted">On-time (≤15m): {p.analytics.punctuality.on_time_pct}% · Avg delay: {p.analytics.punctuality.average_delay_minutes}m · Max: {p.analytics.punctuality.max_delay_minutes}m</p>
            {p.analytics.analytics_basis && <p className="muted">{p.analytics.analytics_basis}</p>}
          </div>
        )}
      </div>
    </aside>
  );
}
