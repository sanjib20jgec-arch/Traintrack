import { createServer, request as httpRequest } from "node:http";
import { request as httpsRequest } from "node:https";
import type { IncomingMessage } from "node:http";
import type { Duplex } from "node:stream";
import next from "next";
import { WebSocket, WebSocketServer } from "ws";
import { getEngine } from "./lib/server/railEngine";

const port = Number(process.env.PORT || 3000);
const hostname = "0.0.0.0";
const dev = process.env.NODE_ENV !== "production";
const backendUrl = process.env.NEXT_BACKEND_URL?.trim() || "";
const engine = getEngine();
const clients = new Set<WebSocket>();
const wss = new WebSocketServer({ noServer: true, perMessageDeflate: false });

function encodeAll(): Buffer {
  const frames: Buffer[] = [];
  for (const train of engine.live.values()) {
    if (!/^\d+$/.test(train.train_number)) continue;
    const number = Number(train.train_number);
    if (!Number.isSafeInteger(number) || number < -(2 ** 31) || number > 2 ** 31 - 1) continue;
    const frame = Buffer.alloc(16);
    frame.writeInt32BE(number, 0);
    frame.writeInt32BE(Math.round(train.lng * 100000), 4);
    frame.writeInt32BE(Math.round(train.lat * 100000), 8);
    const heading = ((train.heading % 360) + 360) % 360;
    frame.writeUInt16BE(Math.round(heading * 100) % 36000, 12);
    frame.writeUInt16BE(Math.max(0, Math.min(65535, Math.trunc(train.delay_minutes))), 14);
    frames.push(frame);
  }
  return Buffer.concat(frames);
}

function originAllowed(origin: string | undefined): boolean {
  if (!origin) return true;
  const configured = (process.env.BR3D_WS_ALLOWED_ORIGINS || process.env.BR3D_CORS_ORIGINS || "")
    .split(",").map((value) => value.trim()).filter(Boolean);
  return configured.length === 0 || configured.includes("*") || configured.includes(origin);
}

function rejectSocket(socket: Duplex, status = "403 Forbidden"): void {
  socket.write(`HTTP/1.1 ${status}\r\nConnection: close\r\nContent-Length: 0\r\n\r\n`);
  socket.destroy();
}

/** Forward the HTTP upgrade and then tunnel bytes. Next rewrites do not proxy
 * WebSocket upgrades, so this small server owns only that protocol transition.
 */
function proxyUpgrade(req: IncomingMessage, socket: Duplex, head: Buffer): void {
  const target = new URL("/api/v1/stream", backendUrl);
  const transport = target.protocol === "https:" ? httpsRequest : httpRequest;
  let clientHead = head;
  const proxyRequest = transport({
    protocol: target.protocol,
    hostname: target.hostname,
    port: target.port || (target.protocol === "https:" ? 443 : 80),
    path: `${target.pathname}${target.search}`,
    method: "GET",
    headers: {
      ...req.headers,
      host: target.host,
      connection: "Upgrade",
      upgrade: "websocket",
    },
  });
  proxyRequest.on("upgrade", (response, proxySocket, proxyHead) => {
    const lines = [`HTTP/1.1 ${response.statusCode || 101} ${response.statusMessage || "Switching Protocols"}`];
    for (const [key, value] of Object.entries(response.headers)) {
      if (value !== undefined) lines.push(`${key}: ${Array.isArray(value) ? value.join(", ") : value}`);
    }
    socket.write(`${lines.join("\r\n")}\r\n\r\n`);
    if (proxyHead.length) socket.write(proxyHead);
    if (clientHead.length) proxySocket.write(clientHead);
    clientHead = Buffer.alloc(0);
    proxySocket.pipe(socket);
    socket.pipe(proxySocket);
  });
  proxyRequest.on("response", () => socket.destroy());
  proxyRequest.on("error", () => socket.destroy());
  proxyRequest.end();
}

wss.on("connection", (socket) => {
  clients.add(socket);
  if (!backendUrl) socket.send(encodeAll(), { binary: true });
  socket.on("close", () => clients.delete(socket));
  socket.on("error", () => clients.delete(socket));
  socket.on("message", (message) => {
    if (message.toString() === "ping") socket.send("pong");
  });
});

async function main() {
  const app = next({ dev, hostname, port });
  await app.prepare();
  // getRequestHandler() installs Next's own upgrade listener on the first HTTP
  // request. Use the prepared raw handler so this server has exactly one owner
  // for each upgrade path (including HMR and the telemetry proxy).
  const handle = (app as unknown as {
    requestHandler: ReturnType<typeof app.getRequestHandler>;
  }).requestHandler;
  const nextUpgradeHandler = app.getUpgradeHandler();
  const server = createServer((req, res) => handle(req, res));

  server.on("upgrade", (req, socket, head) => {
    const pathname = new URL(req.url || "/", "http://proxy.invalid").pathname;
    if (pathname !== "/api/v1/stream") {
      nextUpgradeHandler(req, socket, head);
      return;
    }
    if (!originAllowed(req.headers.origin)) {
      rejectSocket(socket);
      return;
    }
    const maximum = Number(process.env.BR3D_WS_MAX_CONNECTIONS || 500);
    if (maximum > 0 && clients.size >= maximum) {
      rejectSocket(socket, "503 Service Unavailable");
      return;
    }
    if (backendUrl) {
      proxyUpgrade(req, socket, head);
      return;
    }
    wss.handleUpgrade(req, socket, head, (webSocket) => {
      wss.emit("connection", webSocket, req);
    });
  });

  if (!backendUrl) {
    const broadcast = setInterval(() => {
      engine.ensureTick();
      const payload = encodeAll();
      for (const client of clients) {
        if (client.readyState === WebSocket.OPEN) client.send(payload, { binary: true });
      }
    }, 2000);
    broadcast.unref();
    const ping = setInterval(() => {
      for (const client of clients) {
        if (client.readyState === WebSocket.OPEN) client.ping();
      }
    }, 20000);
    ping.unref();
  }

  server.listen(port, hostname, () => {
    console.log(`Bharat Rail frontend ready on http://${hostname}:${port} (${dev ? "dev" : "production"})`);
  });

  const shutdown = () => {
    for (const client of clients) client.close(1001, "server shutdown");
    wss.close();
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
