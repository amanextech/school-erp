"use client";

import { useCallback, useEffect, useRef, useState } from "react";

import type { ApiFailure, ApiResult } from "./api/client";

export type Resource<T> =
  | { state: "loading" }
  | { state: "ready"; data: T }
  | { state: "failed"; failure: ApiFailure };

/**
 * Load a record for the screen that is currently visible.
 *
 * The data is dropped when the screen is left. With Cache Components, Next.js keeps
 * visited screens mounted but hidden; without this, one Trust's records would stay
 * in memory and reappear before the server had re-checked access.
 */
export function useResource<T>(load: () => Promise<ApiResult<T>>, key: string) {
  const [resource, setResource] = useState<Resource<T>>({ state: "loading" });
  const loader = useRef(load);
  const generation = useRef(0);
  /** The request a mount started for `key`, while it is still on its way. */
  const pending = useRef<{ key: string; request: Promise<ApiResult<T>> } | null>(null);

  useEffect(() => {
    loader.current = load;
  });

  const settle = useCallback(async (request: Promise<ApiResult<T>>) => {
    const mine = ++generation.current;
    const result = await request;
    if (mine !== generation.current) return;
    setResource(
      result.ok ? { state: "ready", data: result.data } : { state: "failed", failure: result },
    );
  }, []);

  /** Refresh in place: current data stays visible until the answer arrives. Always asks again. */
  const reload = useCallback(() => settle(loader.current()), [settle]);

  useEffect(() => {
    // PRE-COMMIT-HEALTH-001: a remount that follows at once (React Strict Mode runs every
    // mount effect twice in development) reuses the identical request still in flight for
    // the same key instead of sending a second one. Explicit reloads never reuse a request:
    // after a change or a refusal the answer must be fresh.
    let request = pending.current?.key === key ? pending.current.request : null;
    if (!request) {
      const started = loader.current();
      const entry = { key, request: started };
      pending.current = entry;
      void started.finally(() => {
        if (pending.current === entry) pending.current = null;
      });
      request = started;
    }
    void settle(request);
    return () => {
      generation.current += 1;
      setResource({ state: "loading" });
    };
  }, [key, settle]);

  const retry = useCallback(() => {
    setResource({ state: "loading" });
    void reload();
  }, [reload]);

  return { resource, reload, retry };
}
