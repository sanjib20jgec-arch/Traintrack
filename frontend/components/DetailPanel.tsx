"use client";
import { useEffect, useRef, useState } from "react";
import { api } from "../lib/api";
import type { DataContract, HistoricalSession, LatLng, Overview, StationDetail, StationTrainEntry, TrainDetail, WeatherResponse } from "../lib/types";
import { useReducedMotion } from "../hooks/useReducedMotion";
import DataSourcePanel from "./DataSourcePanel";
import { useI18n } from "./I18nProvider";

function WeatherBox({ stationCode }: { stationCode: string }) {
  const { t } = useI18n();
  const [wx, setWx] = useState<WeatherResponse | null>(null);
  const [error, setError] = useState(false);
  useEffect(() => {
    let alive = true;
    setWx(null); setError(false);
    api.weather(stationCode)
      .then((weather) => { if (alive) setWx(weather); })
      .catch(() => { if (alive) setError(true); });
    return () => { alive = false; };
  }, [stationCode]);
  return (
    <section aria-labelledby={`weather-heading-${stationCode}`}>
      <h3 id={`weather-heading-${stationCode}`}>{t("weather")}</h3>
      {error && <p className="muted" role="status">{t("weatherUnavailable")}</p>}
      {!wx && !error && <p className="muted">{t("loadingWeather")}</p>}
      {wx?.status === "unconfigured" && <p className="muted">{t("weatherUnconfigured")}</p>}
      {wx?.status === "ok" && (
        <div className="kv-grid">
          <div className="kv"><div className="k">{t("temperature")}</div><div className="v">{wx.temperature_c ?? "—"}°C</div></div>
          <div className="kv"><div className="k">{t("wind")}</div><div className="v">{wx.wind_kmh ?? "—"} km/h</div></div>
          <div className="kv"><div className="k">{t("weatherCode")}</div><div className="v">{wx.weather_code ?? "—"}</div></div>
          <div className="kv"><div className="k">{t("observed")}</div><div className="v weather-observed">{wx.observed_at ?? "—"}</div></div>
        </div>
      )}
      {wx && <p className="muted">{t("provider")}: {wx.provider}</p>}
    </section>
  );
}

function Speedometer({ speed }: { speed: number | null }) {
  const { t } = useI18n();
  const safeSpeed = speed ?? 0;
  const clamped = Math.max(0, Math.min(160, safeSpeed));
  const cx = 80, cy = 72, r = 58;
  const pt = (deg: number) => {
    const rad = ((deg - 90) * Math.PI) / 180;
    return [cx + r * Math.cos(rad), cy + r * Math.sin(rad)];
  };
  const [x1, y1] = pt(-120), [x2, y2] = pt(clamped / 160 * 240 - 120);
  return (
    <div className="gauge-wrap">
      <svg width="160" height="104" viewBox="0 0 160 104" role="img" aria-label={t("speedAria", { speed: speed === null ? t("unknown") : Math.round(speed) })}>
        <path d={`M ${pt(-120)[0]} ${pt(-120)[1]} A ${r} ${r} 0 1 1 ${pt(120)[0]} ${pt(120)[1]}`} fill="none" stroke="var(--input-bg)" strokeWidth="9" strokeLinecap="round" />
        {speed !== null && <path d={`M ${x1} ${y1} A ${r} ${r} 0 ${clamped > 80 ? 1 : 0} 1 ${x2} ${y2}`} fill="none" stroke="var(--orange)" strokeWidth="9" strokeLinecap="round" />}
        <text x="80" y="66" textAnchor="middle" fill="var(--text)" fontSize="24" fontWeight="800">{speed === null ? "—" : Math.round(speed)}</text>
        <text x="80" y="84" textAnchor="middle" fill="var(--muted)" fontSize="11">km/h</text>
      </svg>
    </div>
  );
}

interface Props {
  train: TrainDetail | null;
  station: StationDetail | null;
  overview: Overview | null;
  loading?: boolean;
  liveMode?: boolean;
  meta?: DataContract | null;
  metaError?: boolean;
  focusSignal?: number;
  onPlaybackChange?: (playing: boolean) => void;
  autoPlayReplay?: boolean;
  onClose: () => void;
  onSelectStation: (c: string) => void;
  onReplay: (pos: (LatLng & { train_number: string }) | null) => void;
  onRaisedAlert: () => void;
}

