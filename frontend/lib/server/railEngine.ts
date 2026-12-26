import seedRaw from "./seed_snapshot.json";
import { getRules } from "./rules";

type SeedZone = { id: number; name: string; code: string };
type SeedDiv = { id: number; name: string; zone_id: number; code: string };
type SeedStation = {
  id: number; code: string; name: string; zone_id: number; division_id: number;
  latitude: number; longitude: number; platform_count: number; type: string;
};
type SeedTrain = {
  train_number: string; train_name: string; category: string;
  origin_station_code: string; destination_station_code: string;
  zone_code: string; avg_speed_kmh: number; status: string;
};
type SeedStop = {
  id: number; train_number: string; station_code: string; sequence: number;
  scheduled_arrival: string | null; scheduled_departure: string | null; distance_km: number;
  route_km?: number;
};
type SeedRoute = { train_number: string; geometry_json: string; source: string };

interface SeedSnapshot {
  zones: SeedZone[];
  divisions: SeedDiv[];
  stations: SeedStation[];
  trains: SeedTrain[];
  stops: SeedStop[];
  routes: SeedRoute[];
}

const seed = seedRaw as SeedSnapshot;

export interface LiveState {
  train_number: string;
  points: [number, number][]; // [lng, lat]
  cum: number[];
  total_km: number;
  progress_km: number;
  lat: number;
  lng: number;
  heading: number;
  speed_kmh: number;
  avg_speed_kmh: number;
  delay_minutes: number;
  last_updated: string;
  rngState: number;
  prevLat: number;
  prevLng: number;
  prevProgressKm: number;
  prevDelayMinutes: number;
  stalledTicks: number;
  dwellTicks: number;
  nearStop: boolean;
  anomalyTypes: string[];
}

export interface AlertRecord {
  id: number;
  reference_type: "train" | "station";
  reference_id: string;
  alert_type: string;
  severity: "low" | "medium" | "high" | "critical";
  title: string;
  description: string | null;
  status: "active" | "resolved";
  created_at: string;
  resolved_at: string | null;
}

interface ObsPoint {
  lat: number;
  lng: number;
  speed_kmh: number;
  heading: number;
  delay_minutes: number;
  timestamp: string;
  simRunId?: string;
}

function haversineKm(lat1: number, lng1: number, lat2: number, lng2: number): number {
  const R = 6371.0;
  const toRad = (d: number) => (d * Math.PI) / 180;
  const dLat = toRad(lat2 - lat1);
  const dLng = toRad(lng2 - lng1);
  const a =
    Math.sin(dLat / 2) ** 2 +
    Math.cos(toRad(lat1)) * Math.cos(toRad(lat2)) * Math.sin(dLng / 2) ** 2;
  return 2 * R * Math.asin(Math.min(1, Math.sqrt(a)));
}

function bearingDeg(lat1: number, lng1: number, lat2: number, lng2: number): number {
  const toRad = (d: number) => (d * Math.PI) / 180;
  const y = Math.sin(toRad(lng2 - lng1)) * Math.cos(toRad(lat2));
  const x =
    Math.cos(toRad(lat1)) * Math.sin(toRad(lat2)) -
    Math.sin(toRad(lat1)) * Math.cos(toRad(lat2)) * Math.cos(toRad(lng2 - lng1));
  return ((Math.atan2(y, x) * 180) / Math.PI + 360) % 360;
}

function cumulativeLengths(points: [number, number][]): number[] {
  const cum = [0];
  for (let i = 1; i < points.length; i++) {
    const [lng1, lat1] = points[i - 1];
    const [lng2, lat2] = points[i];
    cum.push(cum[i - 1] + haversineKm(lat1, lng1, lat2, lng2));
  }
  return cum;
}

function positionAt(
  points: [number, number][],
  cum: number[],
  distanceKm: number,
): { lat: number; lng: number; heading: number; progress: number } {
  if (!points.length) return { lat: 21.0, lng: 78.0, heading: 0, progress: 0 };
  const total = cum[cum.length - 1] || 0;
  if (total <= 0) return { lat: points[0][1], lng: points[0][0], heading: 0, progress: 0 };
  const d = Math.max(0, Math.min(total, distanceKm));
  let idx = 0;
  for (let i = 1; i < cum.length; i++) {
    if (cum[i] >= d) {
      idx = i - 1;
      break;
    }
    idx = i - 1;
  }
  const segLen = cum[idx + 1] - cum[idx];
  const frac = segLen > 0 ? (d - cum[idx]) / segLen : 0;
  const [lng1, lat1] = points[idx];
  const [lng2, lat2] = points[Math.min(idx + 1, points.length - 1)];
  return {
    lat: lat1 + (lat2 - lat1) * frac,
    lng: lng1 + (lng2 - lng1) * frac,
    heading: bearingDeg(lat1, lng1, lat2, lng2),
    progress: d / total,
  };
}

/** Arc distance along a [lng, lat] polyline, using the same local projection
 * as the backend geometry code. This keeps stop progress and ETA on one basis.
 */
