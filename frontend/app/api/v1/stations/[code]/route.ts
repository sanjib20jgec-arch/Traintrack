import { NextResponse } from "next/server";
import { getEngine } from "../../../../../lib/server/railEngine";

export const dynamic = "force-dynamic";

export async function GET(
  _req: Request,
  { params }: { params: Promise<{ code: string }> },
) {
  const { code } = await params;
  const detail = getEngine().getStationDetail(code);
  if (!detail) {
    return NextResponse.json({ detail: `Station ${code} not found` }, { status: 404 });
  }
  return NextResponse.json(detail);
}
