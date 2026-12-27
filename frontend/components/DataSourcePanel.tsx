"use client";

import { useId } from "react";
import type { DataContract } from "../lib/types";
import { useI18n } from "./I18nProvider";

interface Props {
  meta?: DataContract | null;
  error?: boolean;
}

function displayDate(value: string | null, locale: string, unknown: string): string {
  if (!value) return unknown;
  const date = new Date(value);
  return Number.isNaN(date.getTime()) ? value : date.toLocaleString(locale);
}

/** Compact, truthful provenance context for the currently visible detail. */
export default function DataSourcePanel({ meta, error = false }: Props) {
  const { t, language } = useI18n();
  const headingId = useId();
  const locale = language === "en" ? "en-IN" : language;

  if (!meta) {
    return (
      <section className="data-source" aria-labelledby={headingId}>
        <h3 id={headingId}>{t("dataSource")}</h3>
        <p className="muted">{error ? t("dataSourceUnavailable") : t("dataSourceLoading")}</p>
      </section>
    );
  }

  const live = meta.mode.startsWith("LIVE");
  const pending = meta.mode.startsWith("PENDING");
  const modeKey = live ? "liveBadge" : pending ? "pendingBadge" : "demoBadge";
  const definitionKey = live ? "activeLiveDefinition" : pending ? "activePendingDefinition" : "activeDemoDefinition";
  const definition = live || pending || meta.mode.startsWith("DEMO") ? t(definitionKey) : meta.active_definition;
  const snapshotId = meta.snapshot.id ?? meta.snapshot.run_id ?? t("unknown");
  const provenanceSupplied = Boolean(meta.provider.schema_version || meta.provider.license || meta.provider.dataset_date);

  return (
    <section className="data-source" aria-labelledby={headingId}>
      <h3 id={headingId}>{t("dataSource")}</h3>
      <dl className="data-source-grid">
        <div>
          <dt>{t("mode")}</dt>
          <dd><span className={`demo-badge${live ? " live-badge" : pending ? " pending-badge" : ""}`}>{t(modeKey)}</span></dd>
        </div>
        <div>
          <dt>{t("provider")}</dt>
          <dd>{meta.provider.name ?? t("unknown")}</dd>
        </div>
        <div>
          <dt>{t("snapshot")}</dt>
          <dd>{displayDate(meta.snapshot.created_at, locale, t("unknown"))}</dd>
        </div>
        <div>
          <dt>{t("snapshotId")}</dt>
          <dd className="mono">{snapshotId}</dd>
        </div>
        {live && (
          <div>
            <dt>{t("snapshotTrains")}</dt>
            <dd>{meta.snapshot.train_count ?? t("unknown")}</dd>
          </div>
        )}
      </dl>
      <p className="muted" title={meta.active_definition}><strong>{t("activeDefinition")}:</strong> {definition}</p>
      {provenanceSupplied ? (
        <p className="muted">
          {t("schemaVersion")}: {meta.provider.schema_version ?? t("unknown")} · {t("license")}: {meta.provider.license ?? t("unknown")} · {t("datasetDate")}: {meta.provider.dataset_date ?? t("unknown")}
        </p>
      ) : <p className="muted">{t("provenanceUnknown")}</p>}
    </section>
  );
}