function nearestArcKm(points: [number, number][], target: [number, number]): number {
  if (points.length < 2) return 0;
  const cum = cumulativeLengths(points);
  let bestDistance = Number.POSITIVE_INFINITY;
  let bestArc = 0;
  for (let i = 1; i < points.length; i += 1) {
    const a = points[i - 1];
    const b = points[i];
    const segmentLength = cum[i] - cum[i - 1];
    if (segmentLength <= 0) continue;
    const latScale = Math.cos((a[1] * Math.PI) / 180) || 1e-9;
    const ax = a[0] * latScale;
    const ay = a[1];
    const bx = b[0] * latScale;
    const by = b[1];
    const px = target[0] * latScale;
    const py = target[1];
    const dx = bx - ax;
    const dy = by - ay;
    const denominator = dx * dx + dy * dy;
    const t = denominator === 0 ? 0 : Math.max(0, Math.min(1,
      ((px - ax) * dx + (py - ay) * dy) / denominator));
    const projected: [number, number] = [ay + t * dy, (ax + t * dx) / latScale];
    const distance = haversineKm(target[1], target[0], projected[0], projected[1]);
    if (distance < bestDistance) {
      bestDistance = distance;
      bestArc = cum[i - 1] + t * segmentLength;
    }
  }
  return bestArc;
}

function distanceToPolyline(point: [number, number], points: [number, number][]): number {
  if (points.length === 0) return Number.POSITIVE_INFINITY;
  if (points.length === 1) return haversineKm(point[1], point[0], points[0][1], points[0][0]);
  let best = Number.POSITIVE_INFINITY;
  for (let i = 1; i < points.length; i += 1) {
    const a = points[i - 1];
    const b = points[i];
    const latScale = Math.cos((a[1] * Math.PI) / 180) || 1e-9;
    const ax = a[0] * latScale;
    const ay = a[1];
    const bx = b[0] * latScale;
    const by = b[1];
    const px = point[0] * latScale;
    const py = point[1];
    const dx = bx - ax;
    const dy = by - ay;
    const denominator = dx * dx + dy * dy;
    const t = denominator === 0 ? 0 : Math.max(0, Math.min(1,
      ((px - ax) * dx + (py - ay) * dy) / denominator));
    const projected: [number, number] = [ay + t * dy, (ax + t * dx) / latScale];
    best = Math.min(best, haversineKm(point[1], point[0], projected[0], projected[1]));
  }
  return best;
}

export function predictStop(
  lt: LiveState,
  targetRouteKm: number,
  downstreamIndex = 0,
  now = new Date(),
): Record<string, string | number | null> {
  const remaining = Math.max(0, targetRouteKm - lt.progress_km);
  if (remaining <= 0.01) {
    return {
      eta_minutes: 0,
      predicted_eta_minutes: 0,
      predicted_delay_minutes: Math.round(Math.max(0, lt.delay_minutes) * 10) / 10,
      predicted_arrival: now.toISOString(),
      eta_basis: "completed",
      eta_confidence: "high",
    };
  }
  const measuredSpeed = lt.speed_kmh;
  const speed = measuredSpeed > 0 ? measuredSpeed : Math.max(5, lt.avg_speed_kmh * 0.5);
  const travelMinutes = (remaining / speed) * 60;
  const propagation = Math.min(15, Math.max(0, Math.trunc(downstreamIndex)) * 2);
  const predictedMinutes = travelMinutes + propagation;
  return {
    eta_minutes: Math.round(travelMinutes),
    predicted_eta_minutes: Math.round(predictedMinutes),
    predicted_delay_minutes: Math.round(Math.max(0, lt.delay_minutes + propagation) * 10) / 10,
    predicted_arrival: new Date(now.getTime() + predictedMinutes * 60000).toISOString(),
    eta_basis: "remaining_route_km/current_speed+bounded_downstream_propagation",
    eta_confidence: measuredSpeed > 0 ? "medium" : "low",
  };
}

function convexHull(coords: [number, number][]): [number, number][] {
  if (coords.length < 3) return coords;
  const pts = [...coords].sort((a, b) => a[0] - b[0] || a[1] - b[1]);
  const cross = (o: [number, number], a: [number, number], b: [number, number]) =>
    (a[0] - o[0]) * (b[1] - o[1]) - (a[1] - o[1]) * (b[0] - o[0]);
  const lower: [number, number][] = [];
  for (const p of pts) {
    while (lower.length >= 2 && cross(lower[lower.length - 2], lower[lower.length - 1], p) <= 0)
      lower.pop();
    lower.push(p);
  }
  const upper: [number, number][] = [];
  for (let i = pts.length - 1; i >= 0; i--) {
    const p = pts[i];
    while (upper.length >= 2 && cross(upper[upper.length - 2], upper[upper.length - 1], p) <= 0)
      upper.pop();
    upper.push(p);
  }
  return lower.slice(0, -1).concat(upper.slice(0, -1));
}

export function shiftHhmm(hhmm: string | null, delayMinutes: number): string | null {
  if (!hhmm) return null;
  const m = /^(\d{2}):(\d{2})/.exec(hhmm);
  if (!m) return hhmm;
  const totalMin = parseInt(m[1], 10) * 60 + parseInt(m[2], 10) + Math.round(delayMinutes);
  const dayOffset = Math.floor(totalMin / 1440);
  const mod = ((totalMin % 1440) + 1440) % 1440;
  const hh = String(Math.floor(mod / 60)).padStart(2, "0");
  const mm = String(mod % 60).padStart(2, "0");
  if (dayOffset > 0) return `${hh}:${mm} (+${dayOffset}d)`;
  if (dayOffset < 0) return `${hh}:${mm} (${dayOffset}d)`;
  return `${hh}:${mm}`;
}

function nextRand(state: number): [number, number] {
  const s = (Math.imul(1664525, state) + 1013904223) >>> 0;
  return [s / 4294967296, s];
}

function gauss(state: number): [number, number] {
  const [u1, s1] = nextRand(state);
  const [u2, s2] = nextRand(s1);
  const z = Math.sqrt(-2.0 * Math.log(Math.max(1e-9, u1))) * Math.cos(2.0 * Math.PI * u2);
  return [z, s2];
}

