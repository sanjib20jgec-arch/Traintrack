import { fuzzyMatch } from "./search";
import type { StationListItem, TrainListItem } from "./types";

export interface TrainFilters {
  query: string;
  status?: string;
  zone?: string;
}

export interface StationFilters {
  query: string;
  zone?: string;
  division?: string;
}

/** Keep sidebar and any result announcements on exactly the same filter rules. */
export function filterTrains(trains: TrainListItem[], filters: TrainFilters): TrainListItem[] {
  return trains.filter((train) =>
    fuzzyMatch(filters.query, `${train.train_number} ${train.train_name} ${train.origin} ${train.destination}`) &&
    (!filters.status || train.status === filters.status) &&
    (!filters.zone || train.zone === filters.zone));
}

export function filterStations(stations: StationListItem[], filters: StationFilters): StationListItem[] {
  return stations.filter((station) =>
    fuzzyMatch(filters.query, `${station.code} ${station.name}`) &&
    (!filters.zone || station.zone === filters.zone) &&
    (!filters.division || station.division === filters.division));
}
