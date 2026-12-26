import { NextRequest, NextResponse } from "next/server";
import { getEngine } from "../../../../lib/server/railEngine";
import seedRaw from "../../../../lib/server/seed_snapshot.json";

export const dynamic = "force-dynamic";

export function GET(req: NextRequest) {
  const eng = getEngine();
  eng.ensureTick();
  const sp = req.nextUrl.searchParams;
  const search = (sp.get("search") || "").trim().toLowerCase();
  const category = sp.get("category") || "";
  const zone = sp.get("zone") || "";
  const status = sp.get("status") || "";
  const page = Math.max(1, parseInt(sp.get("page") || "1", 10) || 1);
  const pageSize = Math.min(500, Math.max(1, parseInt(sp.get("pageSize") || "50", 10) || 50));

  let items = (seedRaw as { trains: any[] }).trains.map((t) => eng.serializeTrain(t));
  if (search) {
    items = items.filter(
      (i) =>
        i.train_number.toLowerCase().includes(search) ||
        i.train_name.toLowerCase().includes(search) ||
        i.origin.toLowerCase().includes(search) ||
        i.destination.toLowerCase().includes(search),
    );
  }
  if (category) items = items.filter((i) => i.category === category);
  if (zone) items = items.filter((i) => i.zone === zone);
  if (status) items = items.filter((i) => i.status === status);
  items.sort((a, b) => a.train_number.localeCompare(b.train_number));
  const total = items.length;
  const start = (page - 1) * pageSize;
  return NextResponse.json({
    trains: items.slice(start, start + pageSize),
    total,
    page,
    pageSize,
  });
}