class RailEngine {
  zonesById = new Map<number, SeedZone>();
  divsById = new Map<number, SeedDiv>();
  stationsByCode = new Map<string, SeedStation>();
  trainsByNum = new Map<string, SeedTrain>();
  stopsByTrain = new Map<string, SeedStop[]>();
  stopsByStation = new Map<string, SeedStop[]>();
  routesByTrain = new Map<string, { points: [number, number][]; source: string }>();
  live = new Map<string, LiveState>();
  observations = new Map<string, ObsPoint[]>();
  alerts: AlertRecord[] = [];
  nextAlertId = 1;
  tickCount = 0;
  lastTickMs = Date.now();
  simRunId = new Date().toISOString().replace(/[-:.]/g, "").slice(0, 15);
  anomalyCounts: Record<string, number> = {};
  lastDtMin = 0;

  constructor() {
    for (const z of seed.zones) this.zonesById.set(z.id, z);
    for (const d of seed.divisions) this.divsById.set(d.id, d);
    for (const s of seed.stations) this.stationsByCode.set(s.code, s);
    for (const t of seed.trains) this.trainsByNum.set(t.train_number, t);
    for (const st of seed.stops) {
      const listT = this.stopsByTrain.get(st.train_number) ?? [];
      listT.push(st);
      this.stopsByTrain.set(st.train_number, listT);
      const listS = this.stopsByStation.get(st.station_code) ?? [];
      listS.push(st);
      this.stopsByStation.set(st.station_code, listS);
    }
    for (const r of seed.routes) {
      this.routesByTrain.set(r.train_number, {
        points: JSON.parse(r.geometry_json) as [number, number][],
        source: r.source,
      });
    }
    // Backfill the same route-km invariant as the SQLite seed/import path.
    // Older snapshots only contain distance_km; never use that timetable field
    // for progress after a geometry import.
    for (const [trainNumber, stops] of this.stopsByTrain) {
      const route = this.routesByTrain.get(trainNumber);
      let previous = 0;
      for (const stop of stops) {
        const station = this.stationsByCode.get(stop.station_code);
        const arc = route && station
          ? nearestArcKm(route.points, [station.longitude, station.latitude])
          : stop.distance_km;
        stop.route_km = Math.max(previous, arc || stop.distance_km || 0);
        previous = stop.route_km;
      }
    }

    const nowIso = new Date().toISOString();
    seed.trains.forEach((t, idx) => {
      const route = this.routesByTrain.get(t.train_number);
      const points = route?.points ?? [];
      const cum = cumulativeLengths(points);
      const total_km = cum[cum.length - 1] || 0;
      let rngState = (parseInt(t.train_number, 10) * 7919 + idx + 1) >>> 0;
      const [r1, s1] = nextRand(rngState);
      const [r2, s2] = nextRand(s1);
      const [r3, s3] = nextRand(s2);
      rngState = s3;
      const progress_km = total_km * (0.15 + r1 * 0.7);
      const delay_minutes = r2 < 0.7 ? Math.floor(r3 * 12) : 12 + Math.floor(r3 * 28);
      const pos = positionAt(points, cum, progress_km);
      this.live.set(t.train_number, {
        train_number: t.train_number,
        points,
        cum,
        total_km,
        progress_km,
        lat: pos.lat,
        lng: pos.lng,
        heading: pos.heading,
        speed_kmh: t.avg_speed_kmh,
        avg_speed_kmh: t.avg_speed_kmh,
        delay_minutes,
        last_updated: nowIso,
        rngState,
        prevLat: pos.lat,
        prevLng: pos.lng,
        prevProgressKm: progress_km,
        prevDelayMinutes: delay_minutes,
        stalledTicks: 0,
        dwellTicks: 0,
        nearStop: false,
        anomalyTypes: [],
      });
    });
    this.evaluateAutoAlerts();
  }

