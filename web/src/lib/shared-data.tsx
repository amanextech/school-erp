"use client";

/**
 * PERF-FIX-001: the two answers many screens ask for, fetched once and shared.
 *
 * - Deployment capabilities: the same for everyone.
 * - The signed-in account's legal status: held for one account and sign-in at a time, and
 *   forgotten when the session ends.
 *
 * Nothing about roles, permissions or an institution's records belongs here. Memory only.
 * A failed answer is never kept as data: callers see "failed" and the next mount asks again.
 * Without the provider (a component rendered on its own) each caller holds its own copy.
 */

import { createContext, useContext, useEffect, useState, useSyncExternalStore, type ReactNode } from "react";

import { getCapabilities } from "./api/auth";
import { sessionState, type ApiResult } from "./api/client";
import { getAccountLegalStatus } from "./api/legal";
import type { Resource } from "./use-resource";

/** After this long, the next screen that needs an answer asks the server again. */
export const SHARED_DATA_TTL_MS = 5 * 60_000;

const LOADING = { state: "loading" } as const;

function createStore<T>(load: () => Promise<ApiResult<T>>) {
  let held: { key: string; resource: Resource<T>; at: number | null } = {
    key: "",
    resource: LOADING,
    at: null,
  };
  let inFlight: { key: string; done: Promise<void> } | null = null;
  const listeners = new Set<() => void>();

  const hold = (key: string, resource: Resource<T>, at: number | null) => {
    held = { key, resource, at };
    listeners.forEach((listener) => listener());
  };

  const fetch = (key: string) => {
    const entry = { key, done: Promise.resolve() };
    inFlight = entry;
    entry.done = load().then((result) => {
      // Superseded by a later request, another account or sign-out: discard.
      if (inFlight !== entry) return;
      inFlight = null;
      if (result.ok) hold(key, { state: "ready", data: result.data }, performance.now());
      else hold(key, { state: "failed", failure: result }, null);
    });
    return entry.done;
  };

  return {
    subscribe(listener: () => void) {
      listeners.add(listener);
      return () => {
        listeners.delete(listener);
      };
    },
    get: (key: string): Resource<T> => (held.key === key ? held.resource : LOADING),
    /** Ask only if there is no fresh answer and none is on its way. */
    ensure(key: string) {
      if (held.key !== key) hold(key, LOADING, null);
      else if (held.at !== null && performance.now() - held.at < SHARED_DATA_TTL_MS) return;
      if (inFlight?.key !== key) void fetch(key);
    },
    /** Always ask again, after a change or at the person's request. */
    reload(key: string) {
      if (held.key !== key || held.resource.state === "failed") hold(key, LOADING, null);
      return fetch(key);
    },
    clear() {
      inFlight = null;
      hold("", LOADING, null);
    },
  };
}

type Store<T> = ReturnType<typeof createStore<T>>;

const createStores = () => ({
  capabilities: createStore(getCapabilities),
  legalStatus: createStore(() => getAccountLegalStatus()),
});

const SharedData = createContext<ReturnType<typeof createStores> | null>(null);

export function SharedDataProvider({ children }: { children: ReactNode }) {
  const [stores] = useState(createStores);
  useEffect(
    () =>
      sessionState.subscribe(() => {
        if (sessionState.isEnded()) stores.legalStatus.clear();
      }),
    [stores],
  );
  return <SharedData.Provider value={stores}>{children}</SharedData.Provider>;
}

function useStores() {
  const shared = useContext(SharedData);
  const [own] = useState(() => shared ?? createStores());
  return shared ?? own;
}

export const useCapabilitiesStore = () => useStores().capabilities;
export const useLegalStatusStore = () => useStores().legalStatus;

/** The held answer for `key`, asking for one when needed. `revisit` re-checks its age. */
export function useShared<T>(store: Store<T>, key: string, revisit?: unknown): Resource<T> {
  const resource = useSyncExternalStore(
    store.subscribe,
    () => store.get(key),
    () => LOADING,
  );
  useEffect(() => {
    store.ensure(key);
  }, [store, key, revisit]);
  return resource;
}
