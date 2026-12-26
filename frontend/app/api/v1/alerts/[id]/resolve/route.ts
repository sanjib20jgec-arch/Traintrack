import { NextResponse } from "next/server";
import { getEngine } from "../../../../../../lib/server/railEngine";

export const dynamic = "force-dynamic";

export async function POST(
  _req: Request,
  { params }: { params: Promise<{ id: string }> },
) {
  const { id } = await params;
  const numId = parseInt(id, 10);
  const eng = getEngine();
  const alert = eng.alerts.find((a) => a.id === numId);
  if (!alert) return NextResponse.json({ detail: `Alert ${id} not found` }, { status: 404 });
  alert.status = "resolved";
  alert.resolved_at = new Date().toISOString();
  return NextResponse.json(alert);
}