  ensureTick(): void {
    const now = Date.now();
    const dtSec = (now - this.lastTickMs) / 1000;
    if (dtSec < 1.8) return;
    const clampedSec = Math.min(dtSec, 30);
    this.lastTickMs = now;
    this.tickCount += 1;
    const nowIso = new Date(now).toISOString();
    const dtMin = clampedSec / 60;
    this.lastDtMin = dtMin;

    this.live.forEach((lt) => {
      lt.prevLat = lt.lat;
      lt.prevLng = lt.lng;
      lt.prevProgressKm = lt.progress_km;
      lt.prevDelayMinutes = lt.delay_minutes;
      const [r1, s1] = nextRand(lt.rngState);
      lt.rngState = s1;
      const factor = 0.85 + r1 * 0.3;
      let wrapped = false;
      if (lt.total_km <= 0) {
        lt.speed_kmh = 0;
      } else {
        lt.speed_kmh = Math.max(20, Math.min(145, lt.avg_speed_kmh * factor));
        lt.progress_km += (lt.speed_kmh * clampedSec) / 3600;
        if (lt.progress_km >= lt.total_km) {
          lt.progress_km %= lt.total_km;
          wrapped = true;
        }
      }
      const pos = positionAt(lt.points, lt.cum, lt.progress_km);
      lt.lat = pos.lat;
      lt.lng = pos.lng;
      lt.heading = pos.heading;

      // Mean-reverting OU delay step
      const theta = 1 / 25;
      const mu = 8;
      const sigma = 8.5;
      const e = Math.exp(-theta * dtMin);
      const [z, s2] = gauss(lt.rngState);
      lt.rngState = s2;
      const std = sigma * Math.sqrt((1 - Math.exp(-2 * theta * dtMin)) / (2 * theta));
      let d = mu + (lt.delay_minutes - mu) * e + std * z;
      const [rInc, s3] = nextRand(lt.rngState);
      lt.rngState = s3;
      if (rInc < 1 - Math.exp(-0.008 * dtMin)) {
        const [rJump, s4] = nextRand(lt.rngState);
        lt.rngState = s4;
        d += 12 + rJump * 20;
      }
      lt.delay_minutes = Math.max(-5, Math.min(150, d));
      lt.last_updated = nowIso;

      const stopDistances = (this.stopsByTrain.get(lt.train_number) ?? [])
        .map((stop) => stop.route_km ?? stop.distance_km);
      lt.nearStop = wrapped || stopDistances.some((distance) =>
        Math.abs(lt.progress_km - distance) <= 2.5);
      const movedKm = wrapped ? 1 : Math.abs(lt.progress_km - lt.prevProgressKm);
      if (dtMin > 0 && movedKm < 0.05 && lt.total_km > 0) lt.stalledTicks += 1;
      else lt.stalledTicks = 0;
      if (lt.nearStop) lt.dwellTicks += 1;
      else lt.dwellTicks = 0;

      if (this.tickCount % 3 === 0) {
        const arr = this.observations.get(lt.train_number) ?? [];
        arr.push({
          lat: lt.lat,
          lng: lt.lng,
          speed_kmh: Math.round(lt.speed_kmh * 10) / 10,
          heading: Math.round(lt.heading * 10) / 10,
          delay_minutes: Math.round(lt.delay_minutes),
          timestamp: nowIso,
          simRunId: this.simRunId,
        });
        if (arr.length > 120) arr.shift();
        this.observations.set(lt.train_number, arr);
      }
    });

    if (this.tickCount % 3 === 0) {
      this.evaluateAutoAlerts();
      this.evaluateAnomalies();
    }
  }

  private evaluateAutoAlerts(): void {
    const nowIso = new Date().toISOString();
    const rules = getRules();
    const activeAuto = new Map<string, AlertRecord>();
    for (const a of this.alerts) {
      if (a.reference_type === "train" && a.alert_type === "auto-delay" && a.status === "active") {
        activeAuto.set(a.reference_id, a);
      }
    }
    this.live.forEach((lt) => {
      const existing = activeAuto.get(lt.train_number);
      if (lt.delay_minutes >= rules.delay_warning_min) {
        if (!existing) {
          this.alerts.unshift({
            id: this.nextAlertId++,
            reference_type: "train",
            reference_id: lt.train_number,
            alert_type: "auto-delay",
            severity: lt.delay_minutes >= rules.delay_critical_min ? "critical" : "high",
            title: `[AUTO] Train ${lt.train_number} delay ${Math.round(lt.delay_minutes)} min`,
            description: "Auto-generated by delay-threshold rule from simulated telemetry (DEMO).",
            status: "active",
            created_at: nowIso,
            resolved_at: null,
          });
        }
      } else if (lt.delay_minutes < rules.delay_resolve_min && existing) {
        existing.status = "resolved";
        existing.resolved_at = nowIso;
      }
    });
    if (this.alerts.length > 500) this.alerts.length = 500;
  }

  private evaluateAnomalies(): void {
    const rules = getRules();
    const now = new Date();
    const active = new Map<string, AlertRecord>();
    for (const alert of this.alerts) {
      if (alert.reference_type === "train" && alert.alert_type.startsWith("anomaly:") && alert.status === "active") {
        active.set(`${alert.reference_id}:${alert.alert_type}`, alert);
      }
    }
    const counts: Record<string, number> = {};
    const seen = new Set<string>();
    this.live.forEach((lt) => {
      seen.add(lt.train_number);
      const detected = new Set<string>();
      const moved = haversineKm(lt.prevLat, lt.prevLng, lt.lat, lt.lng);
      const plausible = Math.max(lt.avg_speed_kmh, 1) * (this.lastDtMin / 60) * rules.teleport_factor;
      if (moved > rules.teleport_min_km && moved > plausible) detected.add("teleport");
      if (!lt.nearStop && lt.stalledTicks >= rules.ghost_stall_ticks) detected.add("ghost");
      if (lt.nearStop && lt.dwellTicks >= rules.dwell_max_ticks) detected.add("stuck");
      if (!lt.nearStop && lt.points.length > 0 &&
          distanceToPolyline([lt.lng, lt.lat], lt.points) > rules.deviation_km) detected.add("deviation");
      if (lt.delay_minutes - lt.prevDelayMinutes >= rules.delay_spike_min) detected.add("delay_spike");
      const ageSeconds = (now.getTime() - new Date(lt.last_updated).getTime()) / 1000;
      if (Number.isFinite(ageSeconds) && ageSeconds >= rules.data_gap_seconds) detected.add("data_gap");
      lt.anomalyTypes = Array.from(detected).sort();
      for (const subtype of detected) {
        counts[subtype] = (counts[subtype] ?? 0) + 1;
        const type = `anomaly:${subtype}`;
        const key = `${lt.train_number}:${type}`;
        if (active.has(key)) continue;
        const severity = subtype === "deviation" || subtype === "delay_spike" ? "medium" : "high";
        const alert: AlertRecord = {
          id: this.nextAlertId++,
          reference_type: "train",
          reference_id: lt.train_number,
          alert_type: type,
          severity,
          title: `[ANOMALY] Train ${lt.train_number} ${subtype.replace("_", " ")}`,
          description: `Auto-detected ${subtype} in DEMO-simulated telemetry; verify before operational use.`,
          status: "active",
          created_at: now.toISOString(),
          resolved_at: null,
        };
        this.alerts.unshift(alert);
        active.set(key, alert);
      }
      for (const [key, alert] of active) {
        if (!key.startsWith(`${lt.train_number}:`)) continue;
        const subtype = alert.alert_type.split(":", 2)[1];
        if (!detected.has(subtype)) {
          alert.status = "resolved";
          alert.resolved_at = now.toISOString();
          active.delete(key);
        }
      }
    });
    for (const [key, alert] of active) {
      if (!seen.has(alert.reference_id)) {
        alert.status = "resolved";
        alert.resolved_at = now.toISOString();
        active.delete(key);
      }
    }
    this.anomalyCounts = counts;
    if (this.alerts.length > 500) this.alerts.length = 500;
  }

