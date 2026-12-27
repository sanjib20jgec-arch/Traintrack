/** @vitest-environment jsdom */
import { act, renderHook } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { api } from "../lib/api";
import { useRailData } from "../hooks/useRailData";
import { settleAll } from "../lib/settled";
import type { TrainListItem } from "../lib/types";

vi.mock("../lib/api", () => ({
  api: {
    overview: vi.fn(), allTrains: vi.fn(), alerts: vi.fn(), routes: vi.fn(),
    analytics: vi.fn(), zones: vi.fn(), stations: vi.fn(), feedStats: vi.fn(),
  },
}));
vi.mock("../lib/settled", () => ({
  settleAll: vi.fn(async () => ({ values: {}, failed: [] })),
}));

const mockedApi = api as unknown as Record<string, ReturnType<typeof vi.fn>>;

type RailSettlement = {
  values: { trains?: { trains: TrainListItem[] } };
  failed: string[];
};

function deferred<T>() {
  let resolve!: (value: T) => void;
  const promise = new Promise<T>((done) => { resolve = done; });
  return { promise, resolve };
}

const train = (number: string) => ({ train_number: number }) as TrainListItem;

beforeEach(() => {
  vi.useFakeTimers();
  for (const fn of Object.values(mockedApi)) fn.mockReset().mockResolvedValue({});
});

afterEach(() => {
  vi.useRealTimers();
  vi.clearAllMocks();
});

describe("dashboard refresh scheduling", () => {
  it("pauses background polls while busy and catches up on resume", async () => {
    const { rerender } = renderHook(({ paused }) => useRailData(paused), {
      initialProps: { paused: true },
    });
    await act(async () => { await Promise.resolve(); });
    const initialCalls = mockedApi.overview.mock.calls.length;
    expect(initialCalls).toBe(1);

    await act(async () => { await vi.advanceTimersByTimeAsync(10_000); });
    expect(mockedApi.overview).toHaveBeenCalledTimes(initialCalls);

    rerender({ paused: false });
    await act(async () => { await Promise.resolve(); });
    expect(mockedApi.overview).toHaveBeenCalledTimes(initialCalls + 1);

    await act(async () => { await vi.advanceTimersByTimeAsync(5000); });
    expect(mockedApi.overview).toHaveBeenCalledTimes(initialCalls + 2);
  });

  it("marks a settled pass with no core data as an error", async () => {
    vi.mocked(settleAll).mockResolvedValueOnce({
      values: {}, failed: ["overview", "trains"],
    });
    const { result } = renderHook(() => useRailData());
    await act(async () => { await Promise.resolve(); await Promise.resolve(); });
    expect(result.current.error).toBe(true);
    expect(result.current.connected).toBe(false);
  });

  it("ignores an older response that finishes after a newer refresh", async () => {
    const first = deferred<RailSettlement>();
    const second = deferred<RailSettlement>();
    vi.mocked(settleAll)
      .mockImplementationOnce(() => first.promise as never)
      .mockImplementationOnce(() => second.promise as never);
    const { result } = renderHook(() => useRailData());
    act(() => { result.current.refresh(); });

    await act(async () => {
      second.resolve({ values: { trains: { trains: [train("new")] } }, failed: [] });
      await second.promise;
    });
    expect(result.current.trains.map((item) => item.train_number)).toEqual(["new"]);

    await act(async () => {
      first.resolve({ values: { trains: { trains: [train("old")] } }, failed: [] });
      await first.promise;
    });
    expect(result.current.trains.map((item) => item.train_number)).toEqual(["new"]);
  });
});
