import { request as httpRequest, type IncomingMessage, type ServerResponse } from "node:http";
import { request as httpsRequest } from "node:https";
import type { Duplex } from "node:stream";

/** Paths owned by FastAPI. Everything else belongs to Next.js. */
export function isBackendPath(pathname: string): boolean {
  return pathname === "/metrics" || pathname === "/api/v1" || pathname.startsWith("/api/v1/");
}

/**
 * Parse the backend URL once at process startup. Keeping this runtime-only
 * avoids Next's build-time NEXT_PUBLIC/rewrite configuration surprises.
 */
export function parseBackendUrl(raw: string | undefined): URL | null {
  const value = raw?.trim() || "";
  if (!value) return null;
  let parsed: URL;
  try {
    parsed = new URL(value);
  } catch {
    throw new Error("NEXT_BACKEND_URL must be a valid absolute HTTP(S) URL");
  }
  if (parsed.protocol !== "http:" && parsed.protocol !== "https:") {
    throw new Error("NEXT_BACKEND_URL must use http:// or https://");
  }
  if (parsed.username || parsed.password) {
    throw new Error("NEXT_BACKEND_URL must not contain credentials");
  }
  parsed.pathname = parsed.pathname.replace(/\/+$/, "") || "/";
  return parsed;
}

function requestTarget(backend: URL, requestUrl: string): URL {
  const incoming = new URL(requestUrl || "/", "http://proxy.invalid");
  const target = new URL(backend);
  const basePath = backend.pathname === "/" ? "" : backend.pathname.replace(/\/+$/, "");
  target.pathname = `${basePath}${incoming.pathname}` || "/";
  target.search = incoming.search;
  return target;
}

function proxyHeaders(request: IncomingMessage, target: URL) {
  return {
    ...request.headers,
    host: target.host,
    "x-forwarded-host": request.headers.host || target.host,
    "x-forwarded-proto": request.headers["x-forwarded-proto"] || "http",
    "x-forwarded-for": request.headers["x-forwarded-for"] || request.socket.remoteAddress || "",
  };
}

/** Browser-facing headers are applied by the Node server for Next responses. */
export function applySecurityHeaders(response: ServerResponse, dev = false): void {
  response.setHeader("x-content-type-options", "nosniff");
  response.setHeader("x-frame-options", "DENY");
  response.setHeader("referrer-policy", "no-referrer");
  response.setHeader("permissions-policy", "camera=(), microphone=(), geolocation=()");
  response.setHeader("strict-transport-security", "max-age=31536000; includeSubDomains");
  const scriptSrc = dev ? "'self' 'unsafe-inline' 'unsafe-eval'" : "'self' 'unsafe-inline'";
  response.setHeader(
    "content-security-policy",
    `default-src 'self'; script-src ${scriptSrc}; style-src 'self' 'unsafe-inline'; ` +
      "img-src 'self' data: blob:; font-src 'self' data:; connect-src 'self' ws: wss:; " +
      "frame-ancestors 'none'; base-uri 'self'; form-action 'self'",
  );
}

function sendJson(response: ServerResponse, status: number, detail: string): void {
  if (response.headersSent) {
    response.destroy();
    return;
  }
  response.writeHead(status, {
    "content-type": "application/json; charset=utf-8",
    "cache-control": "no-store",
  });
  response.end(JSON.stringify({ detail }));
}

/** Proxy one HTTP request without buffering its body or response. */
export function proxyHttpRequest(
  request: IncomingMessage,
  response: ServerResponse,
  backend: URL,
): void {
  const target = requestTarget(backend, request.url || "/");
  const transport = target.protocol === "https:" ? httpsRequest : httpRequest;
  const proxyRequest = transport(
    {
      protocol: target.protocol,
      hostname: target.hostname,
      port: target.port || (target.protocol === "https:" ? 443 : 80),
      path: `${target.pathname}${target.search}`,
      method: request.method,
      headers: proxyHeaders(request, target),
    },
    (proxyResponse) => {
      response.writeHead(proxyResponse.statusCode || 502, proxyResponse.headers);
      proxyResponse.pipe(response);
    },
  );
  proxyRequest.setTimeout(30_000, () => proxyRequest.destroy(new Error("Backend request timed out")));
  proxyRequest.on("error", () => {
    sendJson(response, 502, "Backend unavailable");
  });
  request.pipe(proxyRequest);
}

/**
 * Handle an API request when it belongs to FastAPI. Returns false for normal
 * Next.js pages/assets so the caller can delegate them to Next.
 */
export function handleBackendRequest(
  request: IncomingMessage,
  response: ServerResponse,
  backend: URL | null,
): boolean {
  const pathname = new URL(request.url || "/", "http://proxy.invalid").pathname;
  if (!isBackendPath(pathname)) return false;
  if (!backend) {
    sendJson(response, 503, "Backend proxy is not configured; set NEXT_BACKEND_URL");
    return true;
  }
  proxyHttpRequest(request, response, backend);
  return true;
}

/** Tunnel a WebSocket upgrade to FastAPI without interpreting telemetry bytes. */
export function proxyUpgrade(
  request: IncomingMessage,
  socket: Duplex,
  head: Buffer,
  backend: URL,
): void {
  const target = requestTarget(backend, request.url || "/api/v1/stream");
  const transport = target.protocol === "https:" ? httpsRequest : httpRequest;
  const proxyRequest = transport({
    protocol: target.protocol,
    hostname: target.hostname,
    port: target.port || (target.protocol === "https:" ? 443 : 80),
    path: `${target.pathname}${target.search}`,
    method: "GET",
    headers: {
      ...proxyHeaders(request, target),
      connection: "Upgrade",
      upgrade: "websocket",
    },
  });

  proxyRequest.on("upgrade", (response, proxySocket, proxyHead) => {
    const status = response.statusCode || 101;
    const lines = [`HTTP/1.1 ${status} ${response.statusMessage || ""}`.trim()];
    for (const [key, value] of Object.entries(response.headers)) {
      if (value !== undefined) lines.push(`${key}: ${Array.isArray(value) ? value.join(", ") : value}`);
    }
    socket.write(`${lines.join("\r\n")}\r\n\r\n`);
    if (proxyHead.length) socket.write(proxyHead);
    if (head.length) proxySocket.write(head);
    proxySocket.on("error", () => socket.destroy());
    socket.on("error", () => proxySocket.destroy());
    proxySocket.pipe(socket);
    socket.pipe(proxySocket);
  });
  proxyRequest.on("response", (response) => {
    response.resume();
    const status = response.statusCode || 502;
    socket.write(
      `HTTP/1.1 ${status} ${response.statusMessage || "Bad Gateway"}\r\n` +
        "Connection: close\r\nContent-Length: 0\r\n\r\n",
    );
    socket.destroy();
  });
  proxyRequest.on("error", () => socket.destroy());
  proxyRequest.setTimeout(30_000, () => proxyRequest.destroy(new Error("Backend upgrade timed out")));
  proxyRequest.end();
}
