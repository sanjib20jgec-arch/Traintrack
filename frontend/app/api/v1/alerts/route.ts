import { NextRequest, NextResponse } from "next/server";
import { getEngine } from "../../../../lib/server/railEngine";
import type { AlertRecord } from "../../../../lib/server/railEngine";

export const dynamic = "force-dynamic";

function invalid(detail: string) {
  return NextResponse.json({ detail }, { status: 422 });
}

export function GET(req: NextRequest) {
  const eng = getEngine();
  eng.ensureTick();
  const sp = req.nextUrl.searchParams;
  const status = sp.get("status") || "active";
  const severity = sp.get("severity") || "";
  const alertType = sp.get("alert_type") || "";
  const referenceId = sp.get("reference_id") || "";
  const since = sp.get("since") || "";
  const page = Math.max(1, parseInt(sp.get("page") || "1", 10) || 1);
  const requestedSize = sp.get("pageSize") || sp.get("limit") || "50";
  const pageSize = Math.min(1000, Math.max(1, parseInt(requestedSize, 10) || 50));
  let list = eng.alerts;
  if (status.toLowerCase() !== "all") list = list.filter((alert) => alert.status === status);
  if (severity) list = list.filter((alert) => alert.severity === severity);
  if (alertType) list = list.filter((alert) => alert.alert_type === alertType);
  if (referenceId) list = list.filter((alert) => alert.reference_id === referenceId);
  if (since) list = list.filter((alert) => alert.created_at >= since);
  const total = list.length;
  const active = eng.alerts.filter((alert) => alert.status === "active").length;
  const start = (page - 1) * pageSize;
  return NextResponse.json({
    alerts: list.slice(start, start + pageSize), total, active, page, page_size: pageSize, pageSize,
  });
}

export async function POST(req: NextRequest) {
  const body = await req.json().catch(() => null) as Record<string, unknown> | null;
  if (!body || Object.keys(body).some((key) => ![
    "reference_type", "reference_id", "alert_type", "severity", "title", "description",
  ].includes(key))) return invalid("Invalid alert payload");
  if (body.reference_type !== "train" && body.reference_type !== "station") {
    return invalid("reference_type must be train or station");
  }
  if (typeof body.reference_id !== "string" || !/^[A-Za-z0-9_.:-]{1,32}$/.test(body.reference_id)) {
    return invalid("Invalid reference_id");
  }
  const alertType = body.alert_type === undefined ? "delay" : body.alert_type;
  if (typeof alertType !== "string" || !/^[a-z][a-z0-9_:-]{0,39}$/.test(alertType)) {
    return invalid("Invalid alert_type");
  }
  const severity = body.severity === undefined ? "medium" : body.severity;
  if (typeof severity !== "string" || !["low", "medium", "high", "critical"].includes(severity)) {
    return invalid("Invalid severity");
  }
  if (typeof body.title !== "string" || body.title.length < 1 || body.title.length > 200) {
    return invalid("Invalid title");
  }
  if (body.description !== undefined && body.description !== null &&
      (typeof body.description !== "string" || body.description.length > 2000)) {
    return invalid("Invalid description");
  }
  const eng = getEngine();
  const existing = eng.alerts.find((alert: AlertRecord) =>
    alert.reference_type === body.reference_type &&
    alert.reference_id === body.reference_id &&
    alert.alert_type === alertType && alert.status === "active");
  if (existing) return NextResponse.json(existing);
  const created: AlertRecord = {
    id: eng.nextAlertId++,
    reference_type: body.reference_type,
    reference_id: body.reference_id,
    alert_type: alertType,
    severity: severity as AlertRecord["severity"],
    title: body.title,
    description: typeof body.description === "string" ? body.description : null,
    status: "active",
    created_at: new Date().toISOString(),
    resolved_at: null,
  };
  eng.alerts.unshift(created);
  return NextResponse.json(created);
}
