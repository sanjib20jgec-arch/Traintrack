import { NextRequest, NextResponse } from "next/server";
import { getEngine } from "../../../../../lib/server/railEngine";

export const dynamic = "force-dynamic";

export async function POST(req: NextRequest) {
  const adminKey = process.env.BR3D_ADMIN_API_KEY;
  if (adminKey && req.headers.get("x-api-key") !== adminKey) {
    return NextResponse.json({ detail: "Requires admin role" }, { status: 401 });
  }
  const body = await req.json().catch(() => null) as { trains?: unknown } | null;
  if (!body || !Array.isArray(body.trains)) {
    return NextResponse.json({ detail: "Payload must contain a 'trains' list" }, { status: 422 });
  }
  if (body.trains.length > 5000) {
    return NextResponse.json({ detail: "A feed batch is limited to 5000 observations" }, { status: 422 });
  }
  return NextResponse.json(getEngine().applyFeedBatch(body.trains));
}
