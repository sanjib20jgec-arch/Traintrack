export interface MapPalette {
  background: string;
  backgroundCenter: string;
  grid: string;
  text: string;
  muted: string;
  accent: string;
  orange: string;
  green: string;
  red: string;
  amber: string;
  outline: string;
  labelBackground: string;
  station: string;
  routeOsm: string;
  routeMixed: string;
  routeSchematic: string;
  zoneColors: string[];
}

export const DEFAULT_MAP_PALETTE: MapPalette = {
  background: "#040b16", backgroundCenter: "#09192e", grid: "rgba(56, 189, 248, 0.09)",
  text: "#e2e8f0", muted: "#8aa3b8", accent: "#38bdf8", orange: "#fb923c",
  green: "#34d399", red: "#f87171", amber: "#fbbf24", outline: "#040c18",
  labelBackground: "rgba(4, 12, 24, 0.82)", station: "#22d3ee",
  routeOsm: "#84cc16", routeMixed: "#facc15", routeSchematic: "#38bdf8",
  zoneColors: ["#38bdf8", "#fb923c", "#34d399", "#f472b6", "#fbbf24", "#a78bfa", "#f87171"],
};

/** Read the active CSS theme once per theme change, not once per animation frame. */
export function readMapPalette(root?: HTMLElement): MapPalette {
  if (typeof window === "undefined" || !root) return DEFAULT_MAP_PALETTE;
  const styles = window.getComputedStyle(root);
  const read = (name: string, fallback: string) => styles.getPropertyValue(name).trim() || fallback;
  return {
    background: read("--map-bg", DEFAULT_MAP_PALETTE.background),
    backgroundCenter: read("--map-bg-center", DEFAULT_MAP_PALETTE.backgroundCenter),
    grid: read("--map-grid", DEFAULT_MAP_PALETTE.grid),
    text: read("--map-text", DEFAULT_MAP_PALETTE.text),
    muted: read("--muted", DEFAULT_MAP_PALETTE.muted),
    accent: read("--accent", DEFAULT_MAP_PALETTE.accent),
    orange: read("--orange", DEFAULT_MAP_PALETTE.orange),
    green: read("--green", DEFAULT_MAP_PALETTE.green),
    red: read("--red", DEFAULT_MAP_PALETTE.red),
    amber: read("--amber", DEFAULT_MAP_PALETTE.amber),
    outline: read("--map-outline", DEFAULT_MAP_PALETTE.outline),
    labelBackground: read("--map-label-bg", DEFAULT_MAP_PALETTE.labelBackground),
    station: read("--map-station", DEFAULT_MAP_PALETTE.station),
    routeOsm: read("--map-route-osm", DEFAULT_MAP_PALETTE.routeOsm),
    routeMixed: read("--map-route-mixed", DEFAULT_MAP_PALETTE.routeMixed),
    routeSchematic: read("--map-route-schematic", DEFAULT_MAP_PALETTE.routeSchematic),
    zoneColors: DEFAULT_MAP_PALETTE.zoneColors.map((fallback, index) => read(`--zone-${index + 1}`, fallback)),
  };
}

export function routeStrokeColor(source: string, palette: MapPalette): string {
  const normalized = source.toLowerCase();
  if (normalized === "osm") return palette.routeOsm;
  if (normalized === "mixed") return palette.routeMixed;
  return palette.routeSchematic;
}
