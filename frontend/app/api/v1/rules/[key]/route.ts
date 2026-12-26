import { NextRequest, NextResponse } from "next/server";
import { updateRule } from "../../../../../lib/server/rules";

export const dynamic = "force-dynamic";

export async function PUT(req: NextRequest, { params }: { params: Promise<{ key: string }> }) {
  const { key } = await params;
  const body = await req.json().catch(() => null) as { key?: unknown; value?: unknown } | null;
  if (!body || body.key !== key) {
    return NextResponse.json({ detail: "Path key and body key must match" }, { status: 422 });
  }
  const rules = updateRule(key, Number(body.value));
  if (!rules) return NextResponse.json({ detail: "Invalid rule" }, { status: 422 });
  return NextResponse.json({ updated: key, rules });
}
