"use client";

import { useCallback, useEffect, useRef } from "react";
import {
  clampViewport,
  DEFAULT_VIEWPORT,
  INDIA_BOUNDS,
  latLngToScreen,
  pickNearest,
  screenToLatLng,
  type PickCandidate,
  type ViewportState,
} from "../../lib/indiaProjection";
import type { Analytics, LatLng, RouteGeometry, StationListItem, ZoneInfo } from "../../lib/types";
import { DEFAULT_MAP_PALETTE, readMapPalette, routeStrokeColor, type MapPalette } from "../../lib/mapTheme";
import { useI18n } from "../I18nProvider";

export interface MapSettings {
  routes: boolean;
  stations: boolean;
  labels: boolean;
  boundary: boolean;
  zoneExtents: boolean;
  heatmaps: boolean;
  followSelected: boolean;
}

interface Props {
  routes: RouteGeometry[];
  stations: StationListItem[];
  zones: ZoneInfo[];
  analytics?: Analytics | null;
  positions: Map<string, LatLng>;
  headings: Map<string, number | null>;
  /** train_number -> delay minutes; null means unknown, not on-time. */
  delays: Map<string, number | null>;
  selectedTrain: string | null;
  selectedStation: string | null;
  replayPosition: (LatLng & { train_number: string }) | null;
  focusSignal: number;
  settings: MapSettings;
  onSelectTrain: (n: string) => void;
  onSelectStation: (c: string) => void;
}

interface HitCandidate extends PickCandidate {
  kind: "train" | "station";
  id: string;
}

type Ring = [number, number][]; // [lng, lat][]

function extractPolygonRings(geojson: unknown): Ring[] {
  const rings: Ring[] = [];
  if (!geojson || typeof geojson !== "object") return rings;
  const fc = geojson as { type?: string; features?: unknown[]; geometry?: unknown };

  const pushGeometry = (geom: unknown) => {
    if (!geom || typeof geom !== "object") return;
    const g = geom as { type?: string; coordinates?: unknown };
    if (g.type === "Polygon" && Array.isArray(g.coordinates)) {
      for (const ring of g.coordinates) {
        if (Array.isArray(ring) && ring.length >= 3) rings.push(ring as Ring);
      }
    } else if (g.type === "MultiPolygon" && Array.isArray(g.coordinates)) {
      for (const poly of g.coordinates) {
        if (!Array.isArray(poly)) continue;
        for (const ring of poly) {
          if (Array.isArray(ring) && ring.length >= 3) rings.push(ring as Ring);
        }
      }
    }
  };

  if (fc.type === "FeatureCollection" && Array.isArray(fc.features)) {
    for (const feat of fc.features) {
      if (feat && typeof feat === "object") {
        pushGeometry((feat as { geometry?: unknown }).geometry);
      }
    }
  } else if (fc.type === "Feature") {
    pushGeometry(fc.geometry);
  } else {
    pushGeometry(geojson);
  }
  return rings;
}

function drawChevron(
  ctx: CanvasRenderingContext2D,
  x: number,
  y: number,
  headingDeg: number,
  size: number,
  fill: string,
  isSelected: boolean,
  palette: MapPalette,
  delayed = false,
) {
  ctx.save();
  ctx.translate(x, y);
  ctx.rotate((headingDeg * Math.PI) / 180);

  if (isSelected) {
    ctx.beginPath();
    ctx.arc(0, 0, size * 1.45, 0, Math.PI * 2);
    ctx.globalAlpha = 0.2;
    ctx.fillStyle = palette.amber;
    ctx.fill();
    ctx.globalAlpha = 0.85;
    ctx.lineWidth = 1.5;
    ctx.strokeStyle = palette.amber;
    ctx.stroke();
    ctx.globalAlpha = 1;
  }

  ctx.beginPath();
  ctx.moveTo(0, -size);
  ctx.lineTo(size * 0.72, size * 0.75);
  ctx.lineTo(0, size * 0.35);
  ctx.lineTo(-size * 0.72, size * 0.75);
  ctx.closePath();

  ctx.fillStyle = fill;
  ctx.fill();
  ctx.lineWidth = isSelected ? 2 : 1.4;
  ctx.strokeStyle = isSelected ? palette.text : palette.outline;
  ctx.stroke();
  if (delayed) {
    // A dashed outline keeps delay status distinguishable without relying on red.
    ctx.setLineDash([2, 2]);
    ctx.lineWidth = 1.2;
    ctx.strokeStyle = palette.text;
    ctx.strokeRect(-size * 1.15, -size * 1.15, size * 2.3, size * 2.3);
    ctx.setLineDash([]);
  }
  ctx.restore();
}

