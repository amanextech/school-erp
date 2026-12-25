"use client";

/**
 * The institutional workspace the signed-in person is working in.
 *
 * The backend decides which workspaces exist for the account (GET /auth/workspaces) and
 * issues a session-bound context for the chosen one (POST /auth/workspaces/select). The
 * context token lives in memory inside lib/api/client.ts; this module only tracks which
 * workspace is active and drives entry, choosing and switching.
 *
 * Browser storage: none. The context token lives only in memory (lib/api/client.ts) and
 * nothing about the workspace is written to localStorage or sessionStorage
 * (docs/APPLICATION-SECURITY.md). After a refresh the workspace is found again from the
 * address when it names one unambiguously (/trusts/{org}[/schools/{school}]) or when the
 * account has a single workspace; otherwise the person chooses again.
 */

import { usePathname, useRouter } from "next/navigation";
import {
  createContext,
  useCallback,
  useContext,
  useEffect,
  useMemo,
  useRef,
  useState,
  type ReactNode,
} from "react";

import {
  onAccessMayHaveChanged,
  sessionState,
  workspaceContext,
  type ActiveWorkspaceInfo,
  type ApiFailure,
} from "./api/client";
import { listWorkspaces, selectWorkspace, type Workspace } from "./api/workspaces";
import { useSession } from "./session";

export type WorkspaceState =
  | { state: "idle" }
  | { state: "loading" }
  | { state: "empty" }
  | { state: "choose"; workspaces: Workspace[]; notice: string | null }
  | { state: "ready"; workspaces: Workspace[]; active: Workspace; info: ActiveWorkspaceInfo }
  | { state: "failed"; failure: ApiFailure };

type WorkspaceValue = {
  status: WorkspaceState;
  /** True while a selection request is on its way. */
  busy: boolean;
  /** True while refreshing the active workspace's permissions after an access change. */
  refreshing: boolean;
  /** Enter a workspace the server listed; goes to its dashboard. */
  choose: (workspace: Workspace) => Promise<boolean>;
  /** Leave the active workspace and show the choices again. */
  chooseAgain: () => void;
  retry: () => void;
};

const NONE: WorkspaceValue = {
  status: { state: "idle" },
  busy: false,
  refreshing: false,
  choose: async () => false,
  chooseAgain: () => {},
  retry: () => {},
};

const WorkspaceContextValue = createContext<WorkspaceValue>(NONE);
export const useWorkspace = () => useContext(WorkspaceContextValue);

export const sameWorkspace = (a: Workspace, b: Workspace) =>
  a.organization_id === b.organization_id &&
  a.workspace_type === b.workspace_type &&
  (a.school_id ?? null) === (b.school_id ?? null);

export const workspaceTitle = (w: Workspace) =>
  w.workspace_type === "SCHOOL" ? (w.school_name ?? w.organization_name) : w.organization_name;

const ACCESS_LOST = "You no longer have access to that workspace. Choose another one.";
const SESSION_LOST = "Your workspace session is no longer valid. Choose your workspace again.";

