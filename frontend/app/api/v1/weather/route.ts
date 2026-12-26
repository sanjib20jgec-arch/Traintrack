import { NextRequest, NextResponse } from "next/server";
import { getEngine } from "../../../../lib/server/railEngine";

export const dynamic = "force-dynamic";

export async function GET(req: NextRequest) {
  const station = req.nextUrl.searchParams.get("station") || "";
  const eng = getEngine();
  const st = station ? eng.stationsByCode.get(station) : undefined;
  if (station && !st) {
    return NextResponse.json({ detail: `Station ${station} not found` }, { status: 404 });
  }
  const lat = st?.latitude ?? parseFloat(req.nextUrl.searchParams.get("lat") || "");
  const lng = st?.longitude ?? parseFloat(req.nextUrl.searchParams.get("lng") || "");
  if (Number.isNaN(lat) || Number.isNaN(lng)) {
    return NextResponse.json({ detail: "Provide ?station=CODE or ?lat=&lng=" }, { status: 422 });
  }
  const base = {
    station: station || null,
    station_name: st?.name ?? null,
    lat,
    lng,
    provider: "Open-Meteo",
  };
  if (process.env.BR3D_WEATHER_ENABLED !== "true") {
    return NextResponse.json({
      ...base,
      status: "unconfigured",
      detail: "Weather layer disabled. Set BR3D_WEATHER_ENABLED=true to enable via Open-Meteo.",
    });
  }
  try {
    const url =
      `https://api.open-meteo.com/v1/forecast?latitude=${lat}&longitude=${lng}` +
      `&timezone=Asia/Kolkata&current=temperature_2m,weather_code,wind_speed_10m,wind_direction_10m`;
    const r = await fetch(url, { signal: AbortSignal.timeout(5000) });
    if (!r.ok) throw new Error(`HTTP ${r.status}`);
    const body = (await r.json()) as { current?: Record<string, unknown> };
    const cur = body.current ?? {};
    return NextResponse.json({
      ...base,
      status: "ok",
      observed_at: cur.time ?? null,
      temperature_c: cur.temperature_2m ?? null,
      weather_code: cur.weather_code ?? null,
      wind_kmh: cur.wind_speed_10m ?? null,
      wind_direction_deg: cur.wind_direction_10m ?? null,
      fetched_at: new Date().toISOString(),
    });
  } catch {
    return NextResponse.json({ detail: "Weather provider unavailable" }, { status: 502 });
  }
}
