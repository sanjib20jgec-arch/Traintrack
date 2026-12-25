// Copy the CesiumJS 1.148 static build into public/cesium so it is served
// locally (no CDN dependency). Runs via predev/prebuild and is gitignored.
import { cpSync, existsSync, mkdirSync } from "node:fs";
import { dirname, join } from "node:path";
import { fileURLToPath } from "node:url";

const root = join(dirname(fileURLToPath(import.meta.url)), "..");
const src = join(root, "node_modules", "cesium", "Build", "Cesium");
const dest = join(root, "public", "cesium");

if (!existsSync(join(src, "Cesium.js"))) {
  console.warn(`[copy-cesium] Cesium build not found at ${src} — run npm install first. Skipping.`);
  process.exit(0);
}
mkdirSync(dest, { recursive: true });
cpSync(src, dest, { recursive: true });
console.log("[copy-cesium] Copied Cesium build to public/cesium");