export function WorkspaceProvider({ children }: { children: ReactNode }) {
  const { status: session } = useSession();
  const router = useRouter();
  const pathname = usePathname();
  const me = session.state === "ready" ? session.me : null;
  const institutional = !!me && !me.is_platform_operator;
  const sessionId = me?.session.id ?? null;
  const userId = me?.user.id ?? null;

  // What was found belongs to one sign-in; anything held for another session is not used.
  const [held, setHeld] = useState<{ key: string; value: WorkspaceState }>({
    key: "",
    value: { state: "idle" },
  });
  const sessionKey = String(sessionId);
  const setStatus = useCallback(
    (value: WorkspaceState) => setHeld({ key: sessionKey, value }),
    [sessionKey],
  );
  const heldStatus = useMemo<WorkspaceState>(
    () => (institutional && held.key === sessionKey ? held.value : { state: "idle" }),
    [institutional, held, sessionKey],
  );
  const [busy, setBusy] = useState(false);
  const [refreshing, setRefreshing] = useState(false);
  const generation = useRef(0);
  const refreshInFlight = useRef(false);
  const pathRef = useRef(pathname);
  const faults = useRef<number[]>([]);
  const activeRef = useRef<WorkspaceState>({ state: "idle" });
  useEffect(() => {
    pathRef.current = pathname;
  });
  useEffect(() => {
    activeRef.current = heldStatus;
  }, [heldStatus]);

  useEffect(() => {
    workspaceContext.require(institutional);
    return () => workspaceContext.require(false);
  }, [institutional]);

  /** Ask the server for a context for `workspace`; on success it becomes the active one. */
  const enter = useCallback(
    async (workspace: Workspace, all: Workspace[], run: number): Promise<boolean> => {
      const result = await selectWorkspace(workspace);
      if (run !== generation.current || sessionState.isEnded()) return false;
      if (!result.ok) {
        workspaceContext.clear();
        const rest = all.filter((w) => !sameWorkspace(w, workspace));
        setStatus(
          rest.length
            ? {
                state: "choose",
                workspaces: rest,
                notice: result.kind === "forbidden" || result.kind === "not_found" ? ACCESS_LOST : result.message,
              }
            : { state: "failed", failure: result },
        );
        return false;
      }
      const granted = result.data;
      workspaceContext.activate({
        token: granted.context_token,
        organizationId: granted.organization_id,
        scopeType: granted.scope_type,
        schoolId: granted.school_id,
        permissions: granted.permissions,
      });
      const info = workspaceContext.current()!;
      setStatus({ state: "ready", workspaces: all, active: workspace, info });
      return true;
    },
    [setStatus],
  );

  /** Discover workspaces and enter one when the choice is unambiguous. */
  const bootstrap = useCallback(
    async (notice: string | null = null, forceChoice = false) => {
      const run = ++generation.current;
      const listed = await listWorkspaces();
      if (run !== generation.current) return;
      if (!listed.ok) {
        workspaceContext.clear();
        setStatus({ state: "failed", failure: listed });
        return;
      }
      const { workspaces } = listed.data;
      if (workspaces.length === 0) {
        workspaceContext.clear();
        setStatus({ state: "empty" });
        return;
      }
      const match = /^\/trusts\/(\d+)(?:\/schools\/(\d+))?(?:\/|$)/.exec(pathRef.current);
      const inOrganization = match ? workspaces.filter((w) => w.organization_id === Number(match[1])) : [];
      const named = match?.[2]
        ? inOrganization.find((w) => w.workspace_type === "SCHOOL" && w.school_id === Number(match[2]))
        : undefined;
      const target = forceChoice
        ? undefined
        : workspaces.length === 1
          ? workspaces[0]
          : (named ??
            inOrganization.find((w) => w.workspace_type === "TRUST") ??
            (inOrganization.length === 1 ? inOrganization[0] : undefined));
      if (!target) {
        workspaceContext.clear();
        setStatus({ state: "choose", workspaces, notice });
        return;
      }
      await enter(target, workspaces, run);
    },
    [enter, setStatus],
  );

  // Enter, or leave, depending on who is signed in. A different session starts afresh.
  useEffect(() => {
    if (!institutional) {
      generation.current += 1;
      workspaceContext.clear();
      return;
    }
    let cancelled = false;
    queueMicrotask(() => {
      if (!cancelled) void bootstrap();
    });
    return () => {
      cancelled = true;
      generation.current += 1;
    };
  }, [institutional, sessionId, userId, bootstrap]);

  // The server says the context is missing, invalid, expired or revoked: ask for a new one,
  // and ask the person to choose again if that keeps happening.
  useEffect(
    () =>
      workspaceContext.onFault(() => {
        const now = Date.now();
        faults.current = [...faults.current.filter((t) => now - t < 15_000), now];
        workspaceContext.clear();
        setStatus({ state: "loading" });
        const repeated = faults.current.length > 2;
        void bootstrap(repeated ? SESSION_LOST : null, repeated);
      }),
    [bootstrap, setStatus],
  );

  // A link into another institution: use that institution's workspace when it is unambiguous,
  // otherwise ask the person to choose.
  const pathTarget = useMemo(() => {
    if (heldStatus.state !== "ready") return null;
    const match = /^\/trusts\/(\d+)(?:\/schools\/(\d+))?(?:\/|$)/.exec(pathname);
    if (!match || heldStatus.active.organization_id === Number(match[1])) return null;
    const here = heldStatus.workspaces.filter((w) => w.organization_id === Number(match[1]));
    const exactSchool = match[2]
      ? here.find((w) => w.workspace_type === "SCHOOL" && w.school_id === Number(match[2]))
      : undefined;
    return (
      exactSchool ??
      here.find((w) => w.workspace_type === "TRUST") ??
      (here.length === 1 ? here[0] : undefined) ??
      "none"
    );
  }, [heldStatus, pathname]);

  const mismatchHandled = useRef("");
  useEffect(() => {
    if (heldStatus.state !== "ready" || !pathTarget) return;
    workspaceContext.clear();
    if (pathTarget === "none") return;
    const key = `${pathname}|${heldStatus.info.epoch}`;
    if (mismatchHandled.current === key) return;
    mismatchHandled.current = key;
    void enter(pathTarget, heldStatus.workspaces, ++generation.current);
  }, [pathTarget, pathname, heldStatus, enter]);

  const status = useMemo<WorkspaceState>(
    () =>
      heldStatus.state === "ready" && pathTarget === "none"
        ? {
            state: "choose",
            workspaces: heldStatus.workspaces,
            notice: "That institution is not one of your workspaces.",
          }
        : heldStatus,
    [heldStatus, pathTarget],
  );

  const choose = useCallback(
    async (workspace: Workspace) => {
      if (status.state !== "ready" && status.state !== "choose") return false;
      const all = status.workspaces;
      const run = ++generation.current;
      setBusy(true);
      const entered = await enter(workspace, all, run);
      if (run === generation.current) setBusy(false);
      if (entered) router.push("/dashboard");
      return entered;
    },
    [enter, router, status],
  );

  const chooseAgain = useCallback(() => {
    if (status.state !== "ready") return;
    generation.current += 1;
    workspaceContext.clear();
    setStatus({ state: "choose", workspaces: status.workspaces, notice: null });
  }, [status, setStatus]);

  const retry = useCallback(() => void bootstrap(), [bootstrap]);

  // Refresh the active workspace's server-issued permissions after any authorization change
  // or 403 refusal, or when /auth/me reports different ones, preventing stale
  // workspaceInfo.permissions from overriding /auth/me.
  // Uses a single-flight ref guard and generation counter so concurrent events never loop
  // or overwrite a newer workspace selection.
  const refreshActive = useCallback(() => {
    const current = activeRef.current;
    if (current.state !== "ready" || refreshInFlight.current) return;
    const run = generation.current;
    const target = current.active;
    const all = current.workspaces;
    refreshInFlight.current = true;
    setRefreshing(true);
    void selectWorkspace(target)
      .then((result) => {
        if (run !== generation.current || sessionState.isEnded()) return;
        if (!result.ok) {
          if (result.kind === "forbidden" || result.kind === "not_found") {
            workspaceContext.clear();
            const rest = all.filter((w) => !sameWorkspace(w, target));
            setStatus(
              rest.length
                ? { state: "choose", workspaces: rest, notice: ACCESS_LOST }
                : { state: "failed", failure: result },
            );
          }
          return;
        }
        const granted = result.data;
        const changed = workspaceContext.refresh({
          token: granted.context_token,
          organizationId: granted.organization_id,
          scopeType: granted.scope_type,
          schoolId: granted.school_id,
          permissions: granted.permissions,
        });
        if (changed) {
          const info = workspaceContext.current()!;
          setStatus({ state: "ready", workspaces: all, active: target, info });
        }
      })
      .finally(() => {
        refreshInFlight.current = false;
        setRefreshing(false);
      });
  }, [setStatus]);

  useEffect(() => {
    if (!institutional) return;
    return onAccessMayHaveChanged(refreshActive);
  }, [institutional, refreshActive]);

  // PERF-FIX-001: routine changes no longer reselect the workspace, so a change made by
  // someone else is picked up when a later /auth/me (e.g. on returning to the tab) differs.
  const access = JSON.stringify(
    me?.memberships.map((m) => [
      m.organization_id,
      m.membership_status,
      m.tenant_permissions,
      m.school_permissions,
    ]) ?? null,
  );
  const seenAccess = useRef({ sessionKey, access });
  useEffect(() => {
    const before = seenAccess.current;
    seenAccess.current = { sessionKey, access };
    if (institutional && before.sessionKey === sessionKey && before.access !== access) refreshActive();
  }, [institutional, sessionKey, access, refreshActive]);

  const value = useMemo(
    () => ({ status, busy, refreshing, choose, chooseAgain, retry }),
    [status, busy, refreshing, choose, chooseAgain, retry],
  );
  return <WorkspaceContextValue.Provider value={value}>{children}</WorkspaceContextValue.Provider>;
}
