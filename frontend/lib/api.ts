import type {
  Analytics, FeedStats, HistoricalSession, Overview, RailAlert, RouteGeometry,
  StationDetail, TrainDetail, WeatherResponse, ZoneInfo,
} from "./types";

async function getJson<T>(url: string, cache: RequestCache = "no-store"): Promise<T> {
  const res = await fetch(url, { cache });
  if (!res.ok) throw new Error(`${url} -> ${res.status}`);
  return res.json() as Promise<T>;
}

export const api = {
  health: () => getJson("/api/v1/health"),
  overview: () => getJson<Overview>("/api/v1/overview"),
  trains: () => getJson<{ trains: import("./types").TrainListItem[]; total: number }>(
    "/api/v1/trains?pageSize=200"),
  train: (n: string) => getJson<TrainDetail>(`/api/v1/trains/${n}`),
  historical: (n: string, minutes = 30) =>
    getJson<HistoricalSession>(`/api/v1/trains/historical/session?train_number=${n}&minutes=${minutes}`),
  /** Reference data: cached for 30 s and revalidated with the server's ETag. */
  stations: () => getJson<{ stations: import("./types").StationListItem[]; total: number }>(
    "/api/v1/stations?pageSize=10000", "default"),
  feedStats: () => getJson<FeedStats>("/api/v1/network/feed-stats"),
  station: (code: string) => getJson<StationDetail>(`/api/v1/stations/${code}`),
  alerts: () => getJson<{ alerts: RailAlert[]; total: number; active: number }>("/api/v1/alerts"),
  createAlert: async (body: Record<string, string>) => {
    const res = await fetch("/api/v1/alerts", {
      method: "POST", headers: { "Content-Type": "application/json" },
      body: JSON.stringify(body),
    });
    if (!res.ok) throw new Error(`create alert -> ${res.status}`);
    return res.json() as Promise<RailAlert>;
  },
  resolveAlert: async (id: number) => {
    const res = await fetch(`/api/v1/alerts/${id}/resolve`, { method: "POST" });
    if (!res.ok) throw new Error(`resolve alert -> ${res.status}`);
    return res.json() as Promise<RailAlert>;
  },
  routes: () => getJson<{ routes: RouteGeometry[] }>("/api/v1/routes"),
  analytics: () => getJson<Analytics>("/api/v1/analytics"),
  zones: () => getJson<{ zones: ZoneInfo[]; total: number }>("/api/v1/zones"),
  weather: (station: string) =>
    getJson<WeatherResponse>(`/api/v1/weather?station=${station}`),
};

/** Binary telemetry WebSocket URL. Browser code never hard-codes a backend
 * host: locally it targets :8000, on a hosted preview (port-prefixed host
 * like 3000-<id>.e2b.app) it swaps to the 8000- prefixed host. */
export function telemetryWsUrl(): string {
  const env = process.env.NEXT_PUBLIC_WS_URL;
  if (env) return env;
  const { protocol, hostname, host } = window.location;
  const wsProto = protocol === "https:" ? "wss:" : "ws:";
  if (/^\d+-/.test(host)) {
    return `${wsProto}//${host.replace(/^\d+-/, "8000-")}/api/v1/stream`;
  }
  return `${wsProto}//${hostname}:8000/api/v1/stream`;
}
