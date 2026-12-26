import { NextRequest, NextResponse } from "next/server";
import { getEngine } from "../../../../lib/server/railEngine";

export const dynamic = "force-dynamic";

function csvCell(value: unknown): string {
  const text = String(value ?? "");
  return /[",\n]/.test(text) ? `"${text.replace(/"/g, '""')}"` : text;
}

export function GET(req: NextRequest) {
  const eng = getEngine();
  eng.ensureTick();
  const trains = Array.from(eng.trainsByNum.values()).map((train) => eng.serializeTrain(train));
  const format = req.nextUrl.searchParams.get("format") ?? "json";
  if (format !== "json" && format !== "csv") {
    return NextResponse.json({ detail: "format must be json or csv" }, { status: 422 });
  }
  if (format === "csv") {
    const fields = [
      "train_number", "train_name", "origin", "destination", "zone", "status",
      "delay_minutes", "speed_kmh", "route_progress", "data_freshness", "anomaly_types",
    ];
    const rows = [fields.join(","), ...trains.map((train) => fields.map((field) => {
      const value = field === "anomaly_types" ? (train.anomaly_types ?? []).join(";") : train[field as keyof typeof train];
      return csvCell(value);
    }).join(","))];
    return new NextResponse(rows.join("\n"), {
      headers: {
        "Content-Type": "text/csv; charset=utf-8",
        "Content-Disposition": "attachment; filename=traintrack-ops.csv",
      },
    });
  }
  const alerts = eng.alerts.slice(0, 1000);
  return NextResponse.json({
    generated_at: new Date().toISOString(),
    mode: "DEMO (simulated telemetry) — not a live NTES feed",
    trains,
    alerts,
    summary: {
      trains: trains.length,
      active_alerts: alerts.filter((alert) => alert.status === "active").length,
      average_delay_minutes: trains.length
        ? Math.round(trains.reduce((sum, train) => sum + train.delay_minutes, 0) / trains.length * 10) / 10
        : 0,
    },
  });
}
