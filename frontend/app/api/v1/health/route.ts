import { NextResponse } from "next/server";
import { getEngine } from "../../../../lib/server/railEngine";

export const dynamic = "force-dynamic";

export function GET() {
  const eng = getEngine();
  eng.ensureTick();
  return NextResponse.json({
    status: "healthy",
    timestamp: new Date().toISOString(),
    mode: "DEMO (simulated telemetry — unified Next.js webapp)",
    trains: eng.trainsByNum.size,
    simulator: {
      status: "healthy",
      ticks: eng.tickCount,
      last_tick_at: new Date(eng.lastTickMs).toISOString(),
    },
  });
}
