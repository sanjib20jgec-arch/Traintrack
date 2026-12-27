"use client";

import { useCallback, useEffect, useRef, useState } from "react";
import { api } from "../lib/api";
import type { DataContract } from "../lib/types";

/** Load contract metadata once, then refresh it slowly unless the user is busy. */
export function useDataContract(paused = false) {
  const [meta, setMeta] = useState<DataContract | null>(null);
  const [error, setError] = useState(false);
  const alive = useRef(true);
  const pausedRef = useRef(paused);
  const request = useRef(0);

  useEffect(() => { pausedRef.current = paused; }, [paused]);

  const load = useCallback(async () => {
    const id = ++request.current;
    try {
      const next = await api.meta();
      if (alive.current && id === request.current) {
        setMeta(next);
        setError(false);
      }
    } catch {
      // Keep the last good contract visible during a transient failure.
      if (alive.current && id === request.current) setError(true);
    }
  }, []);

  useEffect(() => {
    alive.current = true;
    void load();
    const timer = setInterval(() => {
      if (!pausedRef.current) void load();
    }, 30_000);
    return () => {
      alive.current = false;
      clearInterval(timer);
    };
  }, [load]);

  return { meta, error, refresh: load };
}
