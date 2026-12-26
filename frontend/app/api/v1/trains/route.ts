import { NextRequest, NextResponse } from "next/server";
import { getEngine } from "../../../../lib/server/railEngine";

export const dynamic = "force-dynamic";

export function GET(req: NextRequest) {
  const eng = getEngine();
  eng.ensureTick();
  const sp = req.nextUrl.searchParams;
  const search = (sp.get("search") || "").trim().toLowerCase();
  const category = sp.get("category") || "";
  const zone = sp.get("zone") || "";
  const status = sp.get("status") || "";
  const freshness = sp.get("freshness") || "";
  const sort = sp.get("sort") || "train_number";
  const order = sp.get("order") || "asc";
  const page = Math.max(1, parseInt(sp.get("page") || "1", 10) || 1);
  const pageSize = Math.min(500, Math.max(1, parseInt(sp.get("pageSize") || "50", 10) || 50));

  let items = Array.from(eng.trainsByNum.values()).map((train) => eng.serializeTrain(train));
  if (search) {
    items = items.filter((item) =>
      item.train_number.toLowerCase().includes(search) ||
      item.train_name.toLowerCase().includes(search) ||
      item.origin.toLowerCase().includes(search) || item.destination.toLowerCase().includes(search));
  }
  if (category) items = items.filter((item) => item.category.toLowerCase() === category.toLowerCase());
  if (zone) items = items.filter((item) => item.zone.toLowerCase() === zone.toLowerCase());
  if (status) items = items.filter((item) => item.status === status);
  if (freshness) items = items.filter((item) => item.data_freshness === freshness);
  const key = (item: (typeof items)[number]) => {
    if (sort === "name") return item.train_name;
    if (sort === "delay") return item.delay_minutes;
    if (sort === "speed") return item.speed_kmh;
    if (sort === "progress") return item.route_progress;
    return item.train_number;
  };
  items.sort((a, b) => {
    const left = key(a);
    const right = key(b);
    const comparison = typeof left === "number" && typeof right === "number"
      ? left - right : String(left).localeCompare(String(right));
    return order === "desc" ? -comparison : comparison;
  });
  const total = items.length;
  const start = (page - 1) * pageSize;
  return NextResponse.json({
    trains: items.slice(start, start + pageSize), total, page, pageSize,
  });
}
