"use client";
import { useCallback, useEffect, useRef, useState } from "react";
import { api } from "../lib/api";
import type {
  Analytics, Overview, RailAlert, RouteGeometry, StationListItem, TrainListItem, ZoneInfo,
} from "../lib/types";

export interface RailData {
  overview: Overview | null;
  trains: TrainListItem[];
  stations: StationListItem[];
  alerts: RailAlert[];
  routes: RouteGeometry[];
  zones: ZoneInfo[];
  analytics: Analytics | null;
  connected: boolean;
  lastUpdated: Date | null;
  refresh: () => void;
}

/** REST polling (5s) for dashboard data; live positions come from useTelemetry. */
export function useRailData(): RailData {
  const [overview, setOverview] = useState<Overview | null>(null);
  const [trains, setTrains] = useState<TrainListItem[]>([]);
  const [stations, setStations] = useState<StationListItem[]>([]);
  const [alerts, setAlerts] = useState<RailAlert[]>([]);
  const [routes, setRoutes] = useState<RouteGeometry[]>([]);
  const [zones, setZones] = useState<ZoneInfo[]>([]);
  const [analytics, setAnalytics] = useState<Analytics | null>(null);
  const [connected, setConnected] = useState(false);
  const [lastUpdated, setLastUpdated] = useState<Date | null>(null);
  const alive = useRef(true);

  const load = useCallback(async () => {
    try {
      const [ov, tr, st, al, ro, an, zn] = await Promise.all([
        api.overview(), api.trains(), api.stations(),
        api.alerts(), api.routes(), api.analytics(), api.zones(),
      ]);
      if (!alive.current) return;
      setOverview(ov);
      setTrains(tr.trains);
      setStations(st.stations);
      setAlerts(al.alerts);
      setRoutes(ro.routes);
      setAnalytics(an);
      setZones(zn.zones);
      setConnected(true);
      setLastUpdated(new Date());
    } catch {
      if (alive.current) setConnected(false);
    }
  }, []);

  useEffect(() => {
    alive.current = true;
    load();
    const t = setInterval(load, 5000);
    return () => { alive.current = false; clearInterval(t); };
  }, [load]);

  return { overview, trains, stations, alerts, routes, zones, analytics, connected, lastUpdated, refresh: load };
}
