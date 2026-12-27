"use client";

import { useEffect, useMemo, useState } from "react";
import type { StationListItem, TrainListItem } from "../lib/types";
import { useI18n } from "./I18nProvider";

const PAGE_SIZE = 100;

interface Props {
  loading?: boolean;
  trains: TrainListItem[];
  stations: StationListItem[];
  onSelectTrain: (number: string) => void;
  onSelectStation: (code: string) => void;
}

function Pagination({ page, count, onPage, label }: { page: number; count: number; onPage: (page: number) => void; label: string }) {
  const { t } = useI18n();
  if (count <= 1) return null;
  return (
    <nav className="index-pagination" aria-label={label}>
      <button type="button" className="small-btn" disabled={page === 0} onClick={() => onPage(page - 1)}>{t("previousPage")}</button>
      <span className="muted" aria-live="polite">{t("pageStatus", { page: page + 1, pages: count })}</span>
      <button type="button" className="small-btn" disabled={page >= count - 1} onClick={() => onPage(page + 1)}>{t("nextPage")}</button>
    </nav>
  );
}

/** A real DOM alternative to the canvas for keyboard and assistive-technology users. */
export default function AccessibleRailIndex({ loading = false, trains, stations, onSelectTrain, onSelectStation }: Props) {
  const { t, localize } = useI18n();
  const [query, setQuery] = useState("");
  const [trainPage, setTrainPage] = useState(0);
  const [stationPage, setStationPage] = useState(0);
  const q = query.trim().toLowerCase();
  const trainFiltered = useMemo(() => trains.filter((train) =>
    !q || train.train_number.toLowerCase().includes(q) || train.train_name.toLowerCase().includes(q) ||
    train.origin.toLowerCase().includes(q) || train.destination.toLowerCase().includes(q),
  ), [trains, q]);
  const stationFiltered = useMemo(() => stations.filter((station) =>
    !q || station.code.toLowerCase().includes(q) || station.name.toLowerCase().includes(q),
  ), [stations, q]);
  const trainPageCount = Math.max(1, Math.ceil(trainFiltered.length / PAGE_SIZE));
  const stationPageCount = Math.max(1, Math.ceil(stationFiltered.length / PAGE_SIZE));
  const trainRows = trainFiltered.slice(trainPage * PAGE_SIZE, (trainPage + 1) * PAGE_SIZE);
  const stationRows = stationFiltered.slice(stationPage * PAGE_SIZE, (stationPage + 1) * PAGE_SIZE);

  useEffect(() => { setTrainPage(0); setStationPage(0); }, [q]);
  useEffect(() => { if (trainPage >= trainPageCount) setTrainPage(trainPageCount - 1); }, [trainPage, trainPageCount]);
  useEffect(() => { if (stationPage >= stationPageCount) setStationPage(stationPageCount - 1); }, [stationPage, stationPageCount]);

  return (
    <details className="a11y-fallback" aria-busy={loading}>
      <summary>{t("accessibleList")}</summary>
      <p className="muted">{t("accessibleHint")}</p>
      <label className="sr-only" htmlFor="accessible-rail-search">{t("accessibleSearchLabel")}</label>
      <input id="accessible-rail-search" className="search-input" value={query}
        placeholder={t("searchPlaceholder")} onChange={(event) => setQuery(event.target.value)} />
      <div className="a11y-index-grid">
        <section aria-labelledby="accessible-trains-heading">
          <h3 id="accessible-trains-heading">{t("trains")} ({trainFiltered.length})</h3>
          <table aria-label={t("trains")}>
            <thead><tr><th>{t("trains")}</th><th>{t("route")}</th><th>{t("freshness")}</th></tr></thead>
            <tbody>{trainRows.map((train) => (
              <tr key={train.train_number}>
                <td><button type="button" onClick={() => onSelectTrain(train.train_number)}>
                  {train.train_number} · {train.train_name}
                </button></td>
                <td>{train.origin} → {train.destination}</td>
                <td>{localize(train.data_freshness)}{train.anomaly_types?.length ? ` · ${train.anomaly_types.map((type) => localize(type)).join(", ")}` : ""}</td>
              </tr>
            ))}</tbody>
          </table>
          {trainRows.length === 0 && (loading ? <p className="muted" role="status">{t("loading")}</p> : <p className="muted">{t("noTrains")}</p>)}
          <Pagination page={trainPage} count={trainPageCount} onPage={setTrainPage} label={t("trains")} />
        </section>
        <section aria-labelledby="accessible-stations-heading">
          <h3 id="accessible-stations-heading">{t("stations")} ({stationFiltered.length})</h3>
          <table aria-label={t("stations")}>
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
          {stationRows.length === 0 && (loading ? <p className="muted" role="status">{t("loading")}</p> : <p className="muted">{t("noStations")}</p>)}
          <Pagination page={stationPage} count={stationPageCount} onPage={setStationPage} label={t("stations")} />
        </section>
      </div>
    </details>
  );
}
