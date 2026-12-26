"use client";

import { useMemo, useState } from "react";
import type { StationListItem, TrainListItem } from "../lib/types";
import { useI18n } from "./I18nProvider";

interface Props {
  trains: TrainListItem[];
  stations: StationListItem[];
  onSelectTrain: (number: string) => void;
  onSelectStation: (code: string) => void;
}

/** A real DOM alternative to the canvas for keyboard and assistive-technology users. */
export default function AccessibleRailIndex({ trains, stations, onSelectTrain, onSelectStation }: Props) {
  const { t } = useI18n();
  const [query, setQuery] = useState("");
  const q = query.trim().toLowerCase();
  const trainRows = useMemo(() => trains.filter((train) =>
    !q || train.train_number.includes(q) || train.train_name.toLowerCase().includes(q) ||
    train.origin.toLowerCase().includes(q) || train.destination.toLowerCase().includes(q),
  ).slice(0, 250), [trains, q]);
  const stationRows = useMemo(() => stations.filter((station) =>
    !q || station.code.toLowerCase().includes(q) || station.name.toLowerCase().includes(q),
  ).slice(0, 250), [stations, q]);

  return (
    <details className="a11y-fallback">
      <summary>{t("accessibleList")}</summary>
      <p className="muted">{t("accessibleHint")}</p>
      <label className="sr-only" htmlFor="accessible-rail-search">{t("searchPlaceholder")}</label>
      <input id="accessible-rail-search" className="search-input" value={query}
        placeholder={t("searchPlaceholder")} onChange={(event) => setQuery(event.target.value)} />
      <div className="a11y-index-grid">
        <section aria-labelledby="accessible-trains-heading">
          <h3 id="accessible-trains-heading">{t("trains")} ({trainRows.length})</h3>
          <table>
            <thead><tr><th>{t("trains")}</th><th>{t("route")}</th><th>{t("freshness")}</th></tr></thead>
            <tbody>{trainRows.map((train) => (
              <tr key={train.train_number}>
                <td><button type="button" onClick={() => onSelectTrain(train.train_number)}>
                  {train.train_number} · {train.train_name}
                </button></td>
                <td>{train.origin} → {train.destination}</td>
                <td>{train.data_freshness}{train.anomaly_types?.length ? ` · ${train.anomaly_types.join(", ")}` : ""}</td>
              </tr>
            ))}</tbody>
          </table>
          {trainRows.length === 0 && <p className="muted">{t("noTrains")}</p>}
        </section>
        <section aria-labelledby="accessible-stations-heading">
          <h3 id="accessible-stations-heading">{t("stations")} ({stationRows.length})</h3>
          <table>
            <thead><tr><th>{t("stations")}</th><th>{t("zone")}</th><th>{t("division")}</th></tr></thead>
            <tbody>{stationRows.map((station) => (
              <tr key={station.code}>
                <td><button type="button" onClick={() => onSelectStation(station.code)}>
                  {station.code} · {station.name}
                </button></td>
                <td>{station.zone_name || station.zone}</td>
                <td>{station.division || "—"}</td>
              </tr>
            ))}</tbody>
          </table>
          {stationRows.length === 0 && <p className="muted">{t("noStations")}</p>}
        </section>
      </div>
    </details>
  );
}
