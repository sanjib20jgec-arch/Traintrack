"use client";
import { useCallback, useEffect, useRef, useState } from "react";
import type { LatLng, RouteGeometry, StationListItem, ZoneInfo } from "../../lib/types";

export interface MapSettings {
  routes: boolean;
  stations: boolean;
  labels: boolean;
  boundary: boolean;
  zoneExtents: boolean;
  trainModels: boolean;
  station3d: boolean;
  followSelected: boolean;
  imagery: "esri" | "osm";
}

/** Procedural train-model specs per category (exaggerated scale).
 * A sourced GLTF asset per category can replace these boxes later. */
const MODEL_SPECS: Record<string, { loco: string; coach: string; coaches: number; len: number }> = {
  rajdhani: { loco: "#dc2626", coach: "#b91c1c", coaches: 4, len: 1500 },
  shatabdi: { loco: "#2563eb", coach: "#e2e8f0", coaches: 3, len: 1300 },
  duronto: { loco: "#ca8a04", coach: "#15803d", coaches: 4, len: 1450 },
  express: { loco: "#dc2626", coach: "#1d4ed8", coaches: 5, len: 1400 },
  freight: { loco: "#57534e", coach: "#78716c", coaches: 6, len: 1200 },
};

interface Props {
  routes: RouteGeometry[];
  stations: StationListItem[];
  zones: ZoneInfo[];
  positions: Map<string, LatLng>;
  headings: Map<string, number>;
  /** train_number -> delay minutes (running orange, delayed >=30m red) */
  delays: Map<string, number>;
  selectedTrain: string | null;
  selectedStation: string | null;
  replayPosition: (LatLng & { train_number: string }) | null;
  focusSignal: number;
  settings: MapSettings;
  onSelectTrain: (n: string) => void;
  onSelectStation: (c: string) => void;
}

declare global { interface Window { Cesium: any; CESIUM_BASE_URL: string } }

function loadCesium(): Promise<any> {
  if (window.Cesium) return Promise.resolve(window.Cesium);
  return new Promise((resolve, reject) => {
    window.CESIUM_BASE_URL = "/cesium/";
    const script = document.createElement("script");
    script.src = "/cesium/Cesium.js";
    script.onload = () => (window.Cesium ? resolve(window.Cesium) : reject(new Error("Cesium failed to load")));
    script.onerror = () => reject(new Error("Could not load /cesium/Cesium.js (run npm install)"));
    document.head.appendChild(script);
  });
}

const ZONE_COLORS = ["#38bdf8", "#fb923c", "#34d399", "#f472b6", "#fbbf24", "#a78bfa", "#f87171"];

