/** @vitest-environment jsdom */
import "@testing-library/jest-dom/vitest";
import { cleanup, render, screen } from "@testing-library/react";
import { afterEach, describe, expect, it } from "vitest";
import DataSourcePanel from "../components/DataSourcePanel";
import { I18nProvider } from "../components/I18nProvider";
import type { DataContract } from "../lib/types";

const base: DataContract = {
  contract_version: "1.0", mode: "DEMO (simulated telemetry — not a live NTES feed)",
  provider: {
    kind: "simulator", name: "local-simulator", configured: false,
    schema_version: null, license: null, dataset_date: null,
  },
  snapshot: {
    id: null, run_id: "demo-run", kind: "demo", created_at: "2026-12-26T00:00:00Z",
    complete: null, incrementality: null, train_count: null,
  },
  active_definition: "DEMO simulator roster; not a real-time active count",
  freshness: { fresh_seconds: 10, aging_seconds: 60, unknown_timestamp_source: "ingestion", feed_poll_seconds: 120 },
  reference_data: { live: false, count_basis: "reference only" },
  limits: { max_feed_records: 50000, max_request_body_bytes: 262144, max_page_size: 500, max_websocket_message_bytes: 1024 },
};

afterEach(cleanup);

describe("data source details", () => {
  it("keeps DEMO provenance and unknown fields explicit", () => {
    render(<I18nProvider><DataSourcePanel meta={base} /></I18nProvider>);
    expect(screen.getByRole("heading", { name: "Data source" })).toBeInTheDocument();
    expect(screen.getByText("local-simulator")).toBeInTheDocument();
    expect(screen.getByText(/DEMO simulator roster/)).toBeInTheDocument();
    expect(screen.getByText(/Provider schema, licence and dataset date/)).toBeInTheDocument();
    expect(screen.getByText("demo-run")).toBeInTheDocument();
  });

  it("shows an authorized snapshot count only when the contract supplies it", () => {
    const live: DataContract = {
      ...base, mode: "LIVE (authorized NTES/CRIS feed)",
      provider: { ...base.provider, kind: "authorized-feed", name: "Fixture provider", configured: true, license: "fixture-license" },
      snapshot: { ...base.snapshot, id: "snapshot-1", kind: "authorized-full", complete: true, train_count: 2 },
      active_definition: "Membership in the latest valid complete authorized snapshot",
    };
    render(<I18nProvider><DataSourcePanel meta={live} /></I18nProvider>);
    expect(screen.getByText("Fixture provider")).toBeInTheDocument();
    expect(screen.getByText("snapshot-1")).toBeInTheDocument();
    expect(screen.getByText("2")).toBeInTheDocument();
    expect(screen.getByText(/fixture-license/)).toBeInTheDocument();
  });
});
