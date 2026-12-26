import { NextRequest, NextResponse } from "next/server";
import { getEngine } from "../../../../../../lib/server/railEngine";

export const dynamic = "force-dynamic";

export function GET(req: NextRequest) {
  const sp = req.nextUrl.searchParams;
  const trainNumber = sp.get("train_number") || "";
  const minutes = Math.min(1440, Math.max(1, parseInt(sp.get("minutes") || "30", 10) || 30));
  const eng = getEngine();
  if (!eng.trainsByNum.has(trainNumber)) {
    return NextResponse.json({ detail: `Train ${trainNumber} not found` }, { status: 404 });
  }
  return NextResponse.json(eng.getHistorical(trainNumber, minutes));
}
