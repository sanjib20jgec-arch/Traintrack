"use client";
import { useEffect, useRef, useState } from "react";
import { api } from "../lib/api";
import type { HistoricalSession, LatLng, Overview, StationDetail, TrainDetail, WeatherResponse } from "../lib/types";

function WeatherBox({ stationCode }: { stationCode: string }) {
  const [wx, setWx] = useState<WeatherResponse | null>(null);
  const [err, setErr] = useState("");
  useEffect(() => {
    let alive = true;
    setWx(null); setErr("");
    api.weather(stationCode)
      .then((w) => { if (alive) setWx(w); })
      .catch(() => { if (alive) setErr("Weather service unavailable (provider disabled or unreachable)."); });
    return () => { alive = false; };
  }, [stationCode]);
  return (
    <div>
      <h3>Weather</h3>
      {err && <p className="muted">{err}</p>}
      {!wx && !err && <p className="muted">Loading weather…</p>}
      {wx?.status === "unconfigured" && (
        <p className="muted">Weather layer not configured on the backend
          (<code>BR3D_WEATHER_ENABLED=true</code> to enable via Open-Meteo).
          No data shown rather than fabricated data.</p>
      )}
      {wx?.status === "ok" && (
        <div className="kv-grid">
          <div className="kv"><div className="k">Temperature</div><div className="v">{wx.temperature_c ?? "—"}°C</div></div>
          <div className="kv"><div className="k">Wind</div><div className="v">{wx.wind_kmh ?? "—"} km/h</div></div>
          <div className="kv"><div className="k">Weather code</div><div className="v">{wx.weather_code ?? "—"}</div></div>
          <div className="kv"><div className="k">Observed</div><div className="v" style={{ fontSize: 12 }}>{wx.observed_at ?? "—"}</div></div>
        </div>
      )}
      {wx && <p className="muted">Provider: {wx.provider}</p>}
    </div>
  );
}

function Speedometer({ speed }: { speed: number }) {
  const clamped = Math.max(0, Math.min(160, speed));
  const angle = -120 + (clamped / 160) * 240;
  const cx = 80, cy = 72, r = 58;
  const pt = (deg: number) => {
    const rad = ((deg - 90) * Math.PI) / 180;
    return [cx + r * Math.cos(rad), cy + r * Math.sin(rad)];
  };
  const [x1, y1] = pt(-120), [x2, y2] = pt(clamped / 160 * 240 - 120);
  void angle;
  return (
    <div className="gauge-wrap">
      <svg width="160" height="104" viewBox="0 0 160 104" aria-label={`Speed ${Math.round(speed)} km/h`}>
        <path d={`M ${pt(-120)[0]} ${pt(-120)[1]} A ${r} ${r} 0 1 1 ${pt(120)[0]} ${pt(120)[1]}`} fill="none" stroke="#1e3a5f" strokeWidth="9" strokeLinecap="round" />
        <path d={`M ${x1} ${y1} A ${r} ${r} 0 ${clamped > 80 ? 1 : 0} 1 ${x2} ${y2}`} fill="none" stroke="#fb923c" strokeWidth="9" strokeLinecap="round" />
        <text x="80" y="66" textAnchor="middle" fill="#e2e8f0" fontSize="24" fontWeight="800">{Math.round(speed)}</text>
        <text x="80" y="84" textAnchor="middle" fill="#8aa3b8" fontSize="11">km/h</text>
      </svg>
    </div>
  );
}

interface Props {
  train: TrainDetail | null;
  station: StationDetail | null;
  overview: Overview | null;
  autoPlayReplay?: boolean;
  onClose: () => void;
  onSelectStation: (c: string) => void;
  onReplay: (pos: (LatLng & { train_number: string }) | null) => void;
  onRaisedAlert: () => void;
}