  serializeTrain(t: SeedTrain) {
    const lt = this.live.get(t.train_number);
    const delay = lt ? Math.round(lt.delay_minutes) : 0;
    const progress = lt && lt.total_km > 0 ? Math.min(1, Math.max(0, lt.progress_km / lt.total_km)) : 0;
    const ageSeconds = lt ? (Date.now() - new Date(lt.last_updated).getTime()) / 1000 : Number.POSITIVE_INFINITY;
    const freshness = !lt ? "unknown" : ageSeconds <= 10 ? "fresh" : ageSeconds <= 60 ? "aging" : "stale";
    return {
      train_number: t.train_number,
      train_name: t.train_name,
      category: t.category,
      origin: t.origin_station_code,
      destination: t.destination_station_code,
      zone: t.zone_code,
      avg_speed_kmh: t.avg_speed_kmh,
      status: delay >= 30 ? "delayed" : "running",
      current_location: lt && lt.total_km > 0 ? { lat: Math.round(lt.lat * 1e5) / 1e5, lng: Math.round(lt.lng * 1e5) / 1e5 } : null,
      speed_kmh: lt ? Math.round(lt.speed_kmh * 10) / 10 : 0,
      heading: lt ? Math.round(lt.heading * 10) / 10 : 0,
      delay_minutes: delay,
      route_progress: Math.round(progress * 1e4) / 1e4,
      progress_km: lt ? Math.round(lt.progress_km * 100) / 100 : 0,
      total_km: lt ? Math.round(lt.total_km * 100) / 100 : 0,
      data_freshness: freshness,
      last_updated: lt?.last_updated ?? null,
      anomaly_types: lt?.anomalyTypes ?? [],
    };
  }

  applyFeedBatch(records: unknown[]): { applied: number; total_received: number; mode: string } {
    let applied = 0;
    const now = new Date();
    for (const value of records) {
      if (!value || typeof value !== "object") continue;
      const record = value as Record<string, unknown>;
      const trainNumber = String(record.train_number ?? "").trim();
      const lt = this.live.get(trainNumber);
      if (!lt) continue;
      const lat = Number(record.lat ?? lt.lat);
      const lng = Number(record.lng ?? lt.lng);
      const speed = Number(record.speed_kmh ?? lt.speed_kmh);
      const heading = Number(record.heading ?? lt.heading);
      const delay = Number(record.delay_minutes ?? lt.delay_minutes);
      if (![lat, lng, speed, heading, delay].every(Number.isFinite)) continue;
      if (lat < 6 || lat > 36 || lng < 68 || lng > 98) continue;
      let observedAt = now.toISOString();
      if (record.observed_at) {
        const parsed = Date.parse(String(record.observed_at));
        if (!Number.isFinite(parsed)) continue;
        observedAt = new Date(parsed).toISOString();
      }
      lt.prevLat = lt.lat;
      lt.prevLng = lt.lng;
      lt.prevProgressKm = lt.progress_km;
      lt.prevDelayMinutes = lt.delay_minutes;
      lt.lat = lat;
      lt.lng = lng;
      lt.speed_kmh = Math.max(0, Math.min(500, speed));
      lt.heading = ((heading % 360) + 360) % 360;
      lt.delay_minutes = Math.max(-5, Math.min(300, delay));
      if (lt.points.length) lt.progress_km = nearestArcKm(lt.points, [lng, lat]);
      lt.last_updated = now.toISOString();
      const observations = this.observations.get(trainNumber) ?? [];
      observations.push({
        lat, lng, speed_kmh: Math.round(lt.speed_kmh * 10) / 10,
        heading: Math.round(lt.heading * 10) / 10,
        delay_minutes: Math.round(lt.delay_minutes), timestamp: observedAt, simRunId: this.simRunId,
      });
      if (observations.length > 120) observations.shift();
      this.observations.set(trainNumber, observations);
      applied += 1;
    }
    this.evaluateAutoAlerts();
    this.evaluateAnomalies();
    return { applied, total_received: records.length, mode: "authorized-feed observations; DEMO simulator remains labelled" };
  }

  getHealth() {
    this.ensureTick();
    const ageSeconds = (Date.now() - this.lastTickMs) / 1000;
    const status = ageSeconds <= 12 ? "healthy" : ageSeconds <= 30 ? "degraded" : "unhealthy";
    return {
      status,
      timestamp: new Date().toISOString(),
      mode: "DEMO (simulated telemetry — unified Next.js webapp)",
      trains: this.trainsByNum.size,
      simulator: {
        status,
        ticks: this.tickCount,
        last_tick_at: new Date(this.lastTickMs).toISOString(),
        error_count: 0,
        dropped_frames: 0,
        sim_run_id: this.simRunId,
      },
      data_freshness: {
        fresh: Array.from(this.live.values()).filter((train) =>
          (Date.now() - new Date(train.last_updated).getTime()) <= 10000).length,
        aging: 0,
        stale: Array.from(this.live.values()).filter((train) =>
          (Date.now() - new Date(train.last_updated).getTime()) > 60000).length,
        unknown: 0,
      },
      providers: [
        { name: "Local telemetry simulator (DEMO)", kind: "simulated", status, is_active: true },
        { name: "NTES (authorized feed)", kind: "authorized-feed", status: "unconfigured", is_active: false },
        { name: "Open-Meteo weather (optional)", kind: "weather", status: "unconfigured", is_active: false },
      ],
      storage: { backend: "in-memory", persistent: false },
      auth: { enforced: false, mode: "open-demo" },
    };
  }

