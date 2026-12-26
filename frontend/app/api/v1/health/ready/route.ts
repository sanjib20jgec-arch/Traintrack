import { NextResponse } from "next/server";
import { getEngine } from "../../../../../lib/server/railEngine";

export const dynamic = "force-dynamic";

export function GET() {
  const health = getEngine().getHealth();
  return NextResponse.json(
    { status: health.status, simulator: health.simulator },
    { status: health.status === "healthy" ? 200 : 503 },
  );
}
