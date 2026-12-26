import { NextResponse } from "next/server";

export const dynamic = "force-dynamic";

export function GET() {
  return NextResponse.json({
    configured: false,
    status: "unconfigured",
    conflicts: [],
    mode: "No authorized feed configured; DEMO simulator only",
  });
}
