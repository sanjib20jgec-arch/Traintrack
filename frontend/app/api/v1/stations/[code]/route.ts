import { NextResponse } from "next/server";
import { getEngine, shiftHhmm } from "../../../../../lib/server/railEngine";

export const dynamic = "force-dynamic";

export async function GET(
  _req: Request,
  { params }: { params: Promise<{ code: string }> },
) {
  const { code } = await params;
  const eng = getEngine();
  eng.ensureTick();
  const st = eng.stationsByCode.get(code);
  if (!st) return NextResponse.json({ detail: `Station ${code} not found` }, { status: 404 });

  const z = eng.zonesById.get(st.zone_id);
  const d = eng.divsById.get(st.division_id);
  const stopRows = eng.stopsByStation.get(code) ?? [];

  const arrivals: any[] = [];
  const departures: any[] = [];
  for (const s of stopRows) {
    const t = eng.trainsByNum.get(s.train_number);
    if (!t) continue;
    const lt = eng.live.get(s.train_number);
    const delay = lt ? Math.round(lt.delay_minutes) : 0;
    const reached = Boolean(lt && lt.progress_km >= s.distance_km - 0.01);
    const eta =
      lt && !reached && lt.speed_kmh > 0
        ? Math.round(((s.distance_km - lt.progress_km) / lt.speed_kmh) * 60)
        : null;
    const entry = {
      train_number: s.train_number,
      train_name: t.train_name,
      category: t.category,
      origin: t.origin_station_code,
      destination: t.destination_station_code,
      scheduled_arrival: s.scheduled_arrival,
      scheduled_departure: s.scheduled_departure,
      estimated_arrival: shiftHhmm(s.scheduled_arrival, delay),
      estimated_departure: shiftHhmm(s.scheduled_departure, delay),
      delay_minutes: delay,
      eta_minutes: eta,
      status: reached ? "completed" : eta !== null && eta < 60 ? "next" : "upcoming",
      current_location: lt ? { lat: lt.lat, lng: lt.lng } : null,
    };
    if (s.station_code !== t.origin_station_code) arrivals.push(entry);
    if (s.station_code !== t.destination_station_code) departures.push(entry);
  }

  const upcomingFirst = (list: any[]) =>
    [...list].sort(
      (a, b) =>
        Number(a.status === "completed") - Number(b.status === "completed") ||
        Number(a.eta_minutes === null) - Number(b.eta_minutes === null) ||
        (a.eta_minutes ?? 0) - (b.eta_minutes ?? 0),
    );

  const arrSorted = upcomingFirst(arrivals);
  const depSorted = upcomingFirst(departures);
  return NextResponse.json({
    code: st.code,
    name: st.name,
    latitude: st.latitude,
    longitude: st.longitude,
    zone: z?.code ?? "",
    zone_name: z?.name ?? "",
    division: d?.name ?? "",
    platform_count: st.platform_count,
    type: st.type,
    arriving_trains: arrSorted,
    departing_trains: depSorted,
    next_arrivals: arrSorted.slice(0, 5),
    next_departures: depSorted.slice(0, 5),
  });
}
