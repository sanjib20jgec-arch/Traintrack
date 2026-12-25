"use client";
import { useEffect, useRef, useState } from "react";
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
  const stationEntities = useRef<Map<string, any>>(new Map());
  const stationBoxes = useRef<Map<string, any>>(new Map());
  const routeEntities = useRef<Map<string, any>>(new Map());
  const zoneEntities = useRef<any[]>([]);
  const boundaryDs = useRef<any>(null);
  const imageryKind = useRef<string>("esri");
  const targetPos = useRef<Map<string, LatLng>>(new Map());
  const displayPos = useRef<Map<string, LatLng>>(new Map());
  const headingsRef = useRef<Map<string, number>>(new Map());
  const categoryByTrain = useRef<Map<string, string>>(new Map());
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

  // --- initialise viewer once ---
  useEffect(() => {
    let cancelled = false;
    let raf = 0;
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
            if (ent) ent.position = CesiumNow.Cartesian3.fromDegrees(lng, lat, 25000);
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
          // Station labels + 3D station blocks only when zoomed in.
          const showStationDetail = altitude < 1_200_000;
          stationEntities.current.forEach((ent) => {
            if (ent.label) ent.label.show = new CesiumNow.ConstantProperty(settingsRef.current.labels && showStationDetail);
          });
          stationBoxes.current.forEach((ent) => {
            ent.show = settingsRef.current.station3d && altitude < 900_000;
          });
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
      try { viewerRef.current?.destroy(); } catch { /* ignore */ }
      viewerRef.current = null;
    };
  }, []);

  const makeTrainPoint = (Cesium: any, viewer: any, num: string, pos: LatLng) =>
    viewer.entities.add({
      name: `train:${num}`,
      position: Cesium.Cartesian3.fromDegrees(pos.lng, pos.lat, 25000),
      point: { pixelSize: 13, color: Cesium.Color.ORANGE, outlineColor: Cesium.Color.WHITE, outlineWidth: 2 },
      label: { text: num, font: "bold 12px sans-serif", fillColor: Cesium.Color.WHITE,
        style: Cesium.LabelStyle.FILL_AND_BACKGROUND, backgroundColor: Cesium.Color.BLACK.withAlpha(0.55),
        pixelOffset: new Cesium.Cartesian2(0, -20), showBackground: true },
    });

  const makeTrainModel = (Cesium: any, viewer: any, num: string, pos: LatLng, category = "") => {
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
    viewer.entities.removeAll();
    trainEntities.current.clear();
    trainModels.current.clear();
    stationEntities.current.clear();
    stationBoxes.current.clear();
    routeEntities.current.clear();
    zoneEntities.current = [];
    categoryByTrain.current.clear();
    for (const r of p.routes) {
      categoryByTrain.current.set(r.train_number, r.category || "");
      const color = r.source === "osm" ? Cesium.Color.LIME
        : r.source === "mixed" ? Cesium.Color.YELLOW : Cesium.Color.ORANGE;
      const cart = r.points.map(([lng, lat]) => Cesium.Cartesian3.fromDegrees(lng, lat, 12000));
      const ent = viewer.entities.add({
        name: `train:${r.train_number}`,
        polyline: { positions: cart, width: r.train_number === propsRef.current.selectedTrain ? 4 : 2,
          material: color.withAlpha(r.train_number === propsRef.current.selectedTrain ? 0.95 : 0.45),
          clampToGround: false },
      });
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
    for (const s of p.stations) {
      const ent = viewer.entities.add({
        name: `station:${s.code}`,
        position: Cesium.Cartesian3.fromDegrees(s.longitude, s.latitude, 15000),
        point: { pixelSize: 7, color: Cesium.Color.CYAN, outlineColor: Cesium.Color.BLACK, outlineWidth: 1 },
        label: { text: s.code, font: "11px sans-serif", fillColor: Cesium.Color.WHITE,
          style: Cesium.LabelStyle.FILL_AND_BACKGROUND, backgroundColor: Cesium.Color.BLACK.withAlpha(0.5),
          pixelOffset: new Cesium.Cartesian2(0, -12), show: false },
      });
      stationEntities.current.set(s.code, ent);
      // Exaggerated 3D station block (height by platform count), zoom-gated.
      const box = viewer.entities.add({
        name: `station:${s.code}`,
        position: Cesium.Cartesian3.fromDegrees(s.longitude, s.latitude, 0),
        box: { dimensions: new Cesium.Cartesian3(1600, 900, 300 + (s.platform_count || 2) * 90),
          material: Cesium.Color.CYAN.withAlpha(0.5), outline: true, outlineColor: Cesium.Color.CYAN },
      });
      box.show = false;
      stationBoxes.current.set(s.code, box);
    }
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
      const isSel = num === p.selectedTrain;
      if (ent.point) ent.point.pixelSize = new Cesium.ConstantProperty(isSel ? 19 : 13);
      if (ent.point?.color) {
        ent.point.color = new Cesium.ConstantProperty(isSel ? Cesium.Color.YELLOW : Cesium.Color.ORANGE);
      }
      ent.show = !p.settings.trainModels || isSel;
      if (ent.label) ent.label.show = new Cesium.ConstantProperty(p.settings.labels);
    });
    stationEntities.current.forEach((ent, code) => {
      if (ent.point) ent.point.pixelSize = new Cesium.ConstantProperty(code === p.selectedStation ? 13 : 7);
    });
    viewer.scene.requestRender();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [p.positions, p.replayPosition, p.selectedTrain, p.selectedStation, p.settings.trainModels, p.settings.labels, ready]);

  // --- layer toggles + imagery switch ---
  const applySettings = () => {
    const viewer = viewerRef.current, Cesium = CesiumRef.current;
    if (!viewer || !Cesium) return;
    const s = settingsRef.current;
    routeEntities.current.forEach((ent) => { ent.show = s.routes; });
    stationEntities.current.forEach((ent) => { ent.show = s.stations; });
    zoneEntities.current.forEach((ent) => { ent.show = s.zoneExtents; });
    if (boundaryDs.current) boundaryDs.current.show = s.boundary;
    trainModels.current.forEach((parts) => parts.forEach((b: any) => { b.show = s.trainModels; }));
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
        <b>India</b> · orange lines = schematic routes · cyan dots = stations · markers = trains (click)
        {p.settings.trainModels && <> · train models exaggerated scale</>}
        {p.settings.zoneExtents && <> · zone hulls indicative, not official boundaries</>}
      </div>
    </>
  );
}
