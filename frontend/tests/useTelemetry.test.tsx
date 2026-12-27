/** @vitest-environment jsdom */
import { act, cleanup, renderHook } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";
import { useTelemetry } from "../hooks/useTelemetry";
import { encodeFrame } from "../lib/telemetry";

const sockets: MockWebSocket[] = [];

class MockWebSocket {
  static readonly OPEN = 1;
  readonly url: string;
  readyState = 0;
  binaryType = "blob";
  onopen: ((event: Event) => void) | null = null;
  onmessage: ((event: MessageEvent) => void) | null = null;
  onclose: (() => void) | null = null;
  onerror: (() => void) | null = null;
  send = vi.fn();
  close = vi.fn(() => { this.readyState = 3; });

  constructor(url: string) {
    this.url = url;
    sockets.push(this);
  }

  emit(data: ArrayBuffer) {
    this.onmessage?.({ data } as MessageEvent);
  }
}

afterEach(() => {
  cleanup();
  sockets.length = 0;
  vi.unstubAllGlobals();
  vi.clearAllMocks();
});

describe("telemetry roster reconciliation", () => {
  it("prunes removed trains and rejects their later frames", () => {
    vi.stubGlobal("WebSocket", MockWebSocket);
    const { result, rerender } = renderHook(
      ({ active }: { active: ReadonlySet<string> }) => useTelemetry(active),
      { initialProps: { active: new Set(["12951", "99999"]) } },
    );
    const socket = sockets[0];
    const first = encodeFrame(12951, 72, 20, 30, 4);
    const removed = encodeFrame(99999, 78, 25, 90, 8);
    const payload = new Uint8Array(32);
    payload.set(new Uint8Array(first), 0);
    payload.set(new Uint8Array(removed), 16);

    act(() => { socket.emit(payload.buffer); });
    expect(result.current.live.size).toBe(2);

    rerender({ active: new Set(["12951"]) });
    expect(result.current.live.has("99999")).toBe(false);
    expect(result.current.live.has("12951")).toBe(true);

    act(() => { socket.emit(removed); });
    expect(result.current.live.has("99999")).toBe(false);
    expect(result.current.live.size).toBe(1);
  });
});
