"use client";
import { useEffect, useRef, useState } from "react";
import { telemetryWsUrl } from "../lib/api";
import type { LiveFrame } from "../lib/types";

/** Decodes the 16-byte big-endian binary frames:
 * [train:int32][lng*1e5:int32][lat*1e5:int32][heading*100:uint16][delay:uint16] */
export function decodeFrames(buf: ArrayBuffer): LiveFrame[] {
  const view = new DataView(buf);
  const frames: LiveFrame[] = [];
  for (let off = 0; off + 16 <= buf.byteLength; off += 16) {
    const train = view.getInt32(off, false);
    const lng = view.getInt32(off + 4, false) / 100000;
    const lat = view.getInt32(off + 8, false) / 100000;
    const heading = view.getUint16(off + 12, false) / 100;
    const delay = view.getUint16(off + 14, false);
    frames.push({ train_number: String(train), lat, lng, heading, delay_minutes: delay });
  }
  return frames;
}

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
