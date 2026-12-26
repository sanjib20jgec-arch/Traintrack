import seedRaw from "./seed_snapshot.json";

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

interface LiveState {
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

    this.live.forEach((lt) => {
      const [r1, s1] = nextRand(lt.rngState);
      lt.rngState = s1;
      const factor = 0.85 + r1 * 0.3;
      lt.speed_kmh = Math.max(20, Math.min(145, lt.avg_speed_kmh * factor));
      lt.progress_km += (lt.speed_kmh * clampedSec) / 3600;
      if (lt.total_km > 0 && lt.progress_km >= lt.total_km) {
        lt.progress_km %= lt.total_km;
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

      if (this.tickCount % 3 === 0) {
        const arr = this.observations.get(lt.train_number) ?? [];
        arr.push({
          lat: lt.lat,
          lng: lt.lng,
          speed_kmh: Math.round(lt.speed_kmh * 10) / 10,
          heading: Math.round(lt.heading * 10) / 10,
          delay_minutes: Math.round(lt.delay_minutes),
          timestamp: nowIso,
        });
        if (arr.length > 120) arr.shift();
        this.observations.set(lt.train_number, arr);
      }
    });

    if (this.tickCount % 3 === 0) {
      this.evaluateAutoAlerts();
    }
  }

  private evaluateAutoAlerts(): void {
    const nowIso = new Date().toISOString();
    const activeAuto = new Map<string, AlertRecord>();
    for (const a of this.alerts) {
      if (a.reference_type === "train" && a.alert_type === "auto-delay" && a.status === "active") {
        activeAuto.set(a.reference_id, a);
      }
    }
    this.live.forEach((lt) => {
      const existing = activeAuto.get(lt.train_number);
      if (lt.delay_minutes >= 30) {
        if (!existing) {
          this.alerts.unshift({
            id: this.nextAlertId++,
            reference_type: "train",
            reference_id: lt.train_number,
            alert_type: "auto-delay",
            severity: lt.delay_minutes >= 60 ? "critical" : "high",
            title: `[AUTO] Train ${lt.train_number} delay ${Math.round(lt.delay_minutes)} min`,
            description: "Auto-generated by delay-threshold rule from simulated telemetry (DEMO).",
            status: "active",
            created_at: nowIso,
            resolved_at: null,
          });
        }
      } else if (lt.delay_minutes < 12 && existing) {
        existing.status = "resolved";
        existing.resolved_at = nowIso;
      }
    });
    if (this.alerts.length > 500) this.alerts.length = 500;
  }

  serializeTrain(t: SeedTrain) {
    const lt = this.live.get(t.train_number);
    const delay = lt ? Math.round(lt.delay_minutes) : 0;
    const progress = lt && lt.total_km > 0 ? Math.min(1, Math.max(0, lt.progress_km / lt.total_km)) : 0;
    return {
      train_number: t.train_number,
      train_name: t.train_name,
      category: t.category,
      origin: t.origin_station_code,
      destination: t.destination_station_code,
      zone: t.zone_code,
      avg_speed_kmh: t.avg_speed_kmh,
      status: delay >= 30 ? "delayed" : "running",
      current_location: lt ? { lat: Math.round(lt.lat * 1e5) / 1e5, lng: Math.round(lt.lng * 1e5) / 1e5 } : null,
      speed_kmh: lt ? Math.round(lt.speed_kmh * 10) / 10 : 0,
      heading: lt ? Math.round(lt.heading * 10) / 10 : 0,
      delay_minutes: delay,
      route_progress: Math.round(progress * 1e4) / 1e4,
      progress_km: lt ? Math.round(lt.progress_km * 100) / 100 : 0,
      total_km: lt ? Math.round(lt.total_km * 100) / 100 : 0,
      data_freshness: "fresh" as const,
      last_updated: lt?.last_updated ?? null,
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
      data_freshness: { fresh: items.length, aging: 0, stale: 0, unknown: 0 },
      zone_breakdown,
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
      data_freshness: { fresh: items.length, aging: 0, stale: 0, unknown: 0 },
    };
  }

  getHistorical(trainNumber: string, minutes: number) {
    this.ensureTick();
    const lt = this.live.get(trainNumber);
    const recorded = this.observations.get(trainNumber) ?? [];
    if (recorded.length >= 5) {
      return { train_number: trainNumber, minutes, basis: "recorded", points: recorded };
    }
    const points: ObsPoint[] = [];
    if (lt && lt.total_km > 0) {
      const stepKm = Math.max(lt.avg_speed_kmh, 1) * (minutes / 60) / 30;
      const now = Date.now();
      for (let i = 30; i >= 0; i--) {
        const d = Math.max(0, Math.min(lt.total_km, lt.progress_km - stepKm * i));
        const pos = positionAt(lt.points, lt.cum, d);
        points.push({
          lat: pos.lat,
          lng: pos.lng,
          speed_kmh: lt.avg_speed_kmh,
          heading: pos.heading,
          delay_minutes: Math.round(lt.delay_minutes),
          timestamp: new Date(now - ((minutes * i) / 30) * 60000).toISOString(),
        });
      }
    }
    return { train_number: trainNumber, minutes, basis: "reconstructed", points };
  }
}

const g = globalThis as typeof globalThis & { __br3dEngine?: RailEngine };
export function getEngine(): RailEngine {
  if (!g.__br3dEngine) g.__br3dEngine = new RailEngine();
  return g.__br3dEngine;
}