  getOverview() {
    this.ensureTick();
    const items = seed.trains.map((t) => this.serializeTrain(t));
    const delays = items.map((i) => i.delay_minutes);
    const onTime = items.filter((i) => i.delay_minutes <= 15).length;
    const byZone = new Map<string, typeof items>();
    for (const i of items) {
      const z = i.zone || "UNK";
      const arr = byZone.get(z) ?? [];
      arr.push(i);
      byZone.set(z, arr);
    }
    const zone_breakdown = Array.from(byZone.entries())
      .sort(([a], [b]) => a.localeCompare(b))
      .map(([code, group]) => ({
        code,
        trains: group.length,
        running: group.filter((g) => g.status === "running").length,
        delayed: group.filter((g) => g.status === "delayed").length,
        avg_delay_minutes: Math.round((group.reduce((s, g) => s + g.delay_minutes, 0) / group.length) * 10) / 10,
      }));
    return {
      total_trains: items.length,
      running_trains: items.filter((i) => i.status === "running").length,
      delayed_trains: items.filter((i) => i.status === "delayed").length,
      average_delay_minutes: delays.length ? Math.round((delays.reduce((a, b) => a + b, 0) / delays.length) * 10) / 10 : 0,
      max_delay_minutes: delays.length ? Math.max(...delays) : 0,
      on_time_pct: items.length ? Math.round((1000 * onTime) / items.length) / 10 : 100,
      total_stations: seed.stations.length,
      total_zones: seed.zones.length,
      total_divisions: seed.divisions.length,
      data_freshness: {
        fresh: items.filter((item) => item.data_freshness === "fresh").length,
        aging: items.filter((item) => item.data_freshness === "aging").length,
        stale: items.filter((item) => item.data_freshness === "stale").length,
        unknown: items.filter((item) => item.data_freshness === "unknown").length,
      },
      zone_breakdown,
      anomaly_counts: { ...this.anomalyCounts },
      mode: "DEMO (simulated telemetry)",
    };
  }

  getZones() {
    const out = seed.zones.map((z) => {
      const zoneStations = seed.stations.filter((s) => s.zone_id === z.id);
      const divs = seed.divisions
        .filter((d) => d.zone_id === z.id)
        .map((d) => ({
          id: d.id,
          name: d.name,
          code: d.code,
          station_count: zoneStations.filter((s) => s.division_id === d.id).length,
        }));
      const hull = convexHull(zoneStations.map((s) => [s.latitude, s.longitude] as [number, number]));
      return {
        id: z.id,
        code: z.code,
        name: z.name,
        station_count: zoneStations.length,
        train_count: seed.trains.filter((t) => t.zone_code === z.code).length,
        extent: hull.map(([lat, lng]) => [lng, lat] as [number, number]),
        extent_kind: "station_hull_indicative",
        divisions: divs,
      };
    });
    return { zones: out, total: out.length };
  }

