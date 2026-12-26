import { NextResponse } from "next/server";
import { getEngine } from "../../../../../lib/server/railEngine";

export const dynamic = "force-dynamic";

export async function GET(
  _req: Request,
  { params }: { params: Promise<{ number: string }> },
) {
  const { number } = await params;
  const detail = getEngine().getTrainDetail(number);
  if (!detail) {
    return NextResponse.json({ detail: `Train ${number} not found` }, { status: 404 });
  }
  return NextResponse.json(detail);
}
