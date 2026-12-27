export interface LatLng { lat: number; lng: number }

export interface TrainListItem {
  train_number: string;
  train_name: string;
  category: string;
  origin: string;
  destination: string;
  zone: string;
  avg_speed_kmh: number;
  status: string;
  current_location: LatLng | null;
  speed_kmh: number | null;
  heading: number | null;
  delay_minutes: number | null;
  route_progress: number;
  progress_km: number;
  total_km: number;
  data_freshness: string;
  last_updated: string | null;
  anomaly_types?: string[];
  source?: string;
  timestamp_source?: string;
  telemetry_missing?: string[];
}

export interface TrainStop {
  sequence: number;
  station_code: string;
  station_name: string;
  latitude: number;
  longitude: number;
  scheduled_arrival: string | null;
  scheduled_departure: string | null;
  estimated_arrival: string | null;
  estimated_departure: string | null;
  distance_km: number;
  route_km?: number;
  status: string;
  eta_minutes: number | null;
  predicted_eta_minutes?: number | null;
  predicted_delay_minutes?: number | null;
  predicted_arrival?: string | null;
  eta_basis?: string;
  eta_confidence?: string;
  delay_minutes: number;
}

export interface TrainDetail extends TrainListItem {
  stops: TrainStop[];
  route: [number, number][]; // [lng, lat]
  route_source: string;
  trajectory: ReplayPoint[];
  telemetry: Record<string, unknown>;
}

export interface ReplayPoint {
  lat: number; lng: number;
  speed_kmh: number | null; heading: number | null;
  delay_minutes: number | null; timestamp: string;
}

export interface HistoricalSession {
  train_number: string; minutes?: number;
  basis: "recorded" | "unavailable";
  recorded?: boolean; interpolated?: boolean;
  complete?: boolean; recorded_count?: number; sim_run_id?: string;
  point_spacing_minutes?: number;
  timestamp?: string;
  detail?: string;
  points: ReplayPoint[];
}

export interface StationListItem {
  code: string; name: string;
  latitude: number; longitude: number;
  zone: string; zone_name: string; division: string;
  platform_count: number; type: string; trains_served: number;
}

export interface StationTrainEntry {
  train_number: string; train_name: string; category: string;
  origin: string; destination: string;
  scheduled_arrival: string | null; scheduled_departure: string | null;
  estimated_arrival: string | null; estimated_departure: string | null;
  delay_minutes: number | null; eta_minutes: number | null; status: string;
  predicted_eta_minutes?: number | null;
  predicted_delay_minutes?: number | null;
  predicted_arrival?: string | null;
  eta_basis?: string; eta_confidence?: string;
  current_location: LatLng | null;
}

export interface StationDetail extends Omit<StationListItem, "trains_served"> {
  arriving_trains: StationTrainEntry[];
  departing_trains: StationTrainEntry[];
  next_arrivals: StationTrainEntry[];
  next_departures: StationTrainEntry[];
}

export interface RailAlert {
  id: number; reference_type: string; reference_id: string;
  alert_type: string; severity: string; title: string;
  description: string | null; status: string;
  created_at: string; resolved_at: string | null;
}

export interface RouteGeometry {
  train_number: string; train_name: string;
  category: string;
  source: string; points: [number, number][];
}

export interface Overview {
  total_trains: number; running_trains: number; delayed_trains: number;
  average_delay_minutes: number | null; max_delay_minutes: number | null; on_time_pct: number | null;
  delay_known_count?: number; delay_unknown_count?: number;
  total_stations: number; total_zones: number; total_divisions: number;
  data_freshness: Record<string, number>;
  zone_breakdown: { code: string; trains: number; running: number; delayed: number; avg_delay_minutes: number | null }[];
  anomaly_counts?: Record<string, number>;
  mode: string;
}

export interface Analytics {
  delay_distribution: { label: string; count: number }[];
  punctuality: { on_time_pct: number | null; average_delay_minutes: number | null; max_delay_minutes: number | null; delay_known_count?: number; delay_unknown_count?: number };
  zone_distribution: { zone: string; trains: number }[];
  category_distribution: { category: string; trains: number }[];
  station_traffic: { code: string; name: string; trains: number }[];
  data_freshness: Record<string, number>;
  corridors?: { origin: string; destination: string; trains: number; average_delay_minutes: number | null; max_delay_minutes: number | null; on_time_pct: number | null; delay_known_count?: number }[];
  bottleneck_stations?: { code: string; name?: string; trains: number; delayed_trains: number; average_delay_minutes: number | null; delay_known_count?: number; latitude?: number; longitude?: number }[];
  delay_heatmap?: { zone: string; trains: number; average_delay_minutes: number | null; max_delay_minutes: number | null; intensity: string }[];
  punctuality_trend?: { hour: string; average_delay_minutes: number; observations: number }[];
  analytics_basis?: string;
}

export interface LiveFrame extends LatLng {
  train_number: string; heading: number | null; delay_minutes: number | null;
  received_at?: string;
}

export interface ZoneInfo {
  id: number; code: string; name: string;
  station_count: number; train_count: number;
  /** [lng, lat] hull points — indicative station hull, NOT an official boundary */
  extent: [number, number][];
  extent_kind: string;
  divisions: { id: number; name: string; code: string; station_count: number }[];
}

export interface DataContract {
  contract_version: string;
  mode: string;
  provider: {
    kind: string;
    name: string | null;
    configured: boolean;
    schema_version: string | null;
    license: string | null;
    dataset_date: string | null;
  };
  snapshot: {
    id: string | null;
    run_id: string | null;
    kind: string;
    created_at: string | null;
    complete: boolean | null;
    incrementality: string | null;
    train_count: number | null;
  };
  active_definition: string;
  freshness: {
    fresh_seconds: number;
    aging_seconds: number;
    unknown_timestamp_source: string;
    feed_poll_seconds: number;
  };
  reference_data: { live: boolean; count_basis: string };
  limits: {
    max_feed_records: number;
    max_request_body_bytes: number;
    max_page_size: number;
    max_websocket_message_bytes: number;
  };
}

export interface FeedStats {
  available: boolean;
  snapshot: string;
  source?: string;
  railgrid_station_codes: number;
  railgrid_geocoded: number;
  train_services: number;
  active_train_numbers: number;
  scheduled_friday: number;
  active_scheduled_friday: number;
  stations_in_db: number;
  simulated_trains: number;
  imported_at: string | null;
  mode?: string;
  live_available?: boolean;
  live_train_count?: number | null;
  live_last_feed_at?: string | null;
  live_data_freshness?: Record<string, number> | null;
  count_basis?: string;
  detail?: string;
}

export interface WeatherResponse {
  status: "ok" | "unconfigured" | string;
  station: string | null; station_name: string | null;
  lat: number; lng: number; provider: string;
  detail?: string;
  observed_at?: string | null;
  temperature_c?: number | null;
  weather_code?: number | null;
  wind_kmh?: number | null;
  wind_direction_deg?: number | null;
  fetched_at?: string;
}
