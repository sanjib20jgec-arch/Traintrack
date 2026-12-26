import { createServer, type IncomingMessage } from "node:http";
import type { Duplex } from "node:stream";
import next from "next";
import {
  applySecurityHeaders,
  handleBackendRequest,
  parseBackendUrl,
  proxyUpgrade,
} from "./lib/serverProxy";

const port = Number(process.env.PORT || 3000);
const hostname = "0.0.0.0";
const dev = process.env.NODE_ENV !== "production";
// This is deliberately read at process runtime, not inlined into the browser
// bundle or frozen into next.config's build-time rewrites.
const backend = parseBackendUrl(process.env.NEXT_BACKEND_URL);

function originAllowed(origin: string | undefined, request: IncomingMessage): boolean {
  if (!origin) return true; // non-browser clients
  const configured = (process.env.BR3D_WS_ALLOWED_ORIGINS || process.env.BR3D_CORS_ORIGINS || "")
    .split(",")
    .map((value) => value.trim())
    .filter(Boolean);
  if (configured.length > 0) return configured.includes("*") || configured.includes(origin);
  if (dev) return true; // explicit local DEMO mode
  // Production proxy mode permits only the request's own origin unless an
  // explicit allowlist was supplied. The backend applies its own policy too.
  const host = request.headers.host;
  const protocol = request.headers["x-forwarded-proto"] || "http";
  return Boolean(host && origin === `${protocol}://${host}`);
}

function rejectSocket(socket: Duplex, status = "403 Forbidden"): void {
  socket.write(`HTTP/1.1 ${status}\r\nConnection: close\r\nContent-Length: 0\r\n\r\n`);
  socket.destroy();
}

async function main() {
  const app = next({ dev, hostname, port });
  await app.prepare();
  // Use the prepared raw handler so this server has exactly one owner for each
  // HTTP upgrade path (Next HMR and the FastAPI telemetry tunnel).
  const handle = (app as unknown as {
    requestHandler: ReturnType<typeof app.getRequestHandler>;
  }).requestHandler;
  const nextUpgradeHandler = app.getUpgradeHandler();

  const server = createServer((request, response) => {
    applySecurityHeaders(response, dev);
    if (handleBackendRequest(request, response, backend)) return;
    handle(request, response);
  });

  let activeStreams = 0;
  server.on("upgrade", (request, socket, head) => {
    const pathname = new URL(request.url || "/", "http://proxy.invalid").pathname;
    if (pathname !== "/api/v1/stream") {
      nextUpgradeHandler(request, socket, head);
      return;
    }
    if (!backend) {
      rejectSocket(socket, "503 Service Unavailable");
      return;
    }
    if (!originAllowed(request.headers.origin, request)) {
      rejectSocket(socket);
      return;
    }
    const maximum = Number(process.env.BR3D_WS_MAX_CONNECTIONS || 500);
    if (maximum > 0 && activeStreams >= maximum) {
      rejectSocket(socket, "503 Service Unavailable");
      return;
    }
    activeStreams += 1;
    socket.once("close", () => { activeStreams -= 1; });
    proxyUpgrade(request, socket, head, backend);
  });

  server.listen(port, hostname, () => {
    const address = server.address();
    const actualPort = typeof address === "object" && address ? address.port : port;
    console.log(
      `TrainTrack ready on http://${hostname}:${actualPort} (${dev ? "development" : "production"}; ` +
        `backend=${backend ? backend.origin : "not configured"})`,
    );
  });

  const shutdown = () => {
    server.close(() => process.exit(0));
    setTimeout(() => process.exit(0), 3000).unref();
  };
  process.on("SIGTERM", shutdown);
  process.on("SIGINT", shutdown);
}

void main().catch((error) => {
  console.error(error);
  process.exit(1);
});
