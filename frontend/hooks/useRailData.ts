"use client";
import { useCallback, useEffect, useRef, useState } from "react";
import { api } from "../lib/api";
import { settleAll } from "../lib/settled";
import type {
  Analytics, FeedStats, Overview, RailAlert, RouteGeometry, StationListItem, TrainListItem, ZoneInfo,
} from "../lib/types";

export interface RailData {
  overview: Overview | null;
  trains: TrainListItem[];
  stations: StationListItem[];
  alerts: RailAlert[];
  routes: RouteGeometry[];
  zones: ZoneInfo[];
  analytics: Analytics | null;
  feedStats: FeedStats | null;
  /** True only until the first REST pass has settled. */
  loading: boolean;
  /** True when the latest REST pass failed without usable data. */
  error: boolean;
  /** Names of REST sources that failed on the most recent poll. */
  failed: string[];
  connected: boolean;
  lastUpdated: Date | null;
  refresh: () => void;
  refreshAll: () => void;
}

/** REST polling (5s) for dashboard data; live positions come from useTelemetry.
 * The station list is large (~9.7k reference rows) and effectively static,
 * so it is fetched once on mount (and on manual refresh), not every poll. */
export function useRailData(paused = false): RailData {
  const [overview, setOverview] = useState<Overview | null>(null);
  const [trains, setTrains] = useState<TrainListItem[]>([]);
  const [stations, setStations] = useState<StationListItem[]>([]);
  const [alerts, setAlerts] = useState<RailAlert[]>([]);
  const [routes, setRoutes] = useState<RouteGeometry[]>([]);
  const [zones, setZones] = useState<ZoneInfo[]>([]);
  const [analytics, setAnalytics] = useState<Analytics | null>(null);
  const [feedStats, setFeedStats] = useState<FeedStats | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState(false);
  const [failed, setFailed] = useState<string[]>([]);
  const [connected, setConnected] = useState(false);
  const [lastUpdated, setLastUpdated] = useState<Date | null>(null);
  const alive = useRef(true);
  const stationsLoaded = useRef(false);
  const feedStatsLoaded = useRef(false);
  const firstLoad = useRef(true);
  const request = useRef(0);
  const pausedRef = useRef(paused);
  const wasPaused = useRef(paused);

  const load = useCallback(async (includeStations = false) => {
    const requestId = ++request.current;
    if (firstLoad.current) setLoading(true);
    try {
      const wantStations = includeStations || !stationsLoaded.current;
      // allSettled semantics: one failing endpoint must not blank the refresh.
      const { values, failed: failedKeys } = await settleAll({
        overview: api.overview(),
        trains: api.allTrains(),
        alerts: api.alerts(),
        routes: api.routes(),
        analytics: api.analytics(),
        zones: api.zones(),
        stations: wantStations ? api.stations() : Promise.resolve(null),
        feedStats: feedStatsLoaded.current ? Promise.resolve(null) : api.feedStats().catch(() => null),
      });
      if (!alive.current || requestId !== request.current) return;
      firstLoad.current = false;
      setLoading(false);
      // settleAll absorbs endpoint rejections, so an all-core-source failure
      // must be derived from the settled values rather than from a thrown error.
      setError(!values.overview && !values.trains);
      if (values.overview) setOverview(values.overview);
      if (values.trains) setTrains(values.trains.trains);
      if (values.alerts) setAlerts(values.alerts.alerts);
      if (values.routes) setRoutes(values.routes.routes);
      if (values.analytics) setAnalytics(values.analytics);
      if (values.zones) setZones(values.zones.zones);
      if (values.stations) { setStations(values.stations.stations); stationsLoaded.current = true; }
      if (values.feedStats) {
        setFeedStats(values.feedStats);
        feedStatsLoaded.current = true;
      }
      setFailed(failedKeys.map(String));
      // "connected" = the core sources answered; partial failures are surfaced
      // separately instead of pretending the whole feed is down.
      setConnected(Boolean(values.overview || values.trains));
      if (values.overview || values.trains) setLastUpdated(new Date());
    } catch {
      if (alive.current && requestId === request.current) {
        firstLoad.current = false;
        setLoading(false);
        setError(true);
        setConnected(false);
      }
    }
  }, []);

  useEffect(() => {
    alive.current = true;
    void load(true);
    const t = setInterval(() => {
      if (!pausedRef.current) void load(false);
    }, 5000);
    return () => { alive.current = false; clearInterval(t); };
  }, [load]);

  useEffect(() => {
    pausedRef.current = paused;
    if (wasPaused.current && !paused) void load(false);
    wasPaused.current = paused;
  }, [paused, load]);

  // Core polling (including alert resolution) must not re-download the large
  // station roster. Manual/full refreshes can explicitly opt in.
  const refresh = useCallback(() => { void load(false); }, [load]);
  const refreshAll = useCallback(() => { void load(true); }, [load]);

  return {
    overview, trains, stations, alerts, routes, zones, analytics, feedStats,
    loading, error, failed, connected, lastUpdated, refresh, refreshAll,
  };
}