  getAnalytics() {
    this.ensureTick();
    const items = seed.trains.map((t) => this.serializeTrain(t));
    const delays = items.map((i) => i.delay_minutes);
    const countRange = (lo: number, hi: number) => delays.filter((d) => d >= lo && d < hi).length;
    const zoneCounts = new Map<string, number>();
    const catCounts = new Map<string, number>();
    for (const i of items) {
      zoneCounts.set(i.zone, (zoneCounts.get(i.zone) ?? 0) + 1);
      catCounts.set(i.category, (catCounts.get(i.category) ?? 0) + 1);
    }
    const station_traffic = seed.stations
      .map((s) => ({
        code: s.code,
        name: s.name,
        trains: (this.stopsByStation.get(s.code) ?? []).length,
      }))
      .sort((a, b) => b.trains - a.trains || a.name.localeCompare(b.name))
      .slice(0, 10);
    const corridorMap = new Map<string, { origin: string; destination: string; delays: number[] }>();
    for (const item of items) {
      const key = `${item.origin}→${item.destination}`;
      const group = corridorMap.get(key) ?? { origin: item.origin, destination: item.destination, delays: [] };
      group.delays.push(item.delay_minutes);
      corridorMap.set(key, group);
    }
    const corridors = Array.from(corridorMap.values()).map((c) => ({
      origin: c.origin, destination: c.destination, trains: c.delays.length,
      average_delay_minutes: Math.round(c.delays.reduce((a, b) => a + b, 0) / c.delays.length * 10) / 10,
      max_delay_minutes: Math.max(...c.delays),
      on_time_pct: Math.round(1000 * c.delays.filter((d) => d <= 15).length / c.delays.length) / 10,
    })).sort((a, b) => b.average_delay_minutes - a.average_delay_minutes).slice(0, 20);
    const delay_heatmap = Array.from(zoneCounts.entries()).map(([zone, trains]) => {
      const delays = items.filter((i) => i.zone === zone).map((i) => i.delay_minutes);
      const average = delays.reduce((a, b) => a + b, 0) / delays.length;
      return { zone, trains, average_delay_minutes: Math.round(average * 10) / 10,
        max_delay_minutes: Math.max(...delays), intensity: average >= 30 ? "high" : average >= 15 ? "medium" : "low" };
    }).sort((a, b) => b.average_delay_minutes - a.average_delay_minutes);
    const bottleneck_stations = station_traffic.map((s) => {
      const stops = this.stopsByStation.get(s.code) ?? [];
      const delays = stops.map((stop) => this.live.get(stop.train_number)?.delay_minutes ?? 0);
      return { ...s, delayed_trains: delays.filter((d) => d >= 30).length,
        average_delay_minutes: delays.length ? Math.round(delays.reduce((a, b) => a + b, 0) / delays.length * 10) / 10 : 0 };
    }).sort((a, b) => b.delayed_trains - a.delayed_trains);
    const hourly = new Map<string, { sum: number; count: number }>();
    this.observations.forEach((points) => points.forEach((point) => {
      const hour = point.timestamp.slice(0, 13);
      const entry = hourly.get(hour) ?? { sum: 0, count: 0 };
      entry.sum += point.delay_minutes; entry.count += 1; hourly.set(hour, entry);
    }));
    const punctuality_trend = Array.from(hourly.entries()).sort(([a], [b]) => a.localeCompare(b)).map(([hour, v]) => ({
      hour, average_delay_minutes: Math.round(v.sum / v.count * 10) / 10, observations: v.count,
    }));
    return {
      delay_distribution: [
        { label: "≤0 min", count: countRange(-1e9, 1) },
        { label: "1–15 min", count: countRange(1, 16) },
        { label: "16–30 min", count: countRange(16, 31) },
        { label: "31–60 min", count: countRange(31, 61) },
        { label: "60+ min", count: countRange(61, 1e9) },
      ],
      punctuality: {
        on_time_pct: delays.length
          ? Math.round((1000 * delays.filter((d) => d <= 15).length) / delays.length) / 10
          : 100,
        average_delay_minutes: delays.length
          ? Math.round((delays.reduce((a, b) => a + b, 0) / delays.length) * 10) / 10
          : 0,
        max_delay_minutes: delays.length ? Math.max(...delays) : 0,
      },
      zone_distribution: Array.from(zoneCounts.entries())
        .sort(([a], [b]) => a.localeCompare(b))
        .map(([zone, trains]) => ({ zone, trains })),
      category_distribution: Array.from(catCounts.entries())
        .sort(([a], [b]) => a.localeCompare(b))
        .map(([category, trains]) => ({ category, trains })),
      station_traffic,
      corridors,
      bottleneck_stations,
      delay_heatmap,
      punctuality_trend,
      analytics_basis: "DEMO live state + recorded observations only; no synthetic history",
      data_freshness: {
        fresh: items.filter((item) => item.data_freshness === "fresh").length,
        aging: items.filter((item) => item.data_freshness === "aging").length,
        stale: items.filter((item) => item.data_freshness === "stale").length,
        unknown: items.filter((item) => item.data_freshness === "unknown").length,
      },
    };
  }

  getTrainDetail(trainNumber: string) {
    this.ensureTick();
    const train = this.trainsByNum.get(trainNumber);
    if (!train) return null;
    const item = this.serializeTrain(train);
    const lt = this.live.get(trainNumber);
    const delay = item.delay_minutes;
    const stops = (this.stopsByTrain.get(trainNumber) ?? []).map((stop) => {
      const station = this.stationsByCode.get(stop.station_code);
      const routeKm = stop.route_km ?? stop.distance_km;
      const reached = Boolean(lt && lt.progress_km >= routeKm - 0.01);
      const prediction = lt ? predictStop(lt, routeKm, Math.max(0, stop.sequence - 1)) : {
        eta_minutes: null, predicted_eta_minutes: null, predicted_delay_minutes: null,
        predicted_arrival: null, eta_basis: "unavailable", eta_confidence: "unknown",
      };
      let state: "completed" | "next" | "upcoming" = "upcoming";
      if (reached) state = "completed";
      else if (lt && routeKm <= lt.progress_km + 25) state = "next";
      return {
        sequence: stop.sequence,
        station_code: stop.station_code,
        station_name: station?.name ?? stop.station_code,
        latitude: station?.latitude ?? null,
        longitude: station?.longitude ?? null,
        scheduled_arrival: stop.scheduled_arrival,
        scheduled_departure: stop.scheduled_departure,
        estimated_arrival: shiftHhmm(stop.scheduled_arrival, delay),
        estimated_departure: shiftHhmm(stop.scheduled_departure, delay),
        distance_km: stop.distance_km,
        route_km: routeKm,
        status: state,
        ...prediction,
        delay_minutes: delay,
      };
    });
    const route = this.routesByTrain.get(trainNumber);
    return {
      ...item,
      stops,
      route: route?.points ?? [],
      route_source: route?.source ?? "schematic",
      trajectory: (this.observations.get(trainNumber) ?? []).map((point) => ({ ...point })),
      telemetry: {
        current_location: item.current_location,
        speed_kmh: item.speed_kmh,
        heading: item.heading,
        delay_minutes: item.delay_minutes,
        route_progress: item.route_progress,
        progress_km: item.progress_km,
        total_km: item.total_km,
        data_freshness: item.data_freshness,
        last_updated: item.last_updated,
      },
    };
  }

