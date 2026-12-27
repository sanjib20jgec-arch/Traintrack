import type {
  Analytics, DataContract, FeedStats, HistoricalSession, Overview, RailAlert, RouteGeometry,
  StationDetail, TrainDetail, WeatherResponse, ZoneInfo,
} from "./types";

const API_TIMEOUT_MS = 12_000;

async function getJson<T>(url: string, init?: RequestInit): Promise<T> {
  const controller = new AbortController();
  const forwardAbort = () => controller.abort();
  if (init?.signal?.aborted) controller.abort();
  else init?.signal?.addEventListener("abort", forwardAbort, { once: true });
  const timeout = setTimeout(() => controller.abort(), API_TIMEOUT_MS);
  try {
    const res = await fetch(url, { cache: "no-store", ...init, signal: controller.signal });
    if (!res.ok) {
      let detail = `${url} -> ${res.status}`;
      try {
        const body = await res.json() as { detail?: string };
        if (body.detail) detail += `: ${body.detail}`;
      } catch { /* non-JSON upstream error */ }
      throw new Error(detail);
    }
    return await res.json() as T;
  } finally {
    clearTimeout(timeout);
    init?.signal?.removeEventListener("abort", forwardAbort);
  }
}

export const api = {
  health: () => getJson<Record<string, unknown>>("/api/v1/health"),
  meta: () => getJson<DataContract>("/api/v1/meta"),
  overview: () => getJson<Overview>("/api/v1/overview"),
  trains: (params: Record<string, string | number> = {}) => {
    const query = new URLSearchParams({ pageSize: "200", ...Object.fromEntries(
      Object.entries(params).map(([k, v]) => [k, String(v)]),
    ) });
    return getJson<{
      trains: import("./types").TrainListItem[]; total: number; page: number; pageSize: number;
      roster_revision?: string;
    }>(`/api/v1/trains/?${query}`);
  },
  /** Fetch the complete roster, not just the first dashboard page. If its
   * total or roster revision changes between pages, fail the request rather
   * than returning a mixture of two fleets or silently truncating the result. */
  allTrains: async (params: Record<string, string | number> = {}) => {
    const pageSize = 500;
    const first = await api.trains({ ...params, page: 1, pageSize });
    const all = [...first.trains];
    const pages = Math.ceil(first.total / pageSize);
    for (let page = 2; page <= pages; page += 1) {
      const next = await api.trains({ ...params, page, pageSize });
      if (next.total !== first.total || next.roster_revision !== first.roster_revision) {
        throw new Error("Train roster changed during pagination; retrying is required");
      }
      if (next.trains.length === 0) {
        throw new Error(`Train roster ended unexpectedly on page ${page}`);
      }
      all.push(...next.trains);
    }
    if (all.length !== first.total || new Set(all.map((train) => train.train_number)).size !== all.length) {
      throw new Error("Train roster pagination returned an inconsistent result");
    }
    return { ...first, trains: all, total: first.total };
  },
  train: (n: string) => getJson<TrainDetail>(`/api/v1/trains/${encodeURIComponent(n)}`),
  historical: (n: string, minutes = 30, at = "") =>
    getJson<HistoricalSession>(`/api/v1/trains/historical/session?train_number=${encodeURIComponent(n)}&minutes=${minutes}${at ? `&at=${encodeURIComponent(at)}` : ""}`),
  stationsPage: (page = 1, pageSize = 500, filters: Record<string, string> = {}) => {
    const query = new URLSearchParams({ page: String(page), pageSize: String(pageSize), ...filters });
    return getJson<{
      stations: import("./types").StationListItem[]; total: number; page: number; pageSize: number;
      roster_revision?: string;
    }>(`/api/v1/stations/?${query}`);
  },
  /** Fetch every page once; the old single pageSize=10000 request silently
   * truncated rosters larger than that. The caller normally does this once. */
  stations: async (filters: Record<string, string> = {}) => {
    const first = await api.stationsPage(1, 500, filters);
    const all = [...first.stations];
    const pages = Math.ceil(first.total / 500);
    for (let page = 2; page <= pages; page += 1) {
      const next = await api.stationsPage(page, 500, filters);
      if (next.total !== first.total || next.roster_revision !== first.roster_revision) {
        throw new Error("Station roster changed during pagination; retrying is required");
      }
      if (next.stations.length === 0) {
        throw new Error(`Station roster ended unexpectedly on page ${page}`);
      }
      all.push(...next.stations);
    }
    if (all.length !== first.total || new Set(all.map((station) => station.code)).size !== all.length) {
      throw new Error("Station roster pagination returned an inconsistent result");
    }
    return { ...first, stations: all, total: first.total };
  },
  feedStats: () => getJson<FeedStats>("/api/v1/network/feed-stats"),
  station: (code: string) => getJson<StationDetail>(`/api/v1/stations/${encodeURIComponent(code)}`),
  alerts: (params: Record<string, string | number> = {}) => {
    const query = new URLSearchParams(Object.entries(params).map(([k, v]) => [k, String(v)]));
    return getJson<{ alerts: RailAlert[]; total: number; active: number; page: number; pageSize: number }>(
      `/api/v1/alerts/${query.size ? `?${query}` : ""}`,
    );
  },
  anomalies: () => getJson<{ counts: Record<string, number>; alerts: RailAlert[]; mode: string }>("/api/v1/anomalies"),
  rules: () => getJson<{ rules: Record<string, number>; defaults: Record<string, number>; mode: string }>("/api/v1/rules"),
  updateRule: (key: string, value: number) => getJson<{ updated: string; rules: Record<string, number> }>(
    `/api/v1/rules/${encodeURIComponent(key)}`,
    { method: "PUT", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ key, value }) },
  ),
  createAlert: (body: Record<string, string>) => getJson<RailAlert>("/api/v1/alerts/", {
    method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body),
  }),
  resolveAlert: (id: number) => getJson<RailAlert>(`/api/v1/alerts/${id}/resolve`, { method: "POST" }),
  routes: () => getJson<{ routes: RouteGeometry[] }>("/api/v1/routes"),
  analytics: () => getJson<Analytics>("/api/v1/analytics"),
  zones: () => getJson<{ zones: ZoneInfo[]; total: number }>("/api/v1/zones"),
  weather: (station: string) =>
    getJson<WeatherResponse>(`/api/v1/weather?station=${encodeURIComponent(station)}`),
  exportUrl: (format: "json" | "csv" = "json") => `/api/v1/export?format=${format}`,
};

/** Same-origin WebSocket URL. The Next server/proxy owns backend forwarding;
 * browser code never hard-codes a backend host or localhost address. Set
 * NEXT_PUBLIC_WS_URL at build time only for a separately hosted socket. */
export function telemetryWsUrl(): string {
  const env = process.env.NEXT_PUBLIC_WS_URL;
  if (env) return env;
  if (typeof window === "undefined") return "/api/v1/stream";
  const { protocol, host } = window.location;
  const wsProto = protocol === "https:" ? "wss:" : "ws:";
  return `${wsProto}//${host}/api/v1/stream`;
}
