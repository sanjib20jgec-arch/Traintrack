import { describe, expect, it } from "vitest";
import { settleAll } from "../lib/settled";

describe("settleAll (partial dashboard refresh)", () => {
  it("keeps fulfilled values when another source fails", async () => {
    const { values, failed } = await settleAll({
      overview: Promise.resolve({ trains: 111 }),
      analytics: Promise.reject(new Error("429 rate limited")),
      alerts: Promise.resolve({ alerts: [], total: 0 }),
    });
    expect(values.overview).toEqual({ trains: 111 });
    expect(values.alerts).toEqual({ alerts: [], total: 0 });
    expect(failed).toEqual(["analytics"]);
  });

  it("reports every failing source and no values when all fail", async () => {
    const { values, failed } = await settleAll({
      a: Promise.reject(new Error("boom")),
      b: Promise.reject(new Error("boom")),
    });
    expect(failed).toEqual(["a", "b"]);
    expect(Object.keys(values)).toEqual([]);
  });

  it("treats a self-caught source as fulfilled (null is a valid value)", async () => {
    const { values, failed } = await settleAll({
      feedStats: Promise.reject(new Error("x")).catch(() => null),
    });
    expect(values.feedStats).toBeNull();
    expect(failed).toEqual([]);
  });
});
