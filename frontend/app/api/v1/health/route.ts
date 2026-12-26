import { NextResponse } from "next/server";
import { getEngine } from "../../../../lib/server/railEngine";

export const dynamic = "force-dynamic";

export function GET() {
  const health = getEngine().getHealth();
  return NextResponse.json(health, { status: health.status === "unhealthy" ? 503 : 200 });
}