export default function IndiaVectorMap(p: Props) {
  const { t } = useI18n();
  const hostRef = useRef<HTMLDivElement>(null);
  const canvasRef = useRef<HTMLCanvasElement>(null);

  const sizeRef = useRef<{ width: number; height: number; dpr: number }>({
    width: 800,
    height: 600,
    dpr: 1,
  });

  const vpRef = useRef<ViewportState>({ ...DEFAULT_VIEWPORT });
  const flyTargetRef = useRef<ViewportState | null>(null);
  const boundaryRingsRef = useRef<Ring[]>([]);

  // Live LERP state for train positions
  const targetPosRef = useRef<Map<string, LatLng>>(new Map());
  const displayPosRef = useRef<Map<string, LatLng>>(new Map());
  const prevFollowPosRef = useRef<LatLng | null>(null);

  // Latest props in refs for rAF loop & event handlers
  const propsRef = useRef(p);
  useEffect(() => { propsRef.current = p; }, [p]);
  const renderDirtyRef = useRef(true);
  const renderRequestRef = useRef<() => void>(() => {});
  const reducedMotionRef = useRef(false);
  const paletteRef = useRef<MapPalette>(DEFAULT_MAP_PALETTE);

  useEffect(() => {
    const updatePalette = () => {
      paletteRef.current = readMapPalette(document.documentElement);
      renderDirtyRef.current = true;
      renderRequestRef.current();
    };
    updatePalette();
    const observer = new MutationObserver(updatePalette);
    observer.observe(document.documentElement, { attributes: true, attributeFilter: ["data-theme"] });
    return () => observer.disconnect();
  }, []);

  useEffect(() => {
    renderDirtyRef.current = true;
    renderRequestRef.current();
  }, [p.settings, p.routes, p.stations, p.zones, p.headings, p.delays,
    p.selectedTrain, p.selectedStation]);

  // Drag / touch gesture state
  const dragRef = useRef<{
    active: boolean;
    startX: number;
    startY: number;
    startVp: ViewportState;
    moved: number;
  }>({
    active: false,
    startX: 0,
    startY: 0,
    startVp: { ...DEFAULT_VIEWPORT },
    moved: 0,
  });

  const pinchRef = useRef<{
    active: boolean;
    startDist: number;
    startZoom: number;
  }>({
    active: false,
    startDist: 0,
    startZoom: 1,
  });

  useEffect(() => {
    const query = window.matchMedia("(prefers-reduced-motion: reduce)");
    const update = () => {
      reducedMotionRef.current = query.matches;
      renderDirtyRef.current = true;
      renderRequestRef.current();
    };
    update();
    query.addEventListener("change", update);
    return () => query.removeEventListener("change", update);
  }, []);

  // Fetch /india.geojson on mount
  useEffect(() => {
    let cancelled = false;
    (async () => {
      try {
        const res = await fetch("/india.geojson");
        if (!res.ok) return;
        const data = await res.json();
        if (cancelled) return;
        boundaryRingsRef.current = extractPolygonRings(data);
        renderDirtyRef.current = true;
        renderRequestRef.current();
      } catch {
        // Boundary overlay is optional
      }
    })();
    return () => {
      cancelled = true;
    };
  }, []);

  // Sync incoming live positions + replay override into targetPosRef
  useEffect(() => {
    const nextTargets = targetPosRef.current;
    p.positions.forEach((pos, num) => {
      nextTargets.set(num, pos);
      if (!displayPosRef.current.has(num)) {
        displayPosRef.current.set(num, { ...pos });
      }
    });
    // Remove trains no longer present (unless it's the active replay train)
    nextTargets.forEach((_v, num) => {
      if (!p.positions.has(num) && p.replayPosition?.train_number !== num) {
        nextTargets.delete(num);
        displayPosRef.current.delete(num);
      }
    });
    if (p.replayPosition) {
      const rp = { lat: p.replayPosition.lat, lng: p.replayPosition.lng };
      nextTargets.set(p.replayPosition.train_number, rp);
      if (!displayPosRef.current.has(p.replayPosition.train_number)) {
        displayPosRef.current.set(p.replayPosition.train_number, { ...rp });
      }
    }
    renderDirtyRef.current = true;
    renderRequestRef.current();
  }, [p.positions, p.replayPosition]);

  // Fly/pan to selected train or station on focusSignal
  const lastFocusRef = useRef<number>(0);
  useEffect(() => {
    if (p.focusSignal === lastFocusRef.current) return;
    lastFocusRef.current = p.focusSignal;
    renderDirtyRef.current = true;
    renderRequestRef.current();

    if (p.selectedTrain) {
      const pos =
        targetPosRef.current.get(p.selectedTrain) ??
        displayPosRef.current.get(p.selectedTrain);
      if (pos) {
        flyTargetRef.current = clampViewport({
          centerLat: pos.lat,
          centerLng: pos.lng,
          zoom: Math.max(vpRef.current.zoom, 4.5),
        });
        prevFollowPosRef.current = null;
        return;
      }
    }

    if (p.selectedStation) {
      const st = p.stations.find((s) => s.code === p.selectedStation);
      if (st) {
        flyTargetRef.current = clampViewport({
          centerLat: st.latitude,
          centerLng: st.longitude,
          zoom: Math.max(vpRef.current.zoom, 5.5),
        });
      }
    }
  }, [p.focusSignal, p.selectedTrain, p.selectedStation, p.stations]);

  // Reset follow anchor when selectedTrain or followSelected changes
  useEffect(() => {
    if (!p.settings.followSelected || !p.selectedTrain) {
      prevFollowPosRef.current = null;
      return;
    }
    const pos =
      displayPosRef.current.get(p.selectedTrain) ??
      targetPosRef.current.get(p.selectedTrain);
    if (pos) {
      prevFollowPosRef.current = { ...pos };
    }
  }, [p.selectedTrain, p.settings.followSelected]);

  // ResizeObserver for crisp High-DPI canvas sizing
  useEffect(() => {
    const host = hostRef.current;
    const canvas = canvasRef.current;
    if (!host || !canvas) return;

    const updateSize = () => {
      const rect = host.getBoundingClientRect();
      const width = Math.max(1, Math.floor(rect.width));
      const height = Math.max(1, Math.floor(rect.height));
      const dpr = Math.min(window.devicePixelRatio || 1, 3);
      sizeRef.current = { width, height, dpr };
      canvas.width = Math.round(width * dpr);
      canvas.height = Math.round(height * dpr);
      canvas.style.width = `${width}px`;
      canvas.style.height = `${height}px`;
      renderDirtyRef.current = true;
      renderRequestRef.current();
    };

    updateSize();
    const ro = new ResizeObserver(updateSize);
    ro.observe(host);
    window.addEventListener("resize", updateSize);
    return () => {
      ro.disconnect();
      window.removeEventListener("resize", updateSize);
    };
  }, []);

  // Main render & LERP animation loop
  useEffect(() => {
    let raf = 0;

    const drawFrame = () => {
      raf = 0;

      const canvas = canvasRef.current;
      if (!canvas) return;
      const ctx = canvas.getContext("2d");
      if (!ctx) return;

      const { width, height, dpr } = sizeRef.current;
      const curProps = propsRef.current;
      const settings = curProps.settings;
      const palette = paletteRef.current;
      let animating = false;

      // 1. Update fly-to viewport animation if active
      if (flyTargetRef.current) {
        const tgt = flyTargetRef.current;
        const vp = vpRef.current;
        if (reducedMotionRef.current) {
          vpRef.current = tgt;
          flyTargetRef.current = null;
        } else {
          animating = true;
          const nextLat = vp.centerLat + (tgt.centerLat - vp.centerLat) * 0.16;
          const nextLng = vp.centerLng + (tgt.centerLng - vp.centerLng) * 0.16;
          const nextZoom = vp.zoom + (tgt.zoom - vp.zoom) * 0.16;
          vpRef.current = clampViewport({ centerLat: nextLat, centerLng: nextLng, zoom: nextZoom });
          if (
            Math.abs(tgt.centerLat - nextLat) < 0.005 &&
            Math.abs(tgt.centerLng - nextLng) < 0.005 &&
            Math.abs(tgt.zoom - nextZoom) < 0.01
          ) {
            vpRef.current = tgt;
            flyTargetRef.current = null;
          }
        }
      }

      // 2. LERP train display positions toward targets
      targetPosRef.current.forEach((tgt, num) => {
        const cur = displayPosRef.current.get(num);
        if (!cur) {
          displayPosRef.current.set(num, { ...tgt });
          animating = !reducedMotionRef.current;
          return;
        }
        const dLat = tgt.lat - cur.lat;
        const dLng = tgt.lng - cur.lng;
        if (reducedMotionRef.current || (Math.abs(dLat) < 0.000001 && Math.abs(dLng) < 0.000001)) {
          displayPosRef.current.set(num, { ...tgt });
          return;
        }
        animating = true;
        displayPosRef.current.set(num, {
          lat: cur.lat + dLat * 0.12,
          lng: cur.lng + dLng * 0.12,
        });
      });

      // 3. Continuous followSelected tracking (only when zoomed in and not dragging/pinching/flying)
      if (
        settings.followSelected &&
        !reducedMotionRef.current &&
        curProps.selectedTrain &&
        !dragRef.current.active &&
        !pinchRef.current.active &&
        !flyTargetRef.current &&
        vpRef.current.zoom >= 2.0
      ) {
        const fp = displayPosRef.current.get(curProps.selectedTrain);
        if (fp) {
          if (prevFollowPosRef.current) {
            const dLat = fp.lat - prevFollowPosRef.current.lat;
            const dLng = fp.lng - prevFollowPosRef.current.lng;
            if (Math.abs(dLat) > 1e-7 || Math.abs(dLng) > 1e-7) {
              animating = true;
              vpRef.current = clampViewport({
                ...vpRef.current,
                centerLat: vpRef.current.centerLat + dLat,
                centerLng: vpRef.current.centerLng + dLng,
              });
            }
          }
          prevFollowPosRef.current = { ...fp };
        }
      } else {
        prevFollowPosRef.current = null;
      }

      const vp = vpRef.current;

      // Begin drawing
      ctx.setTransform(dpr, 0, 0, dpr, 0, 0);

      // Background: dark command-center radar backdrop
      const bgGrad = ctx.createRadialGradient(
        width * 0.5,
        height * 0.5,
        Math.min(width, height) * 0.08,
        width * 0.5,
        height * 0.5,
        Math.max(width, height) * 0.75,
      );
      bgGrad.addColorStop(0, palette.backgroundCenter);
      bgGrad.addColorStop(1, palette.background);
      ctx.fillStyle = bgGrad;
      ctx.fillRect(0, 0, width, height);

      // 4. Radar graticule (lat/lng grid)
      const stepDeg = vp.zoom >= 6 ? 1 : vp.zoom >= 3 ? 2 : 5;
      const topLeft = screenToLatLng(0, 0, vp, width, height);
      const botRight = screenToLatLng(width, height, vp, width, height);
      const minLatGrid = Math.floor(Math.max(-10, botRight.lat) / stepDeg) * stepDeg;
      const maxLatGrid = Math.ceil(Math.min(50, topLeft.lat) / stepDeg) * stepDeg;
      const minLngGrid = Math.floor(Math.max(55, topLeft.lng) / stepDeg) * stepDeg;
      const maxLngGrid = Math.ceil(Math.min(110, botRight.lng) / stepDeg) * stepDeg;

      ctx.save();
      ctx.lineWidth = 1;
      ctx.strokeStyle = palette.grid;
      ctx.fillStyle = palette.muted;
      ctx.font = "10px ui-monospace, SFMono-Regular, Menlo, monospace";

      ctx.beginPath();
      for (let lat = minLatGrid; lat <= maxLatGrid; lat += stepDeg) {
        const pt = latLngToScreen(lat, vp.centerLng, vp, width, height);
        ctx.moveTo(0, pt.y);
        ctx.lineTo(width, pt.y);
        if (pt.y > 14 && pt.y < height - 14) {
          ctx.fillText(`${lat}°N`, 8, pt.y - 3);
        }
      }
      for (let lng = minLngGrid; lng <= maxLngGrid; lng += stepDeg) {
        const pt = latLngToScreen(vp.centerLat, lng, vp, width, height);
        ctx.moveTo(pt.x, 0);
        ctx.lineTo(pt.x, height);
        if (pt.x > 28 && pt.x < width - 36) {
          ctx.fillText(`${lng}°E`, pt.x + 3, 14);
        }
      }
      ctx.stroke();

      // Subtle radar range rings centered on India's geographic center
      const indiaCenter = latLngToScreen(
        INDIA_BOUNDS.centerLat,
        INDIA_BOUNDS.centerLng,
        vp,
        width,
        height,
      );
      const refOuter = latLngToScreen(
        INDIA_BOUNDS.centerLat + 10,
        INDIA_BOUNDS.centerLng,
        vp,
        width,
        height,
      );
      const ringUnit = Math.abs(indiaCenter.y - refOuter.y);
      ctx.strokeStyle = palette.grid;
      ctx.setLineDash([4, 6]);
      for (const mult of [0.5, 1, 1.5]) {
        ctx.beginPath();
        ctx.arc(indiaCenter.x, indiaCenter.y, ringUnit * mult, 0, Math.PI * 2);
        ctx.stroke();
      }
      ctx.setLineDash([]);
      ctx.restore();

      // 5. India silhouette fill + glowing cyan border
      if (settings.boundary && boundaryRingsRef.current.length > 0) {
        ctx.save();
        ctx.beginPath();
        for (const ring of boundaryRingsRef.current) {
          for (let i = 0; i < ring.length; i++) {
            const [lng, lat] = ring[i];
            const pt = latLngToScreen(lat, lng, vp, width, height);
            if (i === 0) ctx.moveTo(pt.x, pt.y);
            else ctx.lineTo(pt.x, pt.y);
          }
          ctx.closePath();
        }
        ctx.globalAlpha = 0.065;
        ctx.fillStyle = palette.accent;
        ctx.fill();
        ctx.globalAlpha = 1;
        ctx.shadowColor = palette.accent;
        ctx.shadowBlur = 10;
        ctx.lineWidth = 2;
        ctx.strokeStyle = palette.accent;
        ctx.stroke();
        ctx.restore();
      }

      // 6. Optional indicative zone hulls
      if (settings.zoneExtents && curProps.zones.length > 0) {
        curProps.zones.forEach((z, zi) => {
          if (!z.extent || z.extent.length < 3) return;
          const color = palette.zoneColors[zi % palette.zoneColors.length];
          ctx.save();
          ctx.beginPath();
          for (let i = 0; i < z.extent.length; i++) {
            const [lng, lat] = z.extent[i];
            const pt = latLngToScreen(lat, lng, vp, width, height);
            if (i === 0) ctx.moveTo(pt.x, pt.y);
            else ctx.lineTo(pt.x, pt.y);
          }
          ctx.closePath();
          ctx.globalAlpha = 0.08;
          ctx.fillStyle = color;
          ctx.fill();
          ctx.globalAlpha = 0.48;
          ctx.lineWidth = 1.5;
          ctx.strokeStyle = color;
          ctx.stroke();
          ctx.restore();
        });
      }

      // 6b. Optional delay heatmap. Values come from the analytics API; the
      // layer is off by default and never invents a congestion value.
      if (settings.heatmaps && curProps.analytics?.delay_heatmap) {
        const heatByZone = new Map(curProps.analytics.delay_heatmap.map((h) => [h.zone, h]));
        curProps.zones.forEach((z) => {
          const heat = heatByZone.get(z.code);
          if (!heat || z.extent.length < 3) return;
          ctx.save();
          ctx.beginPath();
          z.extent.forEach(([lng, lat], i) => {
            const pt = latLngToScreen(lat, lng, vp, width, height);
            if (i === 0) ctx.moveTo(pt.x, pt.y); else ctx.lineTo(pt.x, pt.y);
          });
          ctx.closePath();
          ctx.globalAlpha = heat.intensity === "high" ? 0.28 : heat.intensity === "medium" ? 0.17 : 0.08;
          ctx.fillStyle = heat.intensity === "high" ? palette.red : heat.intensity === "medium" ? palette.amber : palette.green;
          ctx.fill();
          ctx.restore();
        });
        curProps.analytics.bottleneck_stations?.forEach((station) => {
          if (station.latitude == null || station.longitude == null) return;
          const pt = latLngToScreen(station.latitude, station.longitude, vp, width, height);
          if (pt.x < 0 || pt.x > width || pt.y < 0 || pt.y > height) return;
          ctx.save();
          ctx.globalAlpha = 0.22;
          ctx.fillStyle = station.delayed_trains > 0 ? palette.red : palette.amber;
          ctx.beginPath();
          ctx.arc(pt.x, pt.y, 8 + Math.min(18, station.delayed_trains * 2), 0, Math.PI * 2);
          ctx.fill();
          ctx.restore();
        });
      }

      // 7. Color-coded route polylines (non-selected first, selected on top)
      if (settings.routes && curProps.routes.length > 0) {
        let selectedRoute: RouteGeometry | null = null;
        for (const r of curProps.routes) {
          if (r.points.length < 2) continue;
          if (r.train_number === curProps.selectedTrain) {
            selectedRoute = r;
            continue;
          }
          ctx.save();
          ctx.beginPath();
          for (let i = 0; i < r.points.length; i++) {
            const [lng, lat] = r.points[i];
            const pt = latLngToScreen(lat, lng, vp, width, height);
            if (i === 0) ctx.moveTo(pt.x, pt.y);
            else ctx.lineTo(pt.x, pt.y);
          }
          ctx.strokeStyle = routeStrokeColor(r.source, palette);
          ctx.globalAlpha = 0.38;
          ctx.lineWidth = 1.5;
          ctx.lineJoin = "round";
          ctx.stroke();
          ctx.restore();
        }

        if (selectedRoute) {
          ctx.save();
          ctx.beginPath();
          for (let i = 0; i < selectedRoute.points.length; i++) {
            const [lng, lat] = selectedRoute.points[i];
            const pt = latLngToScreen(lat, lng, vp, width, height);
            if (i === 0) ctx.moveTo(pt.x, pt.y);
            else ctx.lineTo(pt.x, pt.y);
          }
          ctx.strokeStyle = routeStrokeColor(selectedRoute.source, palette);
          ctx.globalAlpha = 0.95;
          ctx.lineWidth = 3.5;
          ctx.lineJoin = "round";
          ctx.shadowColor = routeStrokeColor(selectedRoute.source, palette);
          ctx.shadowBlur = 8;
          ctx.stroke();
          ctx.restore();
        }
      }

      // 8. Station dots + zoom-gated code labels
      if (settings.stations && curProps.stations.length > 0) {
        const dotRadius = vp.zoom >= 3.5 ? 3.5 : 2.5;
        const showStationLabels = settings.labels && vp.zoom >= 2.2;
        const visibleForLabels: { code: string; x: number; y: number; distSq: number }[] = [];
        let selectedStPt: { code: string; x: number; y: number } | null = null;

        ctx.save();
        ctx.beginPath();
        for (const s of curProps.stations) {
          const pt = latLngToScreen(s.latitude, s.longitude, vp, width, height);
          if (pt.x < -20 || pt.x > width + 20 || pt.y < -20 || pt.y > height + 20) continue;

          if (s.code === curProps.selectedStation) {
            selectedStPt = { code: s.code, x: pt.x, y: pt.y };
            continue;
          }

          ctx.moveTo(pt.x + dotRadius, pt.y);
          ctx.arc(pt.x, pt.y, dotRadius, 0, Math.PI * 2);

          if (showStationLabels) {
            const dx = pt.x - width * 0.5;
            const dy = pt.y - height * 0.5;
            visibleForLabels.push({ code: s.code, x: pt.x, y: pt.y, distSq: dx * dx + dy * dy });
          }
        }
        ctx.fillStyle = palette.station;
        ctx.fill();
        if (vp.zoom >= 2.5) {
          ctx.lineWidth = 1;
          ctx.strokeStyle = palette.outline;
          ctx.stroke();
        }

        // Draw zoom-gated station code labels (capped + grid-deconflicted)
        if (showStationLabels && visibleForLabels.length > 0) {
          visibleForLabels.sort((a, b) => a.distSq - b.distSq);
          ctx.font = "10px ui-sans-serif, system-ui, sans-serif";
          ctx.textAlign = "center";
          ctx.textBaseline = "bottom";
          const occupied = new Set<string>();
          let drawn = 0;
          for (const st of visibleForLabels) {
            if (drawn >= 150) break;
            const cell = `${Math.round(st.x / 42)}:${Math.round(st.y / 18)}`;
            if (occupied.has(cell)) continue;
            occupied.add(cell);
            drawn++;

            ctx.fillStyle = palette.labelBackground;
            const tw = ctx.measureText(st.code).width + 6;
            ctx.fillRect(st.x - tw / 2, st.y - 17, tw, 12);
            ctx.fillStyle = palette.text;
            ctx.fillText(st.code, st.x, st.y - 6);
          }
        }

        // Selected station highlight on top
        if (selectedStPt) {
          ctx.beginPath();
          ctx.arc(selectedStPt.x, selectedStPt.y, 7.5, 0, Math.PI * 2);
          ctx.fillStyle = palette.amber;
          ctx.fill();
          ctx.lineWidth = 2;
          ctx.strokeStyle = palette.outline;
          ctx.stroke();

          if (settings.labels) {
            ctx.font = "bold 11px ui-sans-serif, system-ui, sans-serif";
            ctx.textAlign = "center";
            ctx.textBaseline = "bottom";
            const tw = ctx.measureText(selectedStPt.code).width + 8;
            ctx.fillStyle = palette.labelBackground;
            ctx.fillRect(selectedStPt.x - tw / 2, selectedStPt.y - 24, tw, 15);
            ctx.fillStyle = palette.amber;
            ctx.fillText(selectedStPt.code, selectedStPt.x, selectedStPt.y - 11);
          }
        }
        ctx.restore();
      }

      // 9. LERP-animated directional train chevrons/markers
      const baseSize = vp.zoom >= 4 ? 9.5 : vp.zoom >= 2 ? 8 : 6.8;
      let selectedTrainDraw: { num: string; x: number; y: number; heading: number; delayed: boolean } | null = null;
      const labelTrains: { num: string; x: number; y: number; selected: boolean }[] = [];

      displayPosRef.current.forEach((pos, num) => {
        const pt = latLngToScreen(pos.lat, pos.lng, vp, width, height);
        if (pt.x < -24 || pt.x > width + 24 || pt.y < -24 || pt.y > height + 24) return;

        const headingValue = curProps.headings.get(num);
        const heading = typeof headingValue === "number" ? headingValue : 0;
        const delay = curProps.delays.get(num);
        const delayKnown = typeof delay === "number";
        const delayed = typeof delay === "number" && delay >= 30;
        if (num === curProps.selectedTrain) {
          selectedTrainDraw = { num, x: pt.x, y: pt.y, heading, delayed };
          return;
        }

        const fill = !delayKnown ? palette.muted : delayed ? palette.red : palette.orange;
        drawChevron(ctx, pt.x, pt.y, heading, baseSize, fill, false, palette, delayed);

        if (settings.labels && vp.zoom >= 2.0) {
          labelTrains.push({ num, x: pt.x, y: pt.y, selected: false });
        }
      });

      // Draw selected train chevron on top
      if (selectedTrainDraw) {
        const st = selectedTrainDraw as { num: string; x: number; y: number; heading: number; delayed: boolean };
        drawChevron(ctx, st.x, st.y, st.heading, baseSize + 2.5, palette.amber, true, palette, st.delayed);
        if (settings.labels) {
          labelTrains.push({ num: st.num, x: st.x, y: st.y, selected: true });
        }
      }

      // Train number labels
      if (labelTrains.length > 0) {
        ctx.save();
        ctx.textAlign = "center";
        ctx.textBaseline = "bottom";
        const occupied = new Set<string>();
        for (const lt of labelTrains) {
          if (!lt.selected) {
            const cell = `${Math.round(lt.x / 52)}:${Math.round(lt.y / 20)}`;
            if (occupied.has(cell)) continue;
            occupied.add(cell);
          }
          ctx.font = lt.selected
            ? "bold 11px ui-sans-serif, system-ui, sans-serif"
            : "bold 10px ui-sans-serif, system-ui, sans-serif";
          const tw = ctx.measureText(lt.num).width + 8;
          const yOff = lt.selected ? 16 : 13;
          ctx.fillStyle = palette.labelBackground;
          ctx.fillRect(lt.x - tw / 2, lt.y - yOff - 13, tw, 14);
          ctx.fillStyle = lt.selected ? palette.amber : palette.text;
          ctx.fillText(lt.num, lt.x, lt.y - yOff);
        }
        ctx.restore();
      }

      const dirty = renderDirtyRef.current;
      renderDirtyRef.current = false;
      const schedule = () => {
        if (!raf) raf = requestAnimationFrame(drawFrame);
      };
      renderRequestRef.current = schedule;
      // Settle-then-stop: no perpetual rAF loop while the map is idle.
      if (animating || dirty) schedule();
    };

    renderRequestRef.current = () => {
      if (!raf) raf = requestAnimationFrame(drawFrame);
    };
    renderDirtyRef.current = true;
    raf = requestAnimationFrame(drawFrame);
    return () => {
      cancelAnimationFrame(raf);
      renderRequestRef.current = () => {};
    };
  }, []);

  // --- Interaction Handlers ---

  useEffect(() => {
    const canvas = canvasRef.current;
    if (!canvas) return;

    const handleWheel = (e: WheelEvent) => {
      e.preventDefault();
      flyTargetRef.current = null;

      const rect = canvas.getBoundingClientRect();
      const cx = e.clientX - rect.left;
      const cy = e.clientY - rect.top;
      const { width, height } = sizeRef.current;
      const vp = vpRef.current;

      const factor = Math.exp(-e.deltaY * 0.0015);
      const nextZoom = clampViewport({ ...vp, zoom: vp.zoom * factor }).zoom;

      const geoBefore = screenToLatLng(cx, cy, vp, width, height);
      const geoAfter = screenToLatLng(cx, cy, { ...vp, zoom: nextZoom }, width, height);

      vpRef.current = clampViewport({
        centerLat: vp.centerLat + (geoBefore.lat - geoAfter.lat),
        centerLng: vp.centerLng + (geoBefore.lng - geoAfter.lng),
        zoom: nextZoom,
      });
      renderDirtyRef.current = true;
      renderRequestRef.current();
    };

    canvas.addEventListener("wheel", handleWheel, { passive: false });
    return () => canvas.removeEventListener("wheel", handleWheel);
  }, []);

  const handleMouseDown = useCallback((e: React.MouseEvent<HTMLCanvasElement>) => {
    if (e.button !== 0) return;
    flyTargetRef.current = null;
    dragRef.current = {
      active: true,
      startX: e.clientX,
      startY: e.clientY,
      startVp: { ...vpRef.current },
      moved: 0,
    };
  }, []);

  const handleMouseMove = useCallback((e: React.MouseEvent<HTMLCanvasElement>) => {
    if (!dragRef.current.active) return;
    const dx = e.clientX - dragRef.current.startX;
    const dy = e.clientY - dragRef.current.startY;
    dragRef.current.moved = Math.hypot(dx, dy);

    const { width, height } = sizeRef.current;
    const svp = dragRef.current.startVp;
    const p0 = screenToLatLng(0, 0, svp, width, height);
    const p1 = screenToLatLng(dx, dy, svp, width, height);

    vpRef.current = clampViewport({
      centerLat: svp.centerLat - (p1.lat - p0.lat),
      centerLng: svp.centerLng - (p1.lng - p0.lng),
      zoom: svp.zoom,
    });
    renderDirtyRef.current = true;
    renderRequestRef.current();
  }, []);

  const performHitTest = useCallback((clientX: number, clientY: number) => {
    const canvas = canvasRef.current;
    if (!canvas) return;
    const rect = canvas.getBoundingClientRect();
    const clickX = clientX - rect.left;
    const clickY = clientY - rect.top;
    const { width, height } = sizeRef.current;
    const vp = vpRef.current;
    const curProps = propsRef.current;

    const candidates: HitCandidate[] = [];

    displayPosRef.current.forEach((pos, num) => {
      const pt = latLngToScreen(pos.lat, pos.lng, vp, width, height);
      if (pt.x < -20 || pt.x > width + 20 || pt.y < -20 || pt.y > height + 20) return;
      candidates.push({ x: pt.x, y: pt.y, priority: 2, kind: "train", id: num });
    });

    if (curProps.settings.stations) {
      for (const s of curProps.stations) {
        const pt = latLngToScreen(s.latitude, s.longitude, vp, width, height);
        if (pt.x < -20 || pt.x > width + 20 || pt.y < -20 || pt.y > height + 20) continue;
        candidates.push({ x: pt.x, y: pt.y, priority: 1, kind: "station", id: s.code });
      }
    }

    const hit = pickNearest(clickX, clickY, candidates, 16);
    if (!hit) return;
    if (hit.kind === "train") curProps.onSelectTrain(hit.id);
    else curProps.onSelectStation(hit.id);
  }, []);

  const handleMouseUp = useCallback(
    (e: React.MouseEvent<HTMLCanvasElement>) => {
      if (!dragRef.current.active) return;
      const moved = dragRef.current.moved;
      dragRef.current.active = false;
      if (moved < 6) {
        performHitTest(e.clientX, e.clientY);
      }
    },
    [performHitTest],
  );

  const handleMouseLeave = useCallback(() => {
    dragRef.current.active = false;
  }, []);

  const handleTouchStart = useCallback((e: React.TouchEvent<HTMLCanvasElement>) => {
    flyTargetRef.current = null;
    if (e.touches.length === 1) {
      const t = e.touches[0];
      pinchRef.current.active = false;
      dragRef.current = {
        active: true,
        startX: t.clientX,
        startY: t.clientY,
        startVp: { ...vpRef.current },
        moved: 0,
      };
    } else if (e.touches.length === 2) {
      dragRef.current.active = false;
      const [a, b] = [e.touches[0], e.touches[1]];
      pinchRef.current = {
        active: true,
        startDist: Math.hypot(b.clientX - a.clientX, b.clientY - a.clientY),
        startZoom: vpRef.current.zoom,
      };
    }
  }, []);

  const handleTouchMove = useCallback((e: React.TouchEvent<HTMLCanvasElement>) => {
    if (e.touches.length === 1 && dragRef.current.active) {
      const t = e.touches[0];
      const dx = t.clientX - dragRef.current.startX;
      const dy = t.clientY - dragRef.current.startY;
      dragRef.current.moved = Math.hypot(dx, dy);

      const { width, height } = sizeRef.current;
      const svp = dragRef.current.startVp;
      const p0 = screenToLatLng(0, 0, svp, width, height);
      const p1 = screenToLatLng(dx, dy, svp, width, height);

      vpRef.current = clampViewport({
        centerLat: svp.centerLat - (p1.lat - p0.lat),
        centerLng: svp.centerLng - (p1.lng - p0.lng),
        zoom: svp.zoom,
      });
      renderDirtyRef.current = true;
      renderRequestRef.current();
    } else if (e.touches.length === 2 && pinchRef.current.active) {
      const [a, b] = [e.touches[0], e.touches[1]];
      const dist = Math.hypot(b.clientX - a.clientX, b.clientY - a.clientY);
      if (pinchRef.current.startDist > 0) {
        const scale = dist / pinchRef.current.startDist;
        vpRef.current = clampViewport({
          ...vpRef.current,
          zoom: pinchRef.current.startZoom * scale,
        });
        renderDirtyRef.current = true;
        renderRequestRef.current();
      }
    }
  }, []);

  const handleTouchEnd = useCallback(
    (e: React.TouchEvent<HTMLCanvasElement>) => {
      if (dragRef.current.active && e.changedTouches.length === 1) {
        const moved = dragRef.current.moved;
        dragRef.current.active = false;
        if (moved < 6) {
          const t = e.changedTouches[0];
          performHitTest(t.clientX, t.clientY);
        }
      }
      if (e.touches.length < 2) {
        pinchRef.current.active = false;
      }
    },
    [performHitTest],
  );

  const zoomBy = useCallback((factor: number) => {
    flyTargetRef.current = null;
    vpRef.current = clampViewport({
      ...vpRef.current,
      zoom: vpRef.current.zoom * factor,
    });
    renderDirtyRef.current = true;
    renderRequestRef.current();
  }, []);

  const handleKeyDown = useCallback((event: React.KeyboardEvent<HTMLCanvasElement>) => {
    const directions: Record<string, [number, number]> = {
      ArrowLeft: [1, 0], ArrowRight: [-1, 0], ArrowUp: [0, 1], ArrowDown: [0, -1],
    };
    const direction = directions[event.key];
    if (direction) {
      event.preventDefault();
      flyTargetRef.current = null;
      const { width, height } = sizeRef.current;
      const current = vpRef.current;
      const origin = screenToLatLng(0, 0, current, width, height);
      const moved = screenToLatLng(direction[0] * 80, direction[1] * 80, current, width, height);
      vpRef.current = clampViewport({
        ...current,
        centerLat: current.centerLat - (moved.lat - origin.lat),
        centerLng: current.centerLng - (moved.lng - origin.lng),
      });
    } else if (event.key === "+" || event.key === "=") {
      event.preventDefault(); zoomBy(1.25);
    } else if (event.key === "-" || event.key === "_") {
      event.preventDefault(); zoomBy(0.8);
    } else if (event.key === "Home" || event.key === "0") {
      event.preventDefault(); flyTargetRef.current = { ...DEFAULT_VIEWPORT };
    } else return;
    renderDirtyRef.current = true;
    renderRequestRef.current();
  }, [zoomBy]);

  const resetIndia = useCallback(() => {
    flyTargetRef.current = { ...DEFAULT_VIEWPORT };
    renderDirtyRef.current = true;
    renderRequestRef.current();
  }, []);

  return (
    <div ref={hostRef} className="india-map-host">
      <canvas
        ref={canvasRef}
        className="india-map-canvas"
        tabIndex={0}
        role="img"
        aria-label={t("mapAria")}
        aria-keyshortcuts="ArrowLeft ArrowRight ArrowUp ArrowDown + - Home"
        onKeyDown={handleKeyDown}
        onMouseDown={handleMouseDown}
        onMouseMove={handleMouseMove}
        onMouseUp={handleMouseUp}
        onMouseLeave={handleMouseLeave}
        onTouchStart={handleTouchStart}
        onTouchMove={handleTouchMove}
        onTouchEnd={handleTouchEnd}
        onTouchCancel={handleTouchEnd}
      />

      <div className="map-zoom-controls" role="group" aria-label={t("mapZoomControls")}>
        <button type="button" onClick={() => zoomBy(1.4)} title={t("zoomIn")} aria-label={t("zoomIn")}>
          +
        </button>
        <button type="button" onClick={() => zoomBy(1 / 1.4)} title={t("zoomOut")} aria-label={t("zoomOut")}>
          −
        </button>
        <button
          type="button"
          className="reset-btn"
          onClick={resetIndia}
          title={t("resetIndia")}
          aria-label={t("resetIndia")}
        >
          {t("resetIndia")}
        </button>
      </div>

      <div className="map-legend">
        <span>{t("mapLegend", { count: p.positions.size })}</span>
        <br />
        <span>{t("mapLegendRoutes")} · {t("mapStationLegend", { count: p.stations.length.toLocaleString() })}</span>
        {p.settings.zoneExtents && <span> · {t("zoneHullsIndicative")}</span>}
      </div>
    </div>
  );
}
