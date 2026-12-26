import { NextRequest, NextResponse } from "next/server";
import { defaults, getRules, updateRule } from "../../../../lib/server/rules";

export const dynamic = "force-dynamic";

export function GET() {
  return NextResponse.json({
    rules: getRules(), defaults, mode: "DEMO configurable thresholds",
    persistence: "in-memory for standalone Next.js DEMO; SQLite for proxied backend",
  });
}

export async function POST(req: NextRequest) {
  const body = await req.json().catch(() => null) as { key?: unknown; value?: unknown } | null;
  if (!body || typeof body.key !== "string") {
    return NextResponse.json({ detail: "Invalid rule" }, { status: 422 });
  }
  const rules = updateRule(body.key, Number(body.value));
  if (!rules) return NextResponse.json({ detail: "Invalid rule" }, { status: 422 });
  return NextResponse.json({ updated: body.key, rules });
}
