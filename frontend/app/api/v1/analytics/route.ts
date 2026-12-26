import { NextResponse } from "next/server";
import { getEngine } from "../../../../lib/server/railEngine";

export const dynamic = "force-dynamic";

export function GET() {
  return NextResponse.json(getEngine().getAnalytics());
}
