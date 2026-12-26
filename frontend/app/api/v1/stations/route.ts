import { createHash } from "node:crypto";
import { NextRequest, NextResponse } from "next/server";
import { getEngine } from "../../../../lib/server/railEngine";

export const dynamic = "force-dynamic";

export function GET(req: NextRequest) {
  const eng = getEngine();
  const sp = req.nextUrl.searchParams;
  const search = (sp.get("search") || "").trim().toLowerCase();
  const zone = sp.get("zone") || "";
  const division = sp.get("division") || "";
  const page = Math.max(1, parseInt(sp.get("page") || "1", 10) || 1);
  const pageSize = Math.min(10000, Math.max(1, parseInt(sp.get("pageSize") || "50", 10) || 50));

  let items = Array.from(eng.stationsByCode.values()).map((station) => {
    const zoneInfo = eng.zonesById.get(station.zone_id);
    const divisionInfo = eng.divsById.get(station.division_id);
    return {
      code: station.code,
      name: station.name,
      latitude: station.latitude,
      longitude: station.longitude,
      zone: zoneInfo?.code ?? "",
      zone_name: zoneInfo?.name ?? "",
      division: divisionInfo?.name ?? "",
      platform_count: station.platform_count,
      type: station.type,
      trains_served: (eng.stopsByStation.get(station.code) ?? []).length,
    };
  });
  if (search) items = items.filter((item) =>
    item.code.toLowerCase().includes(search) || item.name.toLowerCase().includes(search));
  if (zone) items = items.filter((item) => item.zone === zone);
  if (division) items = items.filter((item) => item.division === division);
  items.sort((a, b) => a.name.localeCompare(b.name));
  const total = items.length;
  const start = (page - 1) * pageSize;
  const payload = {
    stations: items.slice(start, start + pageSize), total, page, pageSize,
  };
  const etag = `"${createHash("sha256").update(JSON.stringify(payload)).digest("hex")}"`;
  const headers = { ETag: etag, "Cache-Control": "no-cache" };
  if (req.headers.get("if-none-match")?.trim() === etag || req.headers.get("if-none-match")?.trim() === "*") {
    return new NextResponse(null, { status: 304, headers });
  }
  return NextResponse.json(payload, { headers });
}
