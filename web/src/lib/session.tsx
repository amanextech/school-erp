"use client";

/**
 * Who is signed in and what they may do, as GET /auth/me reports it. This decides
 * what the screens offer; the server still decides every request.
 */

import {
  createContext,
  useCallback,
  useContext,
  useEffect,
  useMemo,
  useRef,
  useState,
  useSyncExternalStore,
  type ReactNode,
} from "react";

import { getMe, logout, type Me } from "./api/auth";
import {
  onAccessMayHaveChanged,
  rememberSession,
  sessionState,
  type ApiFailure,
  type ApiResult,
} from "./api/client";
import { useResource } from "./use-resource";
import { scopeMembership, useActiveWorkspaceInfo } from "./workspace-scope";

export type SessionStatus =
  | { state: "loading" }
  | { state: "signed_out"; byUser: boolean }
  | { state: "unavailable"; failure: ApiFailure }
  | { state: "ready"; me: Me };

type SessionValue = {
  status: SessionStatus;
  retry: () => void;
  signOut: () => Promise<ApiResult<{ status: string }>>;
};

/**
 * PERF-FIX-001: after a focus refresh has been answered, further focus events within this
 * time ask nothing. It only limits what returning to the tab re-reads: the server checks
 * every request, a 401 or 403 is acted on at once, and sign-out reaches other tabs directly.
 */
export const FOCUS_REFRESH_COOLDOWN_MS = 10_000;

/** Tells the other tabs of this browser that the person signed out. Carries no data. */
const AUTH_CHANNEL = "veenakshara-auth";

function announceSignOut() {
  if (typeof BroadcastChannel === "undefined") return;
  const channel = new BroadcastChannel(AUTH_CHANNEL);
  channel.postMessage("signed-out");
  channel.close();
}

export const SessionContext = createContext<SessionValue>({
  status: { state: "loading" },
  retry: () => {},
  signOut: logout,
});

export function SessionProvider({ children }: { children: ReactNode }) {
  const ended = useSyncExternalStore(sessionState.subscribe, sessionState.isEnded, () => false);
  const [signedOutByUser, setSignedOutByUser] = useState(false);
  const last = useRef<Me | null>(null);
  /** Whether the latest /auth/me was really answered (not kept through a dropped connection). */
  const answered = useRef(false);
  const focus = useRef({ busy: false, again: false, answeredAt: Number.NEGATIVE_INFINITY });

  const { resource, reload, retry } = useResource(async () => {
    const result = await getMe();
    answered.current = result.ok;
    if (result.ok) {
      last.current = result.data;
      rememberSession(result.data.session.id);
      return result;
    }
    // A dropped connection during a background refresh keeps what is on screen.
    if ((result.kind === "network" || result.kind === "error") && last.current) {
      return { ok: true, data: last.current };
    }
    last.current = null;
    // No /auth/me at all means no School ERP server is connected behind this site.
    if (result.kind === "not_found") {
      return { ok: false, kind: "network", message: "The VEENAKSHARA server is not connected." };
    }
    return result;
  }, "me");

  const tryAgain = useCallback(() => {
    setSignedOutByUser(false);
    sessionState.reset();
    retry();
  }, [retry]);

  // Permissions can change while a screen is open: re-read them after any change or
  // refusal, and when the person returns to the tab.
  useEffect(() => {
    const refresh = () => {
      if (!sessionState.isEnded()) void reload();
    };
    // Coming back to the tab also notices a sign-in completed in another one.
    // Focus events that arrive together share one request. One that arrives while it is on
    // its way is tried once more only if that request was not answered.
    const onFocus = async () => {
      const state = focus.current;
      if (state.busy) {
        state.again = true;
        return;
      }
      const ended = sessionState.isEnded();
      if (!ended && performance.now() - state.answeredAt < FOCUS_REFRESH_COOLDOWN_MS) return;
      state.busy = true;
      try {
        if (ended) {
          if ((await getMe()).ok) tryAgain();
          return;
        }
        await reload();
        if (answered.current) state.answeredAt = performance.now();
      } finally {
        const again = state.again;
        state.again = false;
        state.busy = false;
        if (again && !ended && !answered.current) void onFocus();
      }
    };
    const unsubscribe = onAccessMayHaveChanged(refresh);
    window.addEventListener("focus", onFocus);
    return () => {
      unsubscribe();
      window.removeEventListener("focus", onFocus);
    };
  }, [reload, tryAgain]);

  // Signing out in one tab removes what the others show.
  useEffect(() => {
    if (typeof BroadcastChannel === "undefined") return;
    const channel = new BroadcastChannel(AUTH_CHANNEL);
    channel.onmessage = () => {
      last.current = null;
      rememberSession(null);
      sessionState.end();
    };
    return () => channel.close();
  }, []);

  // A page restored whole from the browser's back/forward cache would show what was on it
  // before sign-out, so it is loaded again and the server asked who is signed in.
  useEffect(() => {
    const restored = (event: PageTransitionEvent) => {
      if (event.persisted) window.location.reload();
    };
    window.addEventListener("pageshow", restored);
    return () => window.removeEventListener("pageshow", restored);
  }, []);

  const status = useMemo<SessionStatus>(() => {
    if (ended) return { state: "signed_out", byUser: signedOutByUser };
    if (resource.state === "ready") return { state: "ready", me: resource.data };
    if (resource.state === "loading") return { state: "loading" };
    return resource.failure.kind === "unauthenticated"
      ? { state: "signed_out", byUser: false }
      : { state: "unavailable", failure: resource.failure };
  }, [ended, resource, signedOutByUser]);

  const signOut = useCallback(async () => {
    const result = await logout();
    if (result.ok) {
      last.current = null;
      rememberSession(null);
      setSignedOutByUser(true);
      sessionState.end();
      announceSignOut();
    }
    return result;
  }, []);

  const value = useMemo(
    () => ({ status, retry: tryAgain, signOut }),
    [status, tryAgain, signOut],
  );
  return <SessionContext.Provider value={value}>{children}</SessionContext.Provider>;
}

export const useSession = () => useContext(SessionContext);

export const PLATFORM_OWNER = "PLATFORM_OWNER";

/** The current user's authority, optionally within one Trust. Denies until known. */
export function useAccess(trustId?: number) {
  const { status } = useSession();
  const me = status.state === "ready" ? status.me : null;
  const workspace = useActiveWorkspaceInfo();
  const found = me?.memberships.find((item) => item.organization_id === trustId) ?? null;
  // Inside a workspace, authority is only what the server reported for that workspace.
  const membership = found ? scopeMembership(found, workspace) : null;
  const tenant = membership?.tenant_permissions ?? [];
  const schools = membership?.school_permissions ?? {};

  /** Held for the whole Trust, or for the given school. */
  const can = (code: string, schoolId?: number | null) =>
    tenant.includes(code) || (!!schoolId && !!schools[String(schoolId)]?.includes(code));

  return {
    me,
    membership,
    isPlatformOperator: !!me?.is_platform_operator,
    isPlatformOwner: !!me?.platform_roles.includes(PLATFORM_OWNER),
    can,
    /** Held for the whole Trust or for at least one school (school-scoped screens). */
    canSomewhere: (code: string) =>
      can(code) || Object.values(schools).some((codes) => codes.includes(code)),
    /** Every one of these permissions, for the whole Trust or for the given school. */
    holds: (codes: string[], schoolId?: number | null) =>
      codes.every((code) => can(code, schoolId)),
    /** Schools where this permission is held through a school-level role. */
    schoolsWith: (code: string) =>
      Object.keys(schools)
        .filter((id) => schools[id].includes(code))
        .map(Number),
  };
}
