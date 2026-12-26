import { NextResponse } from "next/server";
import { getEngine } from "../../../../lib/server/railEngine";

export const dynamic = "force-dynamic";

export function GET() {
  const eng = getEngine();
  return new NextResponse(
    `# TYPE traintrack_simulator_ticks gauge\ntraintrack_simulator_ticks ${eng.tickCount}\n` +
    `# TYPE traintrack_mode_info gauge\ntraintrack_mode_info{mode=\"demo\"} 1\n`,
    { headers: { "Content-Type": "text/plain; version=0.0.4; charset=utf-8" } },
  );
}
