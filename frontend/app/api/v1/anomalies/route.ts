import { NextResponse } from "next/server";
import { getEngine } from "../../../../lib/server/railEngine";

export const dynamic = "force-dynamic";

export function GET() {
  const eng = getEngine();
  eng.ensureTick();
  const alerts = eng.alerts.filter((alert) =>
    alert.alert_type.startsWith("anomaly:") && alert.status === "active").slice(0, 200);
  return NextResponse.json({
    counts: { ...eng.anomalyCounts }, alerts,
    mode: "DEMO anomaly detection on simulated/authorized observations",
  });
}
