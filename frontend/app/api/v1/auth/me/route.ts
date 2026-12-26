import { NextResponse } from "next/server";

export const dynamic = "force-dynamic";

/** Standalone mode is explicitly an open DEMO engine. When NEXT_BACKEND_URL is
 * configured, Next rewrites this route to the backend's RBAC implementation.
 */
export function GET() {
  return NextResponse.json({ sub: "demo-open", role: "admin", mode: "open", enforced: false });
}