  getStationDetail(code: string) {
    this.ensureTick();
    const station = this.stationsByCode.get(code);
    if (!station) return null;
    const zone = this.zonesById.get(station.zone_id);
    const division = this.divsById.get(station.division_id);
    const arrivals: Record<string, unknown>[] = [];
    const departures: Record<string, unknown>[] = [];
    for (const stop of this.stopsByStation.get(code) ?? []) {
      const train = this.trainsByNum.get(stop.train_number);
      if (!train) continue;
      const lt = this.live.get(stop.train_number);
      const delay = lt ? Math.round(lt.delay_minutes) : 0;
      const routeKm = stop.route_km ?? stop.distance_km;
      const reached = Boolean(lt && lt.progress_km >= routeKm - 0.01);
      const prediction = lt ? predictStop(lt, routeKm, Math.max(0, stop.sequence - 1)) : {
        eta_minutes: null, predicted_eta_minutes: null, predicted_delay_minutes: null,
        predicted_arrival: null, eta_basis: "unavailable", eta_confidence: "unknown",
      };
      const eta = prediction.eta_minutes as number | null;
      const entry: Record<string, unknown> = {
        train_number: stop.train_number,
        train_name: train.train_name,
        category: train.category,
        origin: train.origin_station_code,
        destination: train.destination_station_code,
        scheduled_arrival: stop.scheduled_arrival,
        scheduled_departure: stop.scheduled_departure,
        estimated_arrival: shiftHhmm(stop.scheduled_arrival, delay),
        estimated_departure: shiftHhmm(stop.scheduled_departure, delay),
        delay_minutes: delay,
        ...prediction,
        status: reached ? "completed" : eta !== null && eta < 60 ? "next" : "upcoming",
        current_location: lt && lt.total_km > 0 ? { lat: lt.lat, lng: lt.lng } : null,
      };
      if (stop.station_code !== train.origin_station_code) arrivals.push(entry);
      if (stop.station_code !== train.destination_station_code) departures.push(entry);
    }
    const upcomingFirst = (list: Record<string, unknown>[]) => [...list].sort((a, b) =>
      Number(a.status === "completed") - Number(b.status === "completed") ||
      Number(a.eta_minutes === null) - Number(b.eta_minutes === null) ||
      Number(a.eta_minutes ?? 0) - Number(b.eta_minutes ?? 0));
    const arrSorted = upcomingFirst(arrivals);
    const depSorted = upcomingFirst(departures);
    return {
      code: station.code,
      name: station.name,
      latitude: station.latitude,
      longitude: station.longitude,
      zone: zone?.code ?? "",
      zone_name: zone?.name ?? "",
      division: division?.name ?? "",
      platform_count: station.platform_count,
      type: station.type,
      arriving_trains: arrSorted,
      departing_trains: depSorted,
      next_arrivals: arrSorted.slice(0, 5),
      next_departures: depSorted.slice(0, 5),
    };
  }

  getHistorical(trainNumber: string, minutes: number, at = "", simRunId = "") {
    this.ensureTick();
    const runId = simRunId || this.simRunId;
    const allRecorded = (this.observations.get(trainNumber) ?? [])
      .filter((point) => Number.isFinite(Date.parse(point.timestamp)))
      .sort((a, b) => Date.parse(a.timestamp) - Date.parse(b.timestamp));
    if (at) {
      const targetMs = Date.parse(at);
      if (!Number.isFinite(targetMs)) throw new Error("at must be an ISO-8601 timestamp");
      const rows = allRecorded.filter((point) => !simRunId || point.simRunId === simRunId);
      const before = rows.filter((point) => Date.parse(point.timestamp) <= targetMs);
      const after = rows.filter((point) => Date.parse(point.timestamp) >= targetMs);
      if (!before.length || !after.length) {
        return {
          train_number: trainNumber, basis: "unavailable", points: [],
          timestamp: new Date(targetMs).toISOString(), recorded: false,
          detail: "No recorded observation brackets the requested timestamp.",
        };
      }
      const left = before[before.length - 1];
      const right = after[0];
      const leftMs = Date.parse(left.timestamp);
      const rightMs = Date.parse(right.timestamp);
      const fraction = rightMs === leftMs ? 0 : Math.max(0, Math.min(1, (targetMs - leftMs) / (rightMs - leftMs)));
      const lerp = (key: "lat" | "lng" | "speed_kmh" | "heading" | "delay_minutes") =>
        left[key] + (right[key] - left[key]) * fraction;
      return {
        train_number: trainNumber,
        basis: "recorded", recorded: true, interpolated: left.timestamp !== right.timestamp,
        timestamp: new Date(targetMs).toISOString(),
        points: [{
          lat: lerp("lat"), lng: lerp("lng"), speed_kmh: lerp("speed_kmh"),
          heading: lerp("heading"), delay_minutes: lerp("delay_minutes"),
          timestamp: new Date(targetMs).toISOString(), simRunId: runId,
        }],
      };
    }
    const cutoff = Date.now() - minutes * 60000;
    const recorded = allRecorded.filter((point) =>
      Date.parse(point.timestamp) >= cutoff && point.simRunId === runId);
    if (recorded.length > 0) {
      return {
        train_number: trainNumber, minutes, basis: "recorded", recorded: true,
        interpolated: false, complete: recorded.length >= 5,
        recorded_count: recorded.length, sim_run_id: runId, points: recorded,
      };
    }
    return {
      train_number: trainNumber, minutes, basis: "unavailable", recorded: false,
      interpolated: false, complete: false, recorded_count: 0,
      sim_run_id: runId, points: [],
      detail: "No recorded observations are available for this interval; no historical position was fabricated.",
    };
  }
}

const g = globalThis as typeof globalThis & { __br3dEngine?: RailEngine };
export function getEngine(): RailEngine {
  if (!g.__br3dEngine) g.__br3dEngine = new RailEngine();
  return g.__br3dEngine;
}
