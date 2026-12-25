"use client";
import { useEffect, useRef, useState } from "react";
import { telemetryWsUrl } from "../lib/api";
import { decodeFrames } from "../lib/telemetry";
import type { LiveFrame } from "../lib/types";

export { decodeFrames } from "../lib/telemetry";

export function useTelemetry() {
  const [live, setLive] = useState<Map<string, LiveFrame>>(new Map());
  const [connected, setConnected] = useState(false);
  const retry = useRef(0);

  useEffect(() => {
    let ws: WebSocket | null = null;
    let closed = false;
    let timer: ReturnType<typeof setTimeout>;

    const connect = () => {
      try {
        ws = new WebSocket(telemetryWsUrl());
      } catch {
        timer = setTimeout(connect, 3000);
        return;
      }
      ws.binaryType = "arraybuffer";
      ws.onopen = () => { setConnected(true); retry.current = 0; };
      ws.onmessage = (ev) => {
        if (ev.data instanceof ArrayBuffer && ev.data.byteLength >= 16) {
          const frames = decodeFrames(ev.data);
          setLive((prev) => {
            const next = new Map(prev);
            for (const f of frames) next.set(f.train_number, f);
            return next;
          });
        }
      };
      ws.onclose = () => {
        setConnected(false);
        if (!closed) {
          retry.current += 1;
          timer = setTimeout(connect, Math.min(2000 * retry.current, 10000));
        }
      };
      ws.onerror = () => { try { ws?.close(); } catch { /* ignore */ } };
    };

    connect();
    return () => { closed = true; clearTimeout(timer); ws?.close(); };
  }, []);

  return { live, connected };
}
