export const INDIA_BOUNDS = {
  minLat: 6.0,
  maxLat: 37.5,
  minLng: 68.0,
  maxLng: 97.5,
  centerLat: 22.2,
  centerLng: 82.8,
} as const;

export const MIN_ZOOM = 0.8;
export const MAX_ZOOM = 18;

export interface ViewportState {
  centerLat: number;
  centerLng: number;
  zoom: number;
}

export const DEFAULT_VIEWPORT: ViewportState = {
  centerLat: INDIA_BOUNDS.centerLat,
  centerLng: INDIA_BOUNDS.centerLng,
  zoom: 1,
};

export interface ScreenPoint {
  x: number;
  y: number;
}

export interface GeoPoint {
  lat: number;
  lng: number;
}

export interface PickCandidate {
  x: number;
  y: number;
  priority?: number;
}

const COS_REF_LAT = Math.cos((22 * Math.PI) / 180);
const LNG_SPAN_SCALED = (INDIA_BOUNDS.maxLng - INDIA_BOUNDS.minLng) * COS_REF_LAT;
const LAT_SPAN = INDIA_BOUNDS.maxLat - INDIA_BOUNDS.minLat;
const FIT_PADDING = 0.9;

function computeScale(vp: ViewportState, width: number, height: number): number {
  const safeW = Math.max(width, 1);
  const safeH = Math.max(height, 1);
  const baseScale = FIT_PADDING * Math.min(safeW / LNG_SPAN_SCALED, safeH / LAT_SPAN);
  const safeZoom = Number.isFinite(vp.zoom) && vp.zoom > 0 ? vp.zoom : 1;
  return baseScale * safeZoom;
}

export function latLngToScreen(
  lat: number,
  lng: number,
  vp: ViewportState,
  width: number,
  height: number,
): ScreenPoint {
  const scale = computeScale(vp, width, height);
  return {
    x: width / 2 + (lng - vp.centerLng) * COS_REF_LAT * scale,
    y: height / 2 - (lat - vp.centerLat) * scale,
  };
}

export function screenToLatLng(
  x: number,
  y: number,
  vp: ViewportState,
  width: number,
  height: number,
): GeoPoint {
  const scale = computeScale(vp, width, height);
  return {
    lat: vp.centerLat - (y - height / 2) / scale,
    lng: vp.centerLng + (x - width / 2) / (COS_REF_LAT * scale),
  };
}

function clamp(value: number, min: number, max: number, fallback: number): number {
  if (!Number.isFinite(value)) return fallback;
  return Math.min(max, Math.max(min, value));
}

export function clampViewport(vp: ViewportState): ViewportState {
  return {
    centerLat: clamp(
      vp.centerLat,
      INDIA_BOUNDS.minLat,
      INDIA_BOUNDS.maxLat,
      INDIA_BOUNDS.centerLat,
    ),
    centerLng: clamp(
      vp.centerLng,
      INDIA_BOUNDS.minLng,
      INDIA_BOUNDS.maxLng,
      INDIA_BOUNDS.centerLng,
    ),
    zoom: clamp(vp.zoom, MIN_ZOOM, MAX_ZOOM, 1),
  };
}

export function pickNearest<C extends PickCandidate>(
  x: number,
  y: number,
  candidates: readonly C[],
  radiusPx: number,
): C | null {
  if (!(radiusPx >= 0) || !Number.isFinite(radiusPx)) return null;

  let best: C | null = null;
  let bestPriority = -Infinity;
  let bestDistSq = Infinity;
  const maxDistSq = radiusPx * radiusPx;

  for (const candidate of candidates) {
    const dx = candidate.x - x;
    const dy = candidate.y - y;
    const distSq = dx * dx + dy * dy;
    if (!(distSq <= maxDistSq)) continue;

    const priority = candidate.priority ?? 0;
    if (
      best === null ||
      priority > bestPriority ||
      (priority === bestPriority && distSq < bestDistSq)
    ) {
      best = candidate;
      bestPriority = priority;
      bestDistSq = distSq;
    }
  }

  return best;
}
