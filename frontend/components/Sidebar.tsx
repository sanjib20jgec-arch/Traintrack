"use client";
import type { Analytics, RailAlert, StationListItem, TrainListItem } from "../lib/types";
import { BarList } from "./Charts";
import { AlertIcon, ChartIcon, PinIcon, TrainIcon } from "./Icons";

export type Tab = "trains" | "stations" | "alerts" | "analytics";

interface Props {
  tab: Tab; setTab: (t: Tab) => void;
  trains: TrainListItem[]; stations: StationListItem[];
  alerts: RailAlert[]; analytics: Analytics | null;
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
  const q = p.filterQuery.trim().toLowerCase();
  const trains = p.trains.filter((t) =>
    (!q || t.train_number.includes(q) || t.train_name.toLowerCase().includes(q) ||
      t.origin.toLowerCase().includes(q) || t.destination.toLowerCase().includes(q)) &&
    (!p.statusFilter || t.status === p.statusFilter) &&
    (!p.zoneFilter || t.zone === p.zoneFilter));
  const stations = p.stations.filter((s) =>
    (!q || s.code.toLowerCase().includes(q) || s.name.toLowerCase().includes(q)) &&
    (!p.zoneFilter || s.zone === p.zoneFilter) &&
    (!p.divisionFilter || s.division === p.divisionFilter));
  // The full network has ~9.7k stations; cap DOM rows and prompt to refine.
  const shownStations = stations.slice(0, 300);

  return (
    <aside className="sidebar">
      <div className="tabs">
        <button className={`tab-btn${p.tab === "trains" ? " active" : ""}`} onClick={() => p.setTab("trains")}>
          <TrainIcon size={13} /> Trains
        </button>
        <button className={`tab-btn${p.tab === "stations" ? " active" : ""}`} onClick={() => p.setTab("stations")}>
          <PinIcon size={13} /> Stations
        </button>
        <button className={`tab-btn${p.tab === "alerts" ? " active" : ""}`} onClick={() => p.setTab("alerts")}>
          <AlertIcon size={13} /> Alerts{p.alerts.some((a) => a.status === "active") ? " ●" : ""}
        </button>
        <button className={`tab-btn${p.tab === "analytics" ? " active" : ""}`} onClick={() => p.setTab("analytics")}>
          <ChartIcon size={13} /> Stats
        </button>
      </div>

      <div className="side-tools">
        <input className="search-input" placeholder="Search train no/name or station…"
          value={p.search} onChange={(e) => p.setSearch(e.target.value)} />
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
            <p className="muted">{trains.length} trains (DEMO simulator positions)</p>
            {trains.map((t) => (
              <button key={t.train_number}
                className={`list-item${p.selectedTrain === t.train_number ? " selected" : ""}`}
                onClick={() => p.onSelectTrain(t.train_number)}>
                <div className="tt">
                  <span>{t.train_number} · {t.train_name}</span>
                  <span className={`pill ${t.delay_minutes >= 30 ? "red" : "green"}`}>
                    {t.delay_minutes >= 30 ? `+${t.delay_minutes}m` : "on time"}
                  </span>
                </div>
                <div className="tm">{t.origin} → {t.destination} · {t.zone} · {t.category}</div>
                <div className="tm">{Math.round(t.speed_kmh)} km/h · {Math.round(t.route_progress * 100)}% · {t.data_freshness}</div>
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
            <p className="muted">On-time (≤15m): {p.analytics.punctuality.on_time_pct}% · Avg delay: {p.analytics.punctuality.average_delay_minutes}m · Max: {p.analytics.punctuality.max_delay_minutes}m</p>
          </div>
        )}
      </div>
    </aside>
  );
}
