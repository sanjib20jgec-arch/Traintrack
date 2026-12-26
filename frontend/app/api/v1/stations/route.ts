import { NextRequest, NextResponse } from "next/server";
import { getEngine } from "../../../../lib/server/railEngine";
import seedRaw from "../../../../lib/server/seed_snapshot.json";

export const dynamic = "force-dynamic";

export function GET(req: NextRequest) {
  const eng = getEngine();
  const sp = req.nextUrl.searchParams;
  const search = (sp.get("search") || "").trim().toLowerCase();
  const zone = sp.get("zone") || "";
  const division = sp.get("division") || "";
  const page = Math.max(1, parseInt(sp.get("page") || "1", 10) || 1);
  const pageSize = Math.min(10000, Math.max(1, parseInt(sp.get("pageSize") || "50", 10) || 50));

  let items = (seedRaw as { stations: any[] }).stations.map((s) => {
    const z = eng.zonesById.get(s.zone_id);
    const d = eng.divsById.get(s.division_id);
    return {
      code: s.code,
      name: s.name,
      latitude: s.latitude,
      longitude: s.longitude,
      zone: z?.code ?? "",
      zone_name: z?.name ?? "",
      division: d?.name ?? "",
      platform_count: s.platform_count,
      type: s.type,
      trains_served: (eng.stopsByStation.get(s.code) ?? []).length,
    };
  });
  if (search) {
    items = items.filter(
      (i) => i.code.toLowerCase().includes(search) || i.name.toLowerCase().includes(search),
    );
  }
  if (zone) items = items.filter((i) => i.zone === zone);
  if (division) items = items.filter((i) => i.division === division);
  const total = items.length;
  const start = (page - 1) * pageSize;
  return NextResponse.json({
    stations: items.slice(start, start + pageSize),
    total,
    page,
    pageSize,
  });
}
