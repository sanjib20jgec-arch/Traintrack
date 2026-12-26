import { NextRequest, NextResponse } from "next/server";
import { getEngine } from "../../../../lib/server/railEngine";

export const dynamic = "force-dynamic";

type WeatherPayload = Record<string, unknown> & { fetched_at: string };
const weatherCache = globalThis as typeof globalThis & {
  __br3dWeatherCache?: Map<string, { at: number; payload: WeatherPayload }>;
};
if (!weatherCache.__br3dWeatherCache) weatherCache.__br3dWeatherCache = new Map();
const TTL_MS = 300_000;

export async function GET(req: NextRequest) {
  const station = req.nextUrl.searchParams.get("station") || "";
  const eng = getEngine();
  const st = station ? eng.stationsByCode.get(station) : undefined;
  if (station && !st) return NextResponse.json({ detail: `Station ${station} not found` }, { status: 404 });
  const latRaw = req.nextUrl.searchParams.get("lat");
  const lngRaw = req.nextUrl.searchParams.get("lng");
  const lat = st?.latitude ?? (latRaw === null ? Number.NaN : Number(latRaw));
  const lng = st?.longitude ?? (lngRaw === null ? Number.NaN : Number(lngRaw));
  if (!Number.isFinite(lat) || !Number.isFinite(lng) || lat < -90 || lat > 90 || lng < -180 || lng > 180) {
    return NextResponse.json({ detail: "Provide ?station=CODE or valid ?lat=&lng=" }, { status: 422 });
  }
  const baseUrl = process.env.BR3D_WEATHER_BASE_URL || "https://api.open-meteo.com/v1/forecast";
  let provider = "Open-Meteo";
  try { provider = new URL(baseUrl).hostname; } catch { /* keep display name */ }
  const base = { station: station || null, station_name: st?.name ?? null, lat, lng, provider };
  const enabled = ["1", "true", "yes"].includes((process.env.BR3D_WEATHER_ENABLED || "").toLowerCase());
  if (!enabled) {
    return NextResponse.json({
      ...base, status: "unconfigured",
      detail: "Weather layer disabled. Set BR3D_WEATHER_ENABLED=true to enable; no data is fabricated.",
    });
  }
  const key = `${lat.toFixed(2)}:${lng.toFixed(2)}`;
  const cache = weatherCache.__br3dWeatherCache!;
  const cached = cache.get(key);
  if (cached && Date.now() - cached.at < TTL_MS) {
    return NextResponse.json({ ...cached.payload, ...base, status: "ok" });
  }
  try {
    const url = new URL(baseUrl);
    url.searchParams.set("latitude", String(lat));
    url.searchParams.set("longitude", String(lng));
    url.searchParams.set("timezone", "Asia/Kolkata");
    url.searchParams.set("current", "temperature_2m,weather_code,wind_speed_10m,wind_direction_10m");
    const response = await fetch(url, { signal: AbortSignal.timeout(6000), cache: "no-store" });
    if (!response.ok) throw new Error(`HTTP ${response.status}`);
    const body = await response.json() as { current?: Record<string, unknown> };
    const current = body.current ?? {};
    const numericFields = ["temperature_2m", "weather_code", "wind_speed_10m", "wind_direction_10m"];
    if (numericFields.some((field) => typeof current[field] !== "number" || !Number.isFinite(current[field] as number))) {
      throw new Error("Invalid weather payload");
    }
    const payload: WeatherPayload = {
      ...base, status: "ok", observed_at: typeof current.time === "string" ? current.time : null,
      temperature_c: current.temperature_2m, weather_code: current.weather_code,
      wind_kmh: current.wind_speed_10m, wind_direction_deg: current.wind_direction_10m,
      fetched_at: new Date().toISOString(),
    };
    if (cache.size > 512) cache.clear();
    cache.set(key, { at: Date.now(), payload });
    return NextResponse.json(payload);
  } catch {
    return NextResponse.json({ detail: "Weather provider unavailable" }, { status: 502 });
  }
}
