"use client";
import { useEffect, useRef, useState } from "react";
import { telemetryWsUrl } from "../lib/api";
import { decodeFrames, MAX_TELEMETRY_MESSAGE_BYTES, reconnectDelay } from "../lib/telemetry";
import type { LiveFrame } from "../lib/types";

export { decodeFrames } from "../lib/telemetry";

export function useTelemetry(activeTrainNumbers?: ReadonlySet<string>) {
  const [live, setLive] = useState<Map<string, LiveFrame>>(new Map());
  const [connected, setConnected] = useState(false);
  const [lastFrameAt, setLastFrameAt] = useState<Date | null>(null);
  const [stale, setStale] = useState(false);
  const retry = useRef(0);
  const activeRef = useRef<ReadonlySet<string> | null>(activeTrainNumbers ?? null);

  useEffect(() => {
    activeRef.current = activeTrainNumbers ?? null;
    if (!activeTrainNumbers) return;
    // Remove frames as soon as REST says a train left the roster. Merely
    // hiding it in the map would let an old frame reappear if it returns.
    setLive((prev) => {
      const next = new Map(
        [...prev].filter(([number]) => activeTrainNumbers.has(number)),
      );
      return next.size === prev.size ? prev : next;
    });
  }, [activeTrainNumbers]);

  useEffect(() => {
    let ws: WebSocket | null = null;
    let closed = false;
    let timer: ReturnType<typeof setTimeout> | undefined;
    let lastFrameMs = 0;

    const schedule = () => {
      if (closed) return;
      retry.current += 1;
      // Exponential backoff with a small jitter avoids a reconnect storm.
      timer = setTimeout(connect, reconnectDelay(retry.current));
    };

    const connect = () => {
      if (closed) return;
      try {
        ws = new WebSocket(telemetryWsUrl());
      } catch {
        schedule();
        return;
      }
      ws.binaryType = "arraybuffer";
      ws.onopen = () => {
        if (closed) return;
        setConnected(true);
        retry.current = 0;
      };
      ws.onmessage = (ev) => {
        if (closed) return;
        // The server uses an application-level text ping; reply so its
        // keepalive/pong path is exercised without contaminating binary frames.
        if (typeof ev.data === "string") {
          if (ev.data === "ping" && ws?.readyState === WebSocket.OPEN) ws.send("ping");
          return;
        }
        if (ev.data instanceof ArrayBuffer) {
          if (ev.data.byteLength > MAX_TELEMETRY_MESSAGE_BYTES) {
            ws?.close(1009, "Telemetry message too large");
            return;
          }
          if (ev.data.byteLength >= 16) {
            // decodeFrames ignores a trailing partial frame; a malformed middle
            // frame is never allowed to shift subsequent offsets.
            const frames = decodeFrames(ev.data).filter((frame) =>
              !activeRef.current || activeRef.current.has(frame.train_number)
            );
            // An invalid/empty payload, or only frames for an already removed
            // train, is not evidence of a fresh observation for this roster.
            if (frames.length === 0) return;
            const receivedAt = new Date().toISOString();
            lastFrameMs = Date.now();
            setLastFrameAt(new Date(lastFrameMs));
            setStale(false);
            setLive((prev) => {
              const next = new Map(prev);
              for (const f of frames) next.set(f.train_number, { ...f, received_at: receivedAt });
              return next;
            });
          }
        }
      };
      ws.onclose = () => {
        if (closed) return;
        setConnected(false);
        schedule();
      };
      ws.onerror = () => { try { ws?.close(); } catch { /* ignore */ } };
    };

    const freshnessTimer = setInterval(() => {
      if (lastFrameMs && Date.now() - lastFrameMs > 60000) setStale(true);
    }, 15000);
    connect();
    return () => {
      closed = true;
      if (timer) clearTimeout(timer);
      clearInterval(freshnessTimer);
      ws?.close();
    };
  }, []);

  return { live, connected, lastFrameAt, stale };
}
