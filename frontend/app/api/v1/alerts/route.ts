import { NextRequest, NextResponse } from "next/server";
import { getEngine } from "../../../../lib/server/railEngine";

export const dynamic = "force-dynamic";

export function GET(req: NextRequest) {
  const eng = getEngine();
  eng.ensureTick();
  const sp = req.nextUrl.searchParams;
  const status = sp.get("status") || "";
  const severity = sp.get("severity") || "";
  const referenceId = sp.get("reference_id") || "";
  let list = eng.alerts;
  if (status) list = list.filter((a) => a.status === status);
  if (severity) list = list.filter((a) => a.severity === severity);
  if (referenceId) list = list.filter((a) => a.reference_id === referenceId);
  const active = eng.alerts.filter((a) => a.status === "active").length;
  return NextResponse.json({ alerts: list.slice(0, 200), total: list.length, active });
}

export async function POST(req: NextRequest) {
  const body = (await req.json().catch(() => null)) as Record<string, unknown> | null;
  if (!body || typeof body.reference_id !== "string" || typeof body.title !== "string") {
    return NextResponse.json({ detail: "Invalid alert payload" }, { status: 422 });
  }
  const refType = body.reference_type === "station" ? "station" : "train";
  const sev = (["low", "medium", "high", "critical"].includes(String(body.severity))
    ? String(body.severity)
    : "medium") as "low" | "medium" | "high" | "critical";
  const alertType = String(body.alert_type || "delay");
  const eng = getEngine();
  const existing = eng.alerts.find(
    (a) =>
      a.reference_type === refType &&
      a.reference_id === body.reference_id &&
      a.alert_type === alertType &&
      a.status === "active",
  );
  if (existing) return NextResponse.json(existing);
  const created = {
    id: eng.nextAlertId++,
    reference_type: refType as "train" | "station",
    reference_id: body.reference_id,
    alert_type: alertType,
    severity: sev,
    title: body.title,
    description: typeof body.description === "string" ? body.description : null,
    status: "active" as const,
    created_at: new Date().toISOString(),
    resolved_at: null,
  };
  eng.alerts.unshift(created);
  return NextResponse.json(created, { status: 201 });
}
