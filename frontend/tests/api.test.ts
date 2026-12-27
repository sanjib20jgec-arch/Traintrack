import { afterEach, describe, expect, it, vi } from "vitest";
import { api } from "../lib/api";

afterEach(() => {
  vi.useRealTimers();
  vi.unstubAllGlobals();
});

const jsonResponse = (body: unknown) => new Response(JSON.stringify(body), {
  status: 200,
  headers: { "content-type": "application/json" },
});

describe("API client resilience", () => {
  it("uses same-origin requests and parses JSON", async () => {
    const fetchMock = vi.fn().mockResolvedValue(new Response(JSON.stringify({ status: "healthy" }), {
      status: 200,
      headers: { "content-type": "application/json" },
    }));
    vi.stubGlobal("fetch", fetchMock);
    await expect(api.health()).resolves.toEqual({ status: "healthy" });
    expect(fetchMock.mock.calls[0][0]).toBe("/api/v1/health");
  });

  it("aborts a hung request instead of leaving polling pending", async () => {
    vi.useFakeTimers();
    vi.stubGlobal("fetch", vi.fn((_input: RequestInfo | URL, init?: RequestInit) =>
      new Promise((_resolve, reject) => {
        init?.signal?.addEventListener("abort", () => reject(new DOMException("Aborted", "AbortError")));
      }),
    ));
    const pending = api.health();
    const assertion = expect(pending).rejects.toMatchObject({ name: "AbortError" });
    await vi.advanceTimersByTimeAsync(12_000);
    await assertion;
  });

  it("loads every train page instead of truncating a large roster", async () => {
    const firstPage = Array.from({ length: 500 }, (_, index) => ({ train_number: String(index + 1) }));
    const fetchMock = vi.fn()
      .mockResolvedValueOnce(jsonResponse({
        trains: firstPage, total: 501, page: 1, pageSize: 500, roster_revision: "train-r1",
      }))
      .mockResolvedValueOnce(jsonResponse({
        trains: [{ train_number: "501" }], total: 501, page: 2, pageSize: 500, roster_revision: "train-r1",
      }));
    vi.stubGlobal("fetch", fetchMock);

    const result = await api.allTrains();
    expect(result.total).toBe(501);
    expect(result.trains).toHaveLength(501);
    expect(result.trains.at(-1)?.train_number).toBe("501");
    expect(fetchMock).toHaveBeenCalledTimes(2);
    expect(fetchMock.mock.calls[1][0]).toContain("page=2");
  });

  it("loads station pages without the old silent cutoff", async () => {
    const firstPage = Array.from({ length: 500 }, (_, index) => ({ code: `S${index + 1}` }));
    const fetchMock = vi.fn()
      .mockResolvedValueOnce(jsonResponse({
        stations: firstPage, total: 501, page: 1, pageSize: 500, roster_revision: "station-r1",
      }))
      .mockResolvedValueOnce(jsonResponse({
        stations: [{ code: "S501" }], total: 501, page: 2, pageSize: 500, roster_revision: "station-r1",
      }));
    vi.stubGlobal("fetch", fetchMock);

    const result = await api.stations();
    expect(result.stations).toHaveLength(501);
    expect(result.stations.at(-1)?.code).toBe("S501");
    expect(fetchMock).toHaveBeenCalledTimes(2);
  });

  it("loads the public data contract from the same-origin meta endpoint", async () => {
    const fetchMock = vi.fn().mockResolvedValue(jsonResponse({ contract_version: "1.0", mode: "DEMO" }));
    vi.stubGlobal("fetch", fetchMock);
    await expect(api.meta()).resolves.toMatchObject({ contract_version: "1.0", mode: "DEMO" });
    expect(fetchMock.mock.calls[0][0]).toBe("/api/v1/meta");
  });

  it("rejects a roster that changes between pages", async () => {
    const firstPage = Array.from({ length: 500 }, (_, index) => ({ train_number: String(index + 1) }));
    vi.stubGlobal("fetch", vi.fn()
      .mockResolvedValueOnce(jsonResponse({
        trains: firstPage, total: 501, page: 1, pageSize: 500,
      }))
      .mockResolvedValueOnce(jsonResponse({
        trains: [{ train_number: "501" }], total: 502, page: 2, pageSize: 500,
      })));

    await expect(api.allTrains()).rejects.toThrow("changed during pagination");
  });

  it("rejects a same-total roster replacement between pages", async () => {
    const firstPage = Array.from({ length: 500 }, (_, index) => ({ train_number: String(index + 1) }));
    vi.stubGlobal("fetch", vi.fn()
      .mockResolvedValueOnce(jsonResponse({
        trains: firstPage, total: 501, page: 1, pageSize: 500, roster_revision: "feed-old",
      }))
      .mockResolvedValueOnce(jsonResponse({
        trains: [{ train_number: "501" }], total: 501, page: 2, pageSize: 500, roster_revision: "feed-new",
      })));

    await expect(api.allTrains()).rejects.toThrow("changed during pagination");
  });
});