export default function DetailPanel(p: Props) {
  const { t, localize, language } = useI18n();
  const reducedMotion = useReducedMotion();
  const [session, setSession] = useState<HistoricalSession | null>(null);
  const [idx, setIdx] = useState(0);
  const [playing, setPlaying] = useState(false);
  const [alertMsg, setAlertMsg] = useState("");
  const playRef = useRef<ReturnType<typeof setInterval> | null>(null);
  const panelRef = useRef<HTMLElement>(null);
  const selectionKey = `${p.train?.train_number ?? ""}:${p.station?.code ?? ""}`;
  const hasSelection = Boolean(p.train || p.station);
  const onPlaybackChange = p.onPlaybackChange;
  const onReplay = p.onReplay;

  useEffect(() => {
    if (!p.focusSignal || !hasSelection) return;
    const panel = panelRef.current;
    if (!panel || typeof window === "undefined" || typeof window.matchMedia !== "function" ||
        !window.matchMedia("(max-width: 900px)").matches) return;
    panel.scrollIntoView?.({ behavior: reducedMotion ? "auto" : "smooth", block: "start" });
    panel.focus({ preventScroll: true });
  }, [p.focusSignal, hasSelection, selectionKey, reducedMotion]);

  useEffect(() => {
    onPlaybackChange?.(playing && !reducedMotion);
  }, [playing, reducedMotion, onPlaybackChange]);
  useEffect(() => () => { onPlaybackChange?.(false); }, [onPlaybackChange]);

  const trainNo = p.train?.train_number ?? null;
  useEffect(() => {
    setSession(null); setIdx(0); setPlaying(false); setAlertMsg("");
    p.onReplay(null);
    if (!trainNo) return;
    let alive = true;
    api.historical(trainNo, 30).then((history) => {
      if (!alive) return;
      setSession(history);
      if (p.autoPlayReplay && !reducedMotion && history.points.length >= 2) {
        setIdx(0);
        setPlaying(true);
      } else {
        setIdx(Math.max(0, history.points.length - 1));
      }
    }).catch(() => {});
    return () => { alive = false; };
    // The selected train is the reload boundary; motion preference is handled below.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [trainNo]);

  useEffect(() => {
    if (reducedMotion) setPlaying(false);
  }, [reducedMotion]);

  useEffect(() => {
    if (playRef.current) clearInterval(playRef.current);
    if (!playing || reducedMotion || !session || session.points.length < 2) return;
    playRef.current = setInterval(() => {
      setIdx((i) => (i + 1 >= session.points.length ? 0 : i + 1));
    }, 450);
    return () => { if (playRef.current) clearInterval(playRef.current); };
  }, [playing, session, reducedMotion]);

  useEffect(() => {
    if (!trainNo || !session || session.train_number !== trainNo || !session.points.length) return;
    const point = session.points[Math.min(idx, session.points.length - 1)];
    if (point) onReplay({ train_number: trainNo, lat: point.lat, lng: point.lng });
  }, [idx, session, trainNo, onReplay]);

  const raiseAlert = async () => {
    if (!p.train) return;
    const delay = p.train.delay_minutes;
    if (delay === null) {
      setAlertMsg("delayUnknown");
      return;
    }
    try {
      await api.createAlert({
        reference_type: "train", reference_id: p.train.train_number,
        alert_type: "delay", severity: delay >= 30 ? "high" : "medium",
        title: t("alertTitle", { train: p.train.train_name, delay: Math.max(0, delay) }),
        description: t("alertDescription"),
      });
      setAlertMsg("alertRaised");
      p.onRaisedAlert();
    } catch {
      setAlertMsg("alertRaiseError");
    }
  };

  if (p.station) {
    const station = p.station;
    const col = (titleKey: string, kind: "arrivals" | "departures", rows: StationTrainEntry[]) => (
      <section aria-labelledby={`station-${kind}-heading`}>
        <h3 id={`station-${kind}-heading`}>{t(titleKey)}</h3>
        {rows.length === 0 && <p className="muted">{t("noneSeeded")}</p>}
        <div className="table-like">
          {rows.map((entry) => (
            <div className="row" key={entry.train_number}>
              <span><b>{entry.train_number}</b> {entry.train_name}<br />
                <span className="muted">{entry.origin} → {entry.destination} · {localize(entry.status)}{entry.eta_minutes != null ? ` · ${t("eta", { value: entry.eta_minutes })}` : ""}</span></span>
              <span className="station-time">
                {kind === "arrivals" ? (entry.estimated_arrival || "—") : (entry.estimated_departure || "—")}
                <br /><span className={entry.delay_minutes !== null && entry.delay_minutes >= 30 ? "pill red" : "pill grey"}>
                  {entry.delay_minutes === null ? t("unknown") : t("delayValue", { value: entry.delay_minutes })}
                </span>
              </span>
            </div>
          ))}
        </div>
      </section>
    );
    return (
      <aside ref={panelRef} tabIndex={-1} className="detail-panel selection-open" aria-label={`${station.code} — ${station.name}`}>
        <div className="detail-inner">
          <div className="detail-heading-row">
            <div><h2 aria-live="polite">{station.code} — {station.name}</h2>
              <div className="muted">{t("stationMeta", { zone: station.zone_name, division: station.division, platforms: station.platform_count, type: station.type })}</div>
              <div className="muted">{t("directLink")}: <a href={`/station/${station.code}`}>/station/{station.code}</a></div></div>
            <button type="button" className="small-btn" onClick={p.onClose}>{t("close")}</button>
          </div>
          <DataSourcePanel meta={p.meta} error={p.metaError} />
          <WeatherBox stationCode={station.code} />
          {col("arrivals", "arrivals", station.arriving_trains)}
          {col("departures", "departures", station.departing_trains)}
        </div>
      </aside>
    );
  }

  if (p.train) {
    const train = p.train;
    const delay = train.delay_minutes;
    const heading = train.heading;
    const point = session?.points[Math.min(idx, Math.max(0, session.points.length - 1))];
    const locale = language === "en" ? "en-IN" : language;
    return (
      <aside ref={panelRef} tabIndex={-1} className="detail-panel selection-open" aria-label={`${train.train_number} ${train.train_name}`}>
        <div className="detail-inner">
          <div className="detail-heading-row">
            <div><h2 aria-live="polite">{train.train_number} {train.train_name}</h2>
              <div className="muted">{t("trainMeta", { origin: train.origin, destination: train.destination, zone: train.zone, category: train.category, source: localize(train.route_source) })}</div>
              <div className="muted">{t("directLink")}: <a href={`/train/${train.train_number}`}>/train/{train.train_number}</a> · <a href={`/historical?train=${train.train_number}`}>{t("replay")}</a></div></div>
            <button type="button" className="small-btn" onClick={p.onClose}>{t("close")}</button>
          </div>

          <DataSourcePanel meta={p.meta} error={p.metaError} />
          <Speedometer speed={train.speed_kmh} />
          <div className="kv-grid">
            <div className="kv"><div className="k">{t("delay")}</div><div className="v" style={{ color: delay !== null && delay >= 30 ? "var(--red)" : undefined }}>
              {delay === null ? t("unknown") : delay > 0 ? t("delayValue", { value: delay }) : delay === 0 ? t("onTime") : t("earlyValue", { value: Math.abs(delay) })}</div></div>
            <div className="kv"><div className="k">{t("heading")}</div><div className="v">
              {heading === null ? "—" : <><span className="compass" style={{ transform: `rotate(${heading}deg)` }} aria-hidden="true">↑</span> {Math.round(heading)}°</>}</div></div>
            <div className="kv"><div className="k">{t("progress")}</div><div className="v">{Math.round(train.route_progress * 100)}%</div></div>
            <div className="kv"><div className="k">{t("freshness")}</div><div className="v">{localize(train.data_freshness)}</div></div>
          </div>
          <div>
            <div className="muted" style={{ marginBottom: 4 }}>{Math.round(train.progress_km)} / {Math.round(train.total_km)} km</div>
            <div className="progress-track" role="progressbar" aria-label={t("progress")} aria-valuemin={0} aria-valuemax={100} aria-valuenow={Math.round(train.route_progress * 100)}><div className="progress-fill" style={{ width: `${train.route_progress * 100}%` }} /></div>
          </div>
          <button type="button" className="action-btn" onClick={raiseAlert}>{t("raiseAlert")}</button>
          {alertMsg && <p className="muted" role="status">{t(alertMsg)}</p>}

          <section aria-labelledby="historical-replay-heading">
            <h3 id="historical-replay-heading">{t("historicalReplay")} · {session ? localize(session.basis) : t("loading")}</h3>
            {session?.basis === "unavailable" ? (
              <p className="muted">{t("replayUnavailable")}</p>
            ) : session && session.points.length > 0 ? (
              <>
                <input type="range" min={0} max={session.points.length - 1} value={idx} aria-label={t("replayTimeline")}
                  onChange={(e) => { setPlaying(false); setIdx(Number(e.target.value)); }} />
                <div className="replay-controls">
                  <button type="button" className="small-btn" onClick={() => setPlaying((value) => !value)}>{playing ? t("pause") : t("play")}</button>
                  <span className="muted">{point ? t("replayPoint", { time: new Date(point.timestamp).toLocaleTimeString(locale), delay: point.delay_minutes ?? "—" }) : ""}</span>
                </div>
                <p className="muted">{t("replayScrubMap")}</p>
                {session.basis === "recorded" && session.complete === false && (
                  <p className="muted">{t("recordedPoints", { count: session.recorded_count ?? session.points.length })}</p>
                )}
              </>
            ) : <p className="muted">{t("loadingReplay")}</p>}
          </section>

          <section aria-labelledby="journey-stops-heading">
            <h3 id="journey-stops-heading">{t("journeyStops")}</h3>
            {train.stops.map((stop) => (
              <div key={stop.sequence} className={`stop-row ${stop.status}`}>
                <span className="stop-dot" aria-hidden="true" />
                <button type="button" onClick={() => p.onSelectStation(stop.station_code)} className="stop-button">
                  <b>{stop.station_code}</b> {stop.station_name}
                  <div className="muted">#{stop.sequence} · {Math.round(stop.distance_km)} km · {t("scheduled", { value: stop.scheduled_arrival || stop.scheduled_departure || "—" })}
                    {stop.estimated_arrival ? ` · ${t("estimated", { value: stop.estimated_arrival })}` : ""}
                    {stop.eta_minutes != null && stop.status !== "completed" ? ` · ${t("eta", { value: stop.eta_minutes })}` : ""}
                    {stop.predicted_eta_minutes != null && stop.status !== "completed" ? ` · ${t("predicted")} ${stop.predicted_eta_minutes}m (${localize(stop.eta_confidence ?? "unknown")})` : ""}</div>
                </button>
                <span className="pill grey">{localize(stop.status)}</span>
              </div>
            ))}
          </section>
        </div>
      </aside>
    );
  }

  const overview = p.overview;
  return (
    <aside className="detail-panel" aria-label={t("nationalOverview")}><div className="detail-inner">
      <h2>{t("nationalOverview")}</h2>
      <p className="muted">{t(p.liveMode ? "liveSelectPrompt" : "selectPrompt")}</p>
      <DataSourcePanel meta={p.meta} error={p.metaError} />
      {overview ? (
        <>
          <div className="kv-grid">
            <div className="kv"><div className="k">{t("trainsTracked")}</div><div className="v">{overview.total_trains}</div></div>
            <div className="kv"><div className="k">{t("runningDelayed")}</div><div className="v">{overview.running_trains} / {overview.delayed_trains}</div></div>
            <div className="kv"><div className="k">{t("onTime15")}</div><div className="v">{overview.on_time_pct === null ? "—" : `${overview.on_time_pct}%`}</div></div>
            <div className="kv"><div className="k">{t("avgDelay")}</div><div className="v">{overview.average_delay_minutes === null ? "—" : `${overview.average_delay_minutes}m`}</div></div>
            <div className="kv"><div className="k">{t("stations")}</div><div className="v">{overview.total_stations}</div></div>
            <div className="kv"><div className="k">{t("zonesDivisions")}</div><div className="v">{overview.total_zones} / {overview.total_divisions}</div></div>
          </div>
          <h3>{t("zoneBreakdown")}</h3>
          <div className="table-like">
            {overview.zone_breakdown.map((zone) => (
              <div className="row" key={zone.code}><span><b>{zone.code}</b> · {t("zoneTrainCount", { count: zone.trains })}</span>
                <span className="muted">{zone.avg_delay_minutes === null ? "—" : t("avgDelayValue", { value: zone.avg_delay_minutes })}</span></div>
            ))}
          </div>
        </>
      ) : p.loading ? <p className="muted" role="status">{t("loading")}</p> : <p className="muted">{t("waitingBackendStart")}</p>}
    </div></aside>
  );
}