export default function DetailPanel(p: Props) {
  const [session, setSession] = useState<HistoricalSession | null>(null);
  const [idx, setIdx] = useState(0);
  const [playing, setPlaying] = useState(false);
  const [alertMsg, setAlertMsg] = useState("");
  const playRef = useRef<ReturnType<typeof setInterval> | null>(null);

  const trainNo = p.train?.train_number ?? null;
  useEffect(() => {
    setSession(null); setIdx(0); setPlaying(false); setAlertMsg("");
    p.onReplay(null);
    if (!trainNo) return;
    let alive = true;
    api.historical(trainNo, 30).then((s) => {
      if (!alive) return;
      setSession(s);
      if (p.autoPlayReplay && s.points.length >= 2) {
        setIdx(0);
        setPlaying(true);
      } else {
        setIdx(Math.max(0, s.points.length - 1));
      }
    }).catch(() => {});
    return () => { alive = false; };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [trainNo]);

  useEffect(() => {
    if (playRef.current) clearInterval(playRef.current);
    if (!playing || !session || session.points.length < 2) return;
    playRef.current = setInterval(() => {
      setIdx((i) => (i + 1 >= session.points.length ? 0 : i + 1));
    }, 450);
    return () => { if (playRef.current) clearInterval(playRef.current); };
  }, [playing, session]);

  useEffect(() => {
    if (!p.train || !session || !session.points.length) return;
    const pt = session.points[Math.min(idx, session.points.length - 1)];
    if (pt) p.onReplay({ train_number: p.train.train_number, lat: pt.lat, lng: pt.lng });
  }, [idx, session, p.train]); // eslint-disable-line react-hooks/exhaustive-deps

  const raiseAlert = async () => {
    if (!p.train) return;
    try {
      await api.createAlert({
        reference_type: "train", reference_id: p.train.train_number,
        alert_type: "delay", severity: p.train.delay_minutes >= 30 ? "high" : "medium",
        title: `${p.train.train_name} delayed by ${Math.max(0, p.train.delay_minutes)} min`,
        description: "Raised from dashboard (DEMO).",
      });
      setAlertMsg("Alert raised (see Alerts tab).");
      p.onRaisedAlert();
    } catch {
      setAlertMsg("Could not raise alert — backend unavailable?");
    }
  };

  if (p.station) {
    const s = p.station;
    const col = (title: string, rows: StationDetail["arriving_trains"]) => (
      <div>
        <h3>{title}</h3>
        {rows.length === 0 && <p className="muted">None in the seeded set.</p>}
        <div className="table-like">
          {rows.map((e) => (
            <div className="row" key={e.train_number}>
              <span><b>{e.train_number}</b> {e.train_name}<br />
                <span className="muted">{e.origin} → {e.destination} · {e.status}{e.eta_minutes != null ? ` · ETA ${e.eta_minutes}m` : ""}</span></span>
              <span style={{ textAlign: "right" }}>
                {title === "Arrivals" ? (e.estimated_arrival || "—") : (e.estimated_departure || "—")}
                <br /><span className={e.delay_minutes >= 30 ? "pill red" : "pill grey"}>+{e.delay_minutes}m</span>
              </span>
            </div>
          ))}
        </div>
      </div>
    );
    return (
      <aside className="detail-panel"><div className="detail-inner">
        <div style={{ display: "flex", justifyContent: "space-between", alignItems: "start" }}>
          <div><h2>{s.code} — {s.name}</h2>
            <div className="muted">{s.zone_name} · {s.division} division · {s.platform_count} platforms · {s.type}</div>
            <div className="muted">Direct link: <a href={`/station/${s.code}`}>/station/{s.code}</a></div></div>
          <button className="small-btn" onClick={p.onClose}>Close</button>
        </div>
        <WeatherBox stationCode={s.code} />
        {col("Arrivals", s.arriving_trains)}
        {col("Departures", s.departing_trains)}
      </div></aside>
    );
  }

  if (p.train) {
    const t = p.train;
    const pt = session?.points[Math.min(idx, Math.max(0, session.points.length - 1))];
    return (
      <aside className="detail-panel"><div className="detail-inner">
        <div style={{ display: "flex", justifyContent: "space-between", alignItems: "start" }}>
          <div><h2>{t.train_number} {t.train_name}</h2>
            <div className="muted">{t.origin} → {t.destination} · {t.zone} · {t.category} · route: {t.route_source}</div>
            <div className="muted">Direct link: <a href={`/train/${t.train_number}`}>/train/{t.train_number}</a> · <a href={`/historical?train=${t.train_number}`}>replay</a></div></div>
          <button className="small-btn" onClick={p.onClose}>Close</button>
        </div>

        <Speedometer speed={t.speed_kmh} />
        <div className="kv-grid">
          <div className="kv"><div className="k">Delay</div><div className="v" style={{ color: t.delay_minutes >= 30 ? "var(--red)" : undefined }}>
            {t.delay_minutes > 0 ? `+${t.delay_minutes}m` : t.delay_minutes === 0 ? "On time" : `${t.delay_minutes}m early`}</div></div>
          <div className="kv"><div className="k">Heading</div><div className="v">
            <span className="compass" style={{ transform: `rotate(${t.heading}deg)`, display: "inline-block" }}>↑</span> {Math.round(t.heading)}°</div></div>
          <div className="kv"><div className="k">Progress</div><div className="v">{Math.round(t.route_progress * 100)}%</div></div>
          <div className="kv"><div className="k">Freshness</div><div className="v">{t.data_freshness}</div></div>
        </div>
        <div>
          <div className="muted" style={{ marginBottom: 4 }}>{Math.round(t.progress_km)} / {Math.round(t.total_km)} km</div>
          <div className="progress-track"><div className="progress-fill" style={{ width: `${t.route_progress * 100}%` }} /></div>
        </div>
        <button className="action-btn" onClick={raiseAlert}>Raise delay alert</button>
        {alertMsg && <p className="muted">{alertMsg}</p>}

        <div>
          <h3>Historical replay (30 min · {session ? session.basis : "loading…"})</h3>
          {session?.basis === "unavailable" ? (
            <p className="muted">No recorded observations cover this timestamp. Choose a later time or enable the authorized feed; no position is fabricated.</p>
          ) : session && session.points.length > 0 ? (
            <>
              <input type="range" min={0} max={session.points.length - 1} value={idx}
                onChange={(e) => { setPlaying(false); setIdx(Number(e.target.value)); }} />
              <div style={{ display: "flex", gap: 8, alignItems: "center" }}>
                <button className="small-btn" onClick={() => setPlaying((v) => !v)}>{playing ? "Pause" : "Play"}</button>
                <span className="muted">{pt ? new Date(pt.timestamp).toLocaleTimeString() : ""}{pt ? ` · delay ${pt.delay_minutes ?? "—"}m` : ""}</span>
              </div>
              <p className="muted">Scrubbing moves this train&apos;s marker on the globe.</p>
              {session.basis === "recorded" && session.complete === false && (
                <p className="muted">Only {session.recorded_count ?? session.points.length} recorded point(s) are available; no missing history was invented.</p>
              )}
            </>
          ) : <p className="muted">Loading replay points…</p>}
        </div>

        <div>
          <h3>Journey stops</h3>
          {t.stops.map((s) => (
            <div key={s.sequence} className={`stop-row ${s.status}`}>
              <span className="stop-dot" />
              <button onClick={() => p.onSelectStation(s.station_code)}
                style={{ background: "none", border: 0, color: "inherit", textAlign: "left", padding: 0, flex: 1 }}>
                <b>{s.station_code}</b> {s.station_name}
                <div className="muted">#{s.sequence} · {Math.round(s.distance_km)} km · sched {s.scheduled_arrival || s.scheduled_departure || "—"}
                  {s.estimated_arrival ? ` · est ${s.estimated_arrival}` : ""}
                  {s.eta_minutes != null && s.status !== "completed" ? ` · ETA ${s.eta_minutes}m` : ""}
                  {s.predicted_eta_minutes != null && s.status !== "completed" ? ` · predicted ${s.predicted_eta_minutes}m (${s.eta_confidence ?? "estimate"})` : ""}</div>
              </button>
              <span className="pill grey">{s.status}</span>
            </div>
          ))}
        </div>
      </div></aside>
    );
  }

  const ov = p.overview;
  return (
    <aside className="detail-panel"><div className="detail-inner">
      <h2>National overview</h2>
      <p className="muted">Select a train or station to inspect it. Orange markers on the globe are DEMO-simulated positions along schematic routes (straight lines between stops until OSM geometry is imported).</p>
      {ov ? (
        <>
          <div className="kv-grid">
            <div className="kv"><div className="k">Trains tracked</div><div className="v">{ov.total_trains}</div></div>
            <div className="kv"><div className="k">Running / delayed</div><div className="v">{ov.running_trains} / {ov.delayed_trains}</div></div>
            <div className="kv"><div className="k">On-time (≤15m)</div><div className="v">{ov.on_time_pct}%</div></div>
            <div className="kv"><div className="k">Avg delay</div><div className="v">{ov.average_delay_minutes}m</div></div>
            <div className="kv"><div className="k">Stations</div><div className="v">{ov.total_stations}</div></div>
            <div className="kv"><div className="k">Zones / divisions</div><div className="v">{ov.total_zones} / {ov.total_divisions}</div></div>
          </div>
          <h3>Zone breakdown</h3>
          <div className="table-like">
            {ov.zone_breakdown.map((z) => (
              <div className="row" key={z.code}><span><b>{z.code}</b> · {z.trains} trains</span>
                <span className="muted">avg +{z.avg_delay_minutes}m</span></div>
            ))}
          </div>
        </>
      ) : <p className="muted">Waiting for backend… start it on port 8000 (see README).</p>}
    </div></aside>
  );
}