export default function CesiumGlobe(p: Props) {
  const hostRef = useRef<HTMLDivElement>(null);
  const viewerRef = useRef<any>(null);
  const CesiumRef = useRef<any>(null);
  const trainEntities = useRef<Map<string, any>>(new Map());
  const trainModels = useRef<Map<string, any[]>>(new Map());
  // Stations: a single PointPrimitiveCollection holds all station points
  // (fast at the real ~9.7k scale); labels/3D boxes are view-culled
  // subsets created only when zoomed in (refreshVisibleStations).
  const stationPoints = useRef<any>(null);
  const stationLabels = useRef<Map<string, any>>(new Map());
  const stationBoxes = useRef<Map<string, any>>(new Map());
  const selectedStationEnt = useRef<any>(null);
  const stationByCode = useRef<Map<string, StationListItem>>(new Map());
  const stationsRef = useRef<StationListItem[]>([]);
  stationsRef.current = p.stations;
  const routeEntities = useRef<Map<string, any>>(new Map());
  const zoneEntities = useRef<any[]>([]);
  const boundaryDs = useRef<any>(null);
  const imageryKind = useRef<string>("esri");
  const targetPos = useRef<Map<string, LatLng>>(new Map());
  const displayPos = useRef<Map<string, LatLng>>(new Map());
  const headingsRef = useRef<Map<string, number>>(new Map());
  const categoryByTrain = useRef<Map<string, string>>(new Map());
  const delaysRef = useRef<Map<string, number>>(new Map());
  delaysRef.current = p.delays;
  const builtSignature = useRef<string>("");
  const sizeBucket = useRef<string>("");
  const selectedTrainRef = useRef<string | null>(p.selectedTrain);
  selectedTrainRef.current = p.selectedTrain;
  const prevFollowCart = useRef<any>(null);
  const settingsRef = useRef<MapSettings>(p.settings);
  settingsRef.current = p.settings;
  headingsRef.current = p.headings;
  const [error, setError] = useState<string | null>(null);
  const [ready, setReady] = useState(false);
  const cbRef = useRef({ onSelectTrain: p.onSelectTrain, onSelectStation: p.onSelectStation });
  cbRef.current = { onSelectTrain: p.onSelectTrain, onSelectStation: p.onSelectStation };
  const propsRef = useRef(p);
  propsRef.current = p;

  // View-culled station labels/boxes: only stations inside the camera
  // rectangle get a label entity (cap 150) / 3D box entity (cap 120),
  // and only below the zoom thresholds. All station points live in one
  // PointPrimitiveCollection (see the routes/stations rebuild effect).
  const refreshVisibleStations = useCallback(() => {
    const viewer = viewerRef.current, Cesium = CesiumRef.current;
    if (!viewer || !Cesium) return;
    const s = settingsRef.current;
    const altitude = viewer.camera.positionCartographic?.height ?? 5_000_000;
    const wantLabels = s.labels && s.stations && altitude < 1_200_000;
    const wantBoxes = s.station3d && s.stations && altitude < 900_000;
    let visible: StationListItem[] = [];
    if ((wantLabels || wantBoxes) && stationsRef.current.length) {
      const rect = viewer.camera.computeViewRectangle();
      if (rect) {
        const toDeg = 180 / Math.PI;
        const margin = 0.02 * toDeg;
        const wD = Math.max(-180, rect.west * toDeg - margin);
        const eD = Math.min(180, rect.east * toDeg + margin);
        const sD = rect.south * toDeg - margin;
        const nD = rect.north * toDeg + margin;
        const cLat = (sD + nD) / 2, cLng = (wD + eD) / 2;
        visible = stationsRef.current
          .filter((st) => st.latitude >= sD && st.latitude <= nD && st.longitude >= wD && st.longitude <= eD)
          .sort((a, b) =>
            (a.latitude - cLat) ** 2 + (a.longitude - cLng) ** 2 -
            (b.latitude - cLat) ** 2 - (b.longitude - cLng) ** 2);
      }
    }
    const labelCodes = new Set((wantLabels ? visible.slice(0, 150) : []).map((st) => st.code));
    const boxCodes = new Set((wantBoxes ? visible.slice(0, 120) : []).map((st) => st.code));
    stationLabels.current.forEach((ent, code) => {
      if (!labelCodes.has(code)) { viewer.entities.remove(ent); stationLabels.current.delete(code); }
    });
    labelCodes.forEach((code) => {
      if (stationLabels.current.has(code)) return;
      const st = stationByCode.current.get(code);
      if (!st) return;
      stationLabels.current.set(code, viewer.entities.add({
        name: `station:${code}`,
        position: Cesium.Cartesian3.fromDegrees(st.longitude, st.latitude, 15000),
        label: { text: code, font: "11px sans-serif", fillColor: Cesium.Color.WHITE,
          style: Cesium.LabelStyle.FILL_AND_BACKGROUND, backgroundColor: Cesium.Color.BLACK.withAlpha(0.5),
          pixelOffset: new Cesium.Cartesian2(0, -12) },
      }));
    });
    stationBoxes.current.forEach((ent, code) => {
      if (!boxCodes.has(code)) { viewer.entities.remove(ent); stationBoxes.current.delete(code); }
    });
    boxCodes.forEach((code) => {
      if (stationBoxes.current.has(code)) return;
      const st = stationByCode.current.get(code);
      if (!st) return;
      stationBoxes.current.set(code, viewer.entities.add({
        name: `station:${code}`,
        position: Cesium.Cartesian3.fromDegrees(st.longitude, st.latitude, 0),
        box: { dimensions: new Cesium.Cartesian3(1600, 900, 300 + (st.platform_count || 2) * 90),
          material: Cesium.Color.CYAN.withAlpha(0.5), outline: true, outlineColor: Cesium.Color.CYAN },
      }));
    });
    viewer.scene.requestRender();
  }, []);

  // --- initialise viewer once ---
  useEffect(() => {
    let cancelled = false;
    let raf = 0;
    let visTimer: ReturnType<typeof setTimeout> | null = null;
    let camListener: (() => void) | null = null;
    (async () => {
      try {
        const Cesium = await loadCesium();
        if (cancelled || !hostRef.current) return;
        CesiumRef.current = Cesium;
        const viewer = new Cesium.Viewer(hostRef.current, {
          animation: false, timeline: false, baseLayerPicker: false,
          geocoder: false, homeButton: false, sceneModePicker: true,
          navigationHelpButton: false, fullscreenButton: false,
          imageryProvider: new Cesium.UrlTemplateImageryProvider({
            url: "https://server.arcgisonline.com/Esri/World_Imagery/ArcGIS/rest/services/World_Imagery/MapServer/tile/{z}/{y}/{x}",
            credit: "Esri World Imagery — DEMO visualization",
            maximumLevel: 18,
          }),
          terrainProvider: new Cesium.EllipsoidTerrainProvider(),
        });
        viewer.scene.globe.enableLighting = false;
        viewer.camera.setView({
          destination: Cesium.Rectangle.fromDegrees(67.5, 5.5, 98.5, 38.5),
        });
        viewerRef.current = viewer;
        // Refresh view-culled station labels/boxes after camera moves.
        camListener = () => {
          if (visTimer) clearTimeout(visTimer);
          visTimer = setTimeout(() => refreshVisibleStations(), 200);
        };
        viewer.camera.changed.addEventListener(camListener);

        try {
          const ds = await Cesium.GeoJsonDataSource.load("/india.geojson", { stroke: Cesium.Color.CYAN, fill: Cesium.Color.CYAN.withAlpha(0.05), strokeWidth: 3 });
          await viewer.dataSources.add(ds);
          boundaryDs.current = ds;
        } catch { /* overlay is optional */ }

        const handler = new Cesium.ScreenSpaceEventHandler(viewer.scene.canvas);
        handler.setInputAction((movement: any) => {
          const picked = viewer.scene.pick(movement.position);
          const ent = picked?.id;
          if (!ent?.name) return;
          const [kind, value] = String(ent.name).split(":");
          if (kind === "train") cbRef.current.onSelectTrain(value);
          if (kind === "station") cbRef.current.onSelectStation(value);
        }, Cesium.ScreenSpaceEventType.LEFT_CLICK);

        const offsetPos = (pos: LatLng, headingDeg: number, backMetres: number): LatLng => {
          const rad = (headingDeg * Math.PI) / 180;
          const dLat = (-Math.cos(rad) * backMetres) / 111320;
          const dLng = (-Math.sin(rad) * backMetres) / (111320 * Math.max(0.2, Math.cos((pos.lat * Math.PI) / 180)));
          return { lat: pos.lat + dLat, lng: pos.lng + dLng };
        };

        const step = () => {
          raf = requestAnimationFrame(step);
          const CesiumNow = CesiumRef.current;
          const targets = targetPos.current;
          const altitude = viewer.camera.positionCartographic?.height ?? 5_000_000;
          const modelsOn = settingsRef.current.trainModels;
          displayPos.current.forEach((pos, num) => {
            const t = targets.get(num);
            if (!t) return;
            const lat = pos.lat + (t.lat - pos.lat) * 0.12;
            const lng = pos.lng + (t.lng - pos.lng) * 0.12;
            const cur = { lat, lng };
            displayPos.current.set(num, cur);
            const ent = trainEntities.current.get(num);
            if (ent) ent.position = CesiumNow.Cartesian3.fromDegrees(lng, lat, 30000);
            // Procedural train model: loco + 3 coaches (exaggerated scale for
            // national-view visibility; a sourced GLTF asset can replace it).
            const parts = trainModels.current.get(num);
            if (parts && modelsOn) {
              const heading = headingsRef.current.get(num) ?? 0;
              parts.forEach((box: any, i: number) => {
                const bp = offsetPos(cur, heading, i * 1700);
                const cart = CesiumNow.Cartesian3.fromDegrees(bp.lng, bp.lat, 300);
                box.position = cart;
                try {
                  box.orientation = CesiumNow.Transforms.headingPitchRollQuaternion(
                    cart,
                    new CesiumNow.HeadingPitchRoll(CesiumNow.Math.toRadians(heading), 0, 0),
                  );
                } catch { /* orientation is best-effort */ }
              });
            }
          });
          // Altitude-adaptive marker size so trains stay prominent at
          // national zoom and proportionate when zoomed in.
          const bucket = altitude < 300_000 ? 0 : altitude < 1_500_000 ? 1 : 2;
          const bucketKey = `${bucket}:${selectedTrainRef.current ?? ""}`;
          if (bucketKey !== sizeBucket.current) {
            sizeBucket.current = bucketKey;
            const base = [15, 18, 22][bucket];
            trainEntities.current.forEach((ent, num) => {
              if (ent.point) {
                ent.point.pixelSize = new CesiumNow.ConstantProperty(
                  base + (num === selectedTrainRef.current ? 7 : 0));
              }
              // Labels only below national zoom (bucket 2 = far view),
              // otherwise 100+ labels collide into unreadable clutter.
              if (ent.label) {
                ent.label.show = new CesiumNow.ConstantProperty(
                  settingsRef.current.labels && bucket < 2);
              }
            });
          }
          // Camera follow-lock: translate the camera by the selected
          // train's movement each frame (only once reasonably zoomed in,
          // so it does not fight the fly-to animation).
          const followNum = settingsRef.current.followSelected ? selectedTrainRef.current : null;
          if (followNum) {
            const fp = displayPos.current.get(followNum);
            if (fp && altitude < 700_000) {
              const cart = CesiumNow.Cartesian3.fromDegrees(fp.lng, fp.lat, 25000);
              if (prevFollowCart.current) {
                const dx = cart.x - prevFollowCart.current.x;
                const dy = cart.y - prevFollowCart.current.y;
                const dz = cart.z - prevFollowCart.current.z;
                const cam = viewer.camera.position;
                viewer.camera.position = new CesiumNow.Cartesian3(cam.x + dx, cam.y + dy, cam.z + dz);
              }
              prevFollowCart.current = cart;
            } else {
              prevFollowCart.current = null;
            }
          } else {
            prevFollowCart.current = null;
          }
          // Station labels/3D boxes are view-culled subsets refreshed on
          // camera change (refreshVisibleStations) — no per-frame work here.
          viewer.scene.requestRender();
        };
        step();
        if (!cancelled) setReady(true);
      } catch (e: any) {
        if (!cancelled) setError(e?.message || "Cesium unavailable (WebGL required)");
      }
    })();
    return () => {
      cancelled = true;
      cancelAnimationFrame(raf);
      if (visTimer) clearTimeout(visTimer);
      if (camListener) {
        try { viewerRef.current?.camera?.changed?.removeEventListener(camListener); } catch { /* ignore */ }
      }
      try { viewerRef.current?.destroy(); } catch { /* ignore */ }
      viewerRef.current = null;
    };
  }, []);

  const trainColor = (Cesium: any, num: string) => {
    if (num === selectedTrainRef.current) return Cesium.Color.YELLOW;
    return (delaysRef.current.get(num) ?? 0) >= 30 ? Cesium.Color.RED : Cesium.Color.ORANGE;
  };

  const makeTrainPoint = (Cesium: any, viewer: any, num: string, pos: LatLng) =>
    viewer.entities.add({
      name: `train:${num}`,
      position: Cesium.Cartesian3.fromDegrees(pos.lng, pos.lat, 30000),
      // Large high-contrast marker: always visible at national zoom.
      point: { pixelSize: 19, color: trainColor(Cesium, num),
        outlineColor: Cesium.Color.WHITE, outlineWidth: 3,
        heightReference: Cesium.HeightReference.RELATIVE_TO_GROUND },
      label: { text: num, font: "bold 13px sans-serif", fillColor: Cesium.Color.WHITE,
        style: Cesium.LabelStyle.FILL_AND_BACKGROUND, backgroundColor: Cesium.Color.BLACK.withAlpha(0.65),
        pixelOffset: new Cesium.Cartesian2(0, -26), showBackground: true },
    });

  const makeTrainModel = (Cesium: any, viewer: any, num: string, pos: LatLng, category = "") => {
    const gltfUri = process.env.NEXT_PUBLIC_TRAIN_MODEL_URI;
    if (gltfUri) {
      const ent = viewer.entities.add({
        name: `train:${num}`,
        position: Cesium.Cartesian3.fromDegrees(pos.lng, pos.lat, 300),
        model: { uri: gltfUri, minimumPixelSize: 48, maximumScale: 20000 },
      });
      trainModels.current.set(num, [ent]);
      return;
    }
    const spec = MODEL_SPECS[category] ?? MODEL_SPECS.express;
    const hexes = [spec.loco, ...Array(spec.coaches).fill(spec.coach)];
    const parts = hexes.map((hex, i) => viewer.entities.add({
      name: `train:${num}`,
      position: Cesium.Cartesian3.fromDegrees(pos.lng, pos.lat, 300),
      box: { dimensions: new Cesium.Cartesian3(i === 0 ? spec.len : spec.len * 0.82, 260, 320),
        material: Cesium.Color.fromCssColorString(hex).withAlpha(0.95),
        outline: true, outlineColor: Cesium.Color.WHITE },
    }));
    trainModels.current.set(num, parts);
  };

  // --- routes + stations + zone extents ---
  useEffect(() => {
    const viewer = viewerRef.current, Cesium = CesiumRef.current;
    if (!viewer || !Cesium || !ready) return;
    // REST polling delivers fresh array identities every 5s; only rebuild
    // route/station/zone entities when their actual content changes, so
    // train markers never flicker or disappear between polls.
    const signature =
      p.routes.map((r) => `${r.train_number}:${r.source}:${r.points.length}:${r.points[0]?.join(",") ?? ""}`).join("|") +
      "#" + p.stations.length + ":" + (p.stations[0]?.code ?? "") + ":" + (p.stations[p.stations.length - 1]?.code ?? "") +
      "#" + p.zones.map((z) => z.code).join(",");
    if (signature === builtSignature.current) return;
    builtSignature.current = signature;
    viewer.entities.removeAll();
    trainEntities.current.clear();
    trainModels.current.clear();
    stationLabels.current.clear();
    stationBoxes.current.clear();
    selectedStationEnt.current = null;
    if (stationPoints.current) {
      viewer.scene.primitives.remove(stationPoints.current);
      stationPoints.current = null;
    }
    stationByCode.current = new Map(p.stations.map((s) => [s.code, s]));
    routeEntities.current.clear();
    zoneEntities.current = [];
    categoryByTrain.current.clear();
    for (const r of p.routes) {
      categoryByTrain.current.set(r.train_number, r.category || "");
      // Routes are sky-blue so the orange/red train markers stand out
      // against them instead of blending into their own route lines.
      const color = r.source === "osm" ? Cesium.Color.LIME
        : r.source === "mixed" ? Cesium.Color.YELLOW
        : Cesium.Color.fromCssColorString("#38bdf8");
      const cart = r.points.map(([lng, lat]) => Cesium.Cartesian3.fromDegrees(lng, lat, 12000));
      const isSelected = r.train_number === propsRef.current.selectedTrain;
      const ent = viewer.entities.add({
        name: `train:${r.train_number}`,
        polyline: { positions: cart, width: isSelected ? 4 : 2,
          material: color.withAlpha(isSelected ? 0.95 : 0.45),
          clampToGround: false },
      });
      (ent as any)._baseColor = color;
      routeEntities.current.set(r.train_number, ent);
    }
    p.zones.forEach((z, zi) => {
      if (!z.extent || z.extent.length < 3) return;
      const color = Cesium.Color.fromCssColorString(ZONE_COLORS[zi % ZONE_COLORS.length]);
      const ent = viewer.entities.add({
        name: `zone:${z.code}`,
        polygon: {
          hierarchy: Cesium.Cartesian3.fromDegreesArray(z.extent.flat()),
          material: color.withAlpha(0.07),
          outline: true, outlineColor: color.withAlpha(0.45),
        },
      });
      zoneEntities.current.push(ent);
    });
    // All station points in one primitive collection (single draw call;
    // per-station entities for ~9.7k stations would bog down the globe).
    // Labels/3D boxes for the visible subset are added by
    // refreshVisibleStations when zoomed in.
    const stationColl = new Cesium.PointPrimitiveCollection();
    for (const s of p.stations) {
      stationColl.add({
        position: Cesium.Cartesian3.fromDegrees(s.longitude, s.latitude, 15000),
        color: Cesium.Color.CYAN, pixelSize: 6,
        outlineColor: Cesium.Color.BLACK, outlineWidth: 1,
        id: { name: `station:${s.code}` },
      });
    }
    viewer.scene.primitives.add(stationColl);
    stationPoints.current = stationColl;
    targetPos.current.forEach((pos, num) => {
      displayPos.current.set(num, { ...pos });
      trainEntities.current.set(num, makeTrainPoint(Cesium, viewer, num, pos));
      if (propsRef.current.settings.trainModels) {
        makeTrainModel(Cesium, viewer, num, pos, categoryByTrain.current.get(num));
      }
    });
    applySettings();
    viewer.scene.requestRender();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [p.routes, p.stations, p.zones, ready]);

  // --- selected-train route highlight in-place (no scene rebuild) ---
  const prevSelectedTrain = useRef<string | null>(null);
  useEffect(() => {
    const viewer = viewerRef.current, Cesium = CesiumRef.current;
    if (!viewer || !Cesium || !ready) return;
    const styleRoute = (num: string | null, selected: boolean) => {
      if (!num) return;
      const ent = routeEntities.current.get(num);
      const base = (ent as any)?._baseColor;
      if (!ent?.polyline || !base) return;
      ent.polyline.width = new Cesium.ConstantProperty(selected ? 4 : 2);
      ent.polyline.material = new Cesium.ColorMaterialProperty(base.withAlpha(selected ? 0.95 : 0.45));
    };
    if (prevSelectedTrain.current !== p.selectedTrain) {
      styleRoute(prevSelectedTrain.current, false);
      styleRoute(p.selectedTrain, true);
      prevSelectedTrain.current = p.selectedTrain;
      viewer.scene.requestRender();
    }
  }, [p.selectedTrain, ready]);

  // --- selected-station highlight (recreated after globe rebuilds) ---
  useEffect(() => {
    const viewer = viewerRef.current, Cesium = CesiumRef.current;
    if (!viewer || !Cesium || !ready) return;
    if (selectedStationEnt.current) {
      viewer.entities.remove(selectedStationEnt.current);
      selectedStationEnt.current = null;
    }
    if (!p.selectedStation) return;
    const s = stationByCode.current.get(p.selectedStation);
    if (!s) return;
    selectedStationEnt.current = viewer.entities.add({
      name: `station:${s.code}`,
      position: Cesium.Cartesian3.fromDegrees(s.longitude, s.latitude, 20000),
      point: { pixelSize: 14, color: Cesium.Color.YELLOW, outlineColor: Cesium.Color.BLACK, outlineWidth: 2 },
      label: { text: s.code, font: "bold 12px sans-serif", fillColor: Cesium.Color.WHITE,
        style: Cesium.LabelStyle.FILL_AND_BACKGROUND, backgroundColor: Cesium.Color.BLACK.withAlpha(0.65),
        pixelOffset: new Cesium.Cartesian2(0, -18), show: settingsRef.current.labels },
    });
    viewer.scene.requestRender();
  }, [p.selectedStation, p.stations, ready]);

  // --- live position targets (+ replay override) ---
  useEffect(() => {
    const viewer = viewerRef.current, Cesium = CesiumRef.current;
    if (!viewer || !Cesium || !ready) return;
    p.positions.forEach((pos, num) => targetPos.current.set(num, pos));
    if (p.replayPosition) targetPos.current.set(p.replayPosition.train_number, p.replayPosition);
    targetPos.current.forEach((pos, num) => {
      if (!displayPos.current.has(num)) displayPos.current.set(num, pos);
      if (!trainEntities.current.has(num)) {
        trainEntities.current.set(num, makeTrainPoint(Cesium, viewer, num, pos));
      }
      if (p.settings.trainModels && !trainModels.current.has(num)) {
        makeTrainModel(Cesium, viewer, num, pos, categoryByTrain.current.get(num));
      }
    });
    trainEntities.current.forEach((ent, num) => {
      // Every running train stays visible as a marker at all times —
      // even with 3D models on (boxes are sub-pixel at national zoom).
      ent.show = true;
      if (ent.point?.color) {
        ent.point.color = new Cesium.ConstantProperty(trainColor(Cesium, num));
      }
      // Label visibility is altitude-gated in the animation loop/applySettings.
    });
    // Selected-station highlight is managed by its own effect above.
    viewer.scene.requestRender();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [p.positions, p.replayPosition, p.selectedTrain, p.selectedStation, p.settings.trainModels, p.settings.labels, ready]);

  // --- layer toggles + imagery switch ---
  const applySettings = () => {
    const viewer = viewerRef.current, Cesium = CesiumRef.current;
    if (!viewer || !Cesium) return;
    const s = settingsRef.current;
    routeEntities.current.forEach((ent) => { ent.show = s.routes; });
    if (stationPoints.current) stationPoints.current.show = s.stations;
    if (selectedStationEnt.current?.label) {
      selectedStationEnt.current.label.show = new Cesium.ConstantProperty(s.labels);
    }
    refreshVisibleStations();
    zoneEntities.current.forEach((ent) => { ent.show = s.zoneExtents; });
    if (boundaryDs.current) boundaryDs.current.show = s.boundary;
    trainModels.current.forEach((parts) => parts.forEach((b: any) => { b.show = s.trainModels; }));
    const alt = viewer.camera.positionCartographic?.height ?? 5_000_000;
    trainEntities.current.forEach((ent) => {
      if (ent.label) ent.label.show = new Cesium.ConstantProperty(s.labels && alt < 1_800_000);
    });
    if (s.imagery !== imageryKind.current) {
      imageryKind.current = s.imagery;
      viewer.imageryLayers.removeAll();
      viewer.imageryLayers.addImageryProvider(
        s.imagery === "osm"
          ? new Cesium.UrlTemplateImageryProvider({
              url: "https://tile.openstreetmap.org/{z}/{x}/{y}.png",
              credit: "© OpenStreetMap contributors",
            })
          : new Cesium.UrlTemplateImageryProvider({
              url: "https://server.arcgisonline.com/Esri/World_Imagery/ArcGIS/rest/services/World_Imagery/MapServer/tile/{z}/{y}/{x}",
              credit: "Esri World Imagery — DEMO visualization",
              maximumLevel: 18,
            }),
      );
    }
    viewer.scene.requestRender();
  };
  useEffect(() => { applySettings(); }, [p.settings]); // eslint-disable-line react-hooks/exhaustive-deps

  // --- camera follow ---
  const lastFocus = useRef(0);
  useEffect(() => {
    const viewer = viewerRef.current, Cesium = CesiumRef.current;
    if (!viewer || !Cesium || !ready || p.focusSignal === lastFocus.current) return;
    lastFocus.current = p.focusSignal;
    let dest: any = null;
    if (p.selectedTrain) {
      const pos = targetPos.current.get(p.selectedTrain);
      if (pos) dest = Cesium.Cartesian3.fromDegrees(
        pos.lng, pos.lat, p.settings.trainModels ? 70000 : 420000);
    } else if (p.selectedStation) {
      const s = p.stations.find((x) => x.code === p.selectedStation);
      if (s) dest = Cesium.Cartesian3.fromDegrees(
        s.longitude, s.latitude, p.settings.station3d ? 90000 : 320000);
    }
    if (dest) viewer.camera.flyTo({ destination: dest, duration: 1.6 });
  }, [p.focusSignal, p.selectedTrain, p.selectedStation, p.stations, p.settings.station3d, p.settings.trainModels, ready]);

  if (error) {
    return (
      <div className="map-fallback">
        <div>
          <p><b>3D globe unavailable:</b> {error}</p>
          <p className="muted">Train/station panels, alerts and analytics still work (sidebar). Run the frontend with npm install so Cesium is copied to public/cesium.</p>
        </div>
      </div>
    );
  }
  return (
    <>
      <div ref={hostRef} className="cesium-host" />
      <div className="map-legend">
        <b>India</b> · <b style={{ color: "#fb923c" }}>● {p.positions.size} trains on map</b> (orange = running, red = delayed ≥30m, yellow = selected; click a marker)
        <br />blue lines = schematic routes · cyan dots = stations ({p.stations.length.toLocaleString()})
        {p.settings.trainModels && <> · train models exaggerated scale</>}
        {p.settings.zoneExtents && <> · zone hulls indicative, not official boundaries</>}
      </div>
    </>
  );
}
