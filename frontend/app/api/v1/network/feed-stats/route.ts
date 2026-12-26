import { NextResponse } from "next/server";
import { getEngine } from "../../../../../lib/server/railEngine";

export const dynamic = "force-dynamic";

export function GET() {
  const eng = getEngine();
  return NextResponse.json({
    snapshot: "2026.12.15",
    source: "RailGrid India open dataset (Datameet/official-roster stations + eRail train catalogue)",
    railgrid_station_codes: 9915,
    railgrid_geocoded: 9742,
    available: false,
    train_services: 17551,
    active_train_numbers: 15318,
    scheduled_friday: 13140,
    active_scheduled_friday: 11888,
    stations_in_db: eng.stationsByCode.size,
    simulated_trains: eng.trainsByNum.size,
    imported_at: null,
  });
}
