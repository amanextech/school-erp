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

  useEffect(() => {
    loader.current = load;
  });

  /** Refresh in place: current data stays visible until the answer arrives. */
  const reload = useCallback(async () => {
    const mine = ++generation.current;
    const result = await loader.current();
    if (mine !== generation.current) return;
    setResource(
      result.ok ? { state: "ready", data: result.data } : { state: "failed", failure: result },
    );
  }, []);

  useEffect(() => {
    void reload();
    return () => {
      generation.current += 1;
      setResource({ state: "loading" });
    };
  }, [key, reload]);

  const retry = useCallback(() => {
    setResource({ state: "loading" });
    void reload();
  }, [reload]);

  return { resource, reload, retry };
}
