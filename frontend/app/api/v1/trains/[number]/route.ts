import { NextResponse } from "next/server";
import { getEngine, shiftHhmm } from "../../../../../lib/server/railEngine";

export const dynamic = "force-dynamic";

export async function GET(
  _req: Request,
  { params }: { params: Promise<{ number: string }> },
) {
  const { number } = await params;
  const eng = getEngine();
  eng.ensureTick();
  const t = eng.trainsByNum.get(number);
  if (!t) return NextResponse.json({ detail: `Train ${number} not found` }, { status: 404 });

  const item = eng.serializeTrain(t);
  const lt = eng.live.get(number);
  const delay = item.delay_minutes;
  const stopRows = eng.stopsByTrain.get(number) ?? [];
  const stops = stopRows.map((s) => {
    const st = eng.stationsByCode.get(s.station_code);
    let state: "completed" | "next" | "upcoming" = "upcoming";
    if (lt) {
      if (lt.progress_km >= s.distance_km - 0.01) state = "completed";
      else if (s.distance_km <= lt.progress_km + 25) state = "next";
    }
    const eta_minutes =
      lt && s.distance_km > lt.progress_km && lt.speed_kmh > 0
        ? Math.round(((s.distance_km - lt.progress_km) / lt.speed_kmh) * 60)
        : null;
    return {
      sequence: s.sequence,
      station_code: s.station_code,
      station_name: st?.name ?? s.station_code,
      latitude: st?.latitude ?? 21.0,
      longitude: st?.longitude ?? 78.0,
      scheduled_arrival: s.scheduled_arrival,
      scheduled_departure: s.scheduled_departure,
      estimated_arrival: shiftHhmm(s.scheduled_arrival, delay),
      estimated_departure: shiftHhmm(s.scheduled_departure, delay),
      distance_km: s.distance_km,
      status: state,
      eta_minutes,
      delay_minutes: delay,
    };
  });
  const route = eng.routesByTrain.get(number);
  return NextResponse.json({
    ...item,
    stops,
    route: route?.points ?? [],
    route_source: route?.source ?? "schematic",
    trajectory: eng.observations.get(number) ?? [],
    telemetry: {
      current_location: item.current_location,
      speed_kmh: item.speed_kmh,
      heading: item.heading,
      delay_minutes: item.delay_minutes,
      route_progress: item.route_progress,
      progress_km: item.progress_km,
      total_km: item.total_km,
      data_freshness: item.data_freshness,
      last_updated: item.last_updated,
    },
  });
}
