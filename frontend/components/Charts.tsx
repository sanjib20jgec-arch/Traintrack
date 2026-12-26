"use client";

import { useI18n } from "./I18nProvider";

export function BarList({ title, rows, orange }: {
  title: string;
  rows: { label: string; value: number | null }[];
  orange?: boolean;
}) {
  const { t } = useI18n();
  const max = Math.max(1, ...rows.map((r) => r.value ?? 0));
  return (
    <section className="bar-list" aria-label={title}>
      <h3>{title}</h3>
      {rows.length === 0 && <p className="muted">{t("noData")}</p>}
      {rows.map((r) => (
        <div key={r.label} className="bar-row">
          <span>{r.label}</span>
          <div className="bar-track" aria-hidden="true">
            <div className={`bar-fill${orange ? " orange" : ""}`}
              style={{ width: `${r.value === null ? 0 : Math.round((r.value / max) * 100)}%` }} />
          </div>
          <b>{r.value ?? "—"}</b>
        </div>
      ))}
    </section>
  );
}
