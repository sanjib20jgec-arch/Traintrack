import { createServer, type Server } from "node:http";
import { once } from "node:events";
import { afterEach, describe, expect, it } from "vitest";
import {
  applySecurityHeaders,
  handleBackendRequest,
  isBackendPath,
  parseBackendUrl,
} from "../lib/serverProxy";

const servers: Server[] = [];

async function listen(server: Server): Promise<string> {
  servers.push(server);
  server.listen(0, "127.0.0.1");
  await once(server, "listening");
  const address = server.address();
  if (!address || typeof address === "string") throw new Error("Missing test server address");
  return `http://127.0.0.1:${address.port}`;
}

afterEach(async () => {
  await Promise.all(servers.splice(0).map((server) => new Promise<void>((resolve) => {
    server.closeAllConnections();
    server.close(() => resolve());
  })));
});

describe("runtime backend proxy", () => {
  it("owns only FastAPI paths", () => {
    expect(isBackendPath("/api/v1/trains")).toBe(true);
    expect(isBackendPath("/api/v1")).toBe(true);
    expect(isBackendPath("/metrics")).toBe(true);
    expect(isBackendPath("/")).toBe(false);
    expect(isBackendPath("/_next/static/app.js")).toBe(false);
  });

  it("validates backend URLs and rejects credentials", () => {
    expect(parseBackendUrl("")?.origin).toBeUndefined();
    expect(parseBackendUrl("http://backend:8000/")?.pathname).toBe("/");
    expect(() => parseBackendUrl("ftp://backend:8000")).toThrow(/http/);
    expect(() => parseBackendUrl("http://user:pass@backend:8000")).toThrow(/credentials/);
  });

  it("streams method, query, body, and response through the proxy", async () => {
    const backend = createServer((request, response) => {
      let body = "";
      request.setEncoding("utf8");
      request.on("data", (chunk) => { body += chunk; });
      request.on("end", () => {
        response.writeHead(201, { "content-type": "application/json", "x-runtime": "fastapi" });
        response.end(JSON.stringify({
          method: request.method,
          url: request.url,
          body,
          forwardedHost: request.headers["x-forwarded-host"],
          forwardedProto: request.headers["x-forwarded-proto"],
        }));
      });
    });
    const backendUrl = new URL(await listen(backend));
    const frontend = createServer((request, response) => {
      applySecurityHeaders(response);
      if (!handleBackendRequest(request, response, backendUrl)) {
        response.writeHead(200);
        response.end("next");
      }
    });
    const frontendUrl = await listen(frontend);

    const response = await fetch(`${frontendUrl}/api/v1/trains/?page=2`, {
      method: "POST",
      headers: { "content-type": "text/plain" },
      body: "payload",
    });
    expect(response.status).toBe(201);
    expect(response.headers.get("x-runtime")).toBe("fastapi");
    expect(await response.json()).toEqual({
      method: "POST",
      url: "/api/v1/trains/?page=2",
      body: "payload",
      forwardedHost: new URL(frontendUrl).host,
      forwardedProto: "http",
    });
  });

  it("returns an honest 502 when the backend connection fails", async () => {
    const backend = createServer((request) => request.socket.destroy());
    const backendUrl = new URL(await listen(backend));
    const frontend = createServer((request, response) => {
      applySecurityHeaders(response);
      if (!handleBackendRequest(request, response, backendUrl)) {
        response.writeHead(200);
        response.end("next");
      }
    });
    const frontendUrl = await listen(frontend);
    const response = await fetch(`${frontendUrl}/api/v1/health`);
    expect(response.status).toBe(502);
    expect(response.headers.get("x-content-type-options")).toBe("nosniff");
    expect(await response.json()).toEqual({ detail: "Backend unavailable" });
  });

  it("returns an honest 503 when no backend is configured", async () => {
    const frontend = createServer((request, response) => {
      applySecurityHeaders(response);
      if (!handleBackendRequest(request, response, null)) {
        response.writeHead(200);
        response.end("next");
      }
    });
    const frontendUrl = await listen(frontend);
    const apiResponse = await fetch(`${frontendUrl}/api/v1/health`);
    expect(apiResponse.status).toBe(503);
    expect(apiResponse.headers.get("x-frame-options")).toBe("DENY");
    expect(apiResponse.headers.get("content-security-policy")).toContain("frame-ancestors 'none'");
    expect(await apiResponse.json()).toEqual({
      detail: "Backend proxy is not configured; set NEXT_BACKEND_URL",
    });
    expect(await (await fetch(`${frontendUrl}/`)).text()).toBe("next");
  });
});
