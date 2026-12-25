/**
 * The one place the browser talks to the FastAPI backend.
 *
 * Authentication is the server-managed HttpOnly session cookie, which this code
 * cannot read. The only token held is the CSRF token, in memory, sent as a header
 * on state-changing requests. Nothing is cached or written to browser storage, and
 * the server alone decides what the caller may see or change.
 */

import { parseInstant } from "../format";
import { messageForCode } from "./messages";

export type FailureKind =
  | "unauthenticated"
  | "forbidden"
  | "not_found"
  | "conflict"
  | "invalid"
  | "rate_limited"
  | "unavailable"
  | "network"
  | "error";

export type ApiFailure = {
  ok: false;
  kind: FailureKind;
  /** The server's own message, where it sent a useful one. */
  message: string;
  status?: number;
  /** The server's machine-readable code, e.g. INVITATION_EXPIRED. */
  code?: string;
  /** Quote this when reporting a problem; it identifies the request in the server's logs. */
  correlationId?: string;
  /** Seconds the server asks the caller to wait (429). */
  retryAfter?: number;
};

export type ApiResult<T> = { ok: true; data: T } | ApiFailure;

export interface Page<T> {
  items: T[];
  total: number;
  limit: number;
  offset: number;
}

type Method = "GET" | "POST" | "PUT" | "PATCH";

const API_BASE = process.env.NEXT_PUBLIC_API_BASE_URL ?? "";

// --- Recent identity confirmation -------------------------------------------
// The server refuses a sensitive operation before doing anything when the person has
// not confirmed it is them recently. One prompt (components/auth/reauth-prompt.tsx)
// asks, and the refused request is then sent again, once. Concurrent refusals share
// the same prompt.

const PROOF_CODES = new Set(["REAUTHENTICATION_REQUIRED", "STRONGER_PROOF_REQUIRED"]);

type ProofPrompt = (code: string) => Promise<boolean>;

let proofPrompt: ProofPrompt | null = null;
let proofPending: Promise<boolean> | null = null;

export function setProofPrompt(prompt: ProofPrompt) {
  proofPrompt = prompt;
  return () => {
    if (proofPrompt === prompt) proofPrompt = null;
  };
}

function confirmIdentity(code: string): Promise<boolean> {
  if (!proofPrompt) return Promise.resolve(false);
  proofPending ??= proofPrompt(code).finally(() => {
    proofPending = null;
  });
  return proofPending;
}

// --- Session expiry -------------------------------------------------------
// Any 401 puts the whole Trust area into "sign in required", so records loaded
// under the old session are removed from the screen.

let sessionEnded = false;
const listeners = new Set<() => void>();

function setSessionEnded(value: boolean) {
  if (sessionEnded === value) return;
  sessionEnded = value;
  listeners.forEach((listener) => listener());
}

/** Told after a change or a refusal, so the current user's permissions are re-read. */
const accessListeners = new Set<() => void>();
const accessMayHaveChanged = () => accessListeners.forEach((listener) => listener());

export function onAccessMayHaveChanged(listener: () => void) {
  accessListeners.add(listener);
  return () => {
    accessListeners.delete(listener);
  };
}

/**
 * PERF-FIX-001: changes to institutional records that cannot alter anyone's roles,
 * permissions, memberships, delegations, session or account, so a successful one needs
 * no re-read of /auth/me and no new workspace context. This is an allow-list: a path not
 * named here, including every new endpoint, still refreshes. A refusal (403) always does,
 * whatever the path. Add to it only after checking what the server does for that route.
 */
const SCHOOL = String.raw`/organizations/\d+/schools/\d+`;
const ROUTINE_MUTATIONS = [
  String.raw`/organizations/\d+/campuses(/\d+)?`,
  String.raw`/organizations/\d+/campuses/\d+/(buildings|floors|facilities)(/.+)?`,
  String.raw`${SCHOOL}/(students|related-persons|student-duplicate-cases|student-imports)(/.+)?`,
  String.raw`${SCHOOL}/student-duplicate-checks`,
  String.raw`${SCHOOL}/(academic-departments|teaching-mediums|subjects|capacity-plans|working-patterns|shifts)(/.+)?`,
  String.raw`${SCHOOL}/academic-configs(/.+)?`,
  String.raw`${SCHOOL}/academic-years/\d+/(terms|calendar-entries)(/\d+)?`,
  String.raw`${SCHOOL}/documents(/.+)?`,
  String.raw`/organizations/\d+/(trust-documents|trust-templates|trust-branding)(/.+)?`,
].map((pattern) => new RegExp(`^${pattern}$`));

export const isRoutineMutation = (path: string) => {
  const route = path.split("?")[0];
  return ROUTINE_MUTATIONS.some((pattern) => pattern.test(route));
};

export const sessionState = {
  end: () => {
    forgetCsrfToken();
    workspaceContext.clear();
    setSessionEnded(true);
  },
  subscribe(listener: () => void) {
    listeners.add(listener);
    return () => {
      listeners.delete(listener);
    };
  },
  isEnded: () => sessionEnded,
  reset: () => setSessionEnded(false),
};


// --- Institutional workspace context ----------------------------------------
// The backend issues a session-bound context per workspace (POST /auth/workspaces/select).
// It is held here, in memory only: never in browser storage, never readable by screens.
// Once an institutional user is signed in, every /organizations/{id}/... request must carry
// the context for that same organization or it is not sent at all. Platform operators and
// signed-out pages never switch this on, so their requests are untouched.

export type ActiveWorkspaceInfo = {
  organizationId: number;
  scopeType: "TENANT" | "SCHOOL";
  schoolId: number | null;
  /** The effective permissions the server reported when it issued the context. */
  permissions: readonly string[];
  /** Changes on every selection, so work started for an earlier workspace can be discarded. */
  epoch: number;
};

export const WORKSPACE_HEADER = "X-Workspace-Context";

let workspaceRequired = false;
let workspaceToken: string | null = null;
let workspaceInfo: ActiveWorkspaceInfo | null = null;
let workspaceEpoch = 0;
const workspaceListeners = new Set<() => void>();
const faultListeners = new Set<(code: string) => void>();

const announceWorkspace = () => workspaceListeners.forEach((listener) => listener());

export const workspaceContext = {
  /** Institutional users: requests for an organization wait for its context. */
  require(on: boolean) {
    if (workspaceRequired === on) return;
    workspaceRequired = on;
    announceWorkspace();
  },
  isRequired: () => workspaceRequired,
  activate(selection: {
    token: string;
    organizationId: number;
    scopeType: "TENANT" | "SCHOOL";
    schoolId: number | null;
    permissions: readonly string[];
  }) {
    workspaceToken = selection.token;
    workspaceInfo = {
      organizationId: selection.organizationId,
      scopeType: selection.scopeType,
      schoolId: selection.schoolId,
      permissions: [...selection.permissions],
      epoch: ++workspaceEpoch,
    };
    announceWorkspace();
  },
  /** Refresh the active workspace token/permissions in place without bumping epoch when unchanged. */
  refresh(selection: {
    token: string;
    organizationId: number;
    scopeType: "TENANT" | "SCHOOL";
    schoolId: number | null;
    permissions: readonly string[];
  }): boolean {
    workspaceToken = selection.token;
    const prev = workspaceInfo;
    const sameTarget =
      prev !== null &&
      prev.organizationId === selection.organizationId &&
      prev.scopeType === selection.scopeType &&
      prev.schoolId === selection.schoolId;
    const samePerms =
      sameTarget &&
      prev.permissions.length === selection.permissions.length &&
      [...prev.permissions].sort().join("\0") === [...selection.permissions].sort().join("\0");
    if (samePerms) return false;
    workspaceInfo = {
      organizationId: selection.organizationId,
      scopeType: selection.scopeType,
      schoolId: selection.schoolId,
      permissions: [...selection.permissions],
      epoch: sameTarget ? prev.epoch : ++workspaceEpoch,
    };
    announceWorkspace();
    return true;
  },
  /** Forget the context (sign-out, a different person, or an invalid context). */
  clear() {
    if (workspaceToken === null && workspaceInfo === null) return;
    workspaceToken = null;
    workspaceInfo = null;
    workspaceEpoch += 1;
    announceWorkspace();
  },
  current: (): ActiveWorkspaceInfo | null => workspaceInfo,
  subscribe(listener: () => void) {
    workspaceListeners.add(listener);
    return () => {
      workspaceListeners.delete(listener);
    };
  },
  /** Told when the server says the context is missing, invalid, expired or revoked. */
  onFault(listener: (code: string) => void) {
    faultListeners.add(listener);
    return () => {
      faultListeners.delete(listener);
    };
  },
};

const WORKSPACE_FAULTS = new Set(["WORKSPACE_CONTEXT_REQUIRED", "WORKSPACE_CONTEXT_INVALID"]);

/** Which organization a path belongs to, when it is under /organizations/{id}. */
const organizationOf = (path: string) => /^\/organizations\/(\d+)(?:[/?]|$)/.exec(path)?.[1];

function workspaceFaultMessage(code: string) {
  return code === "WORKSPACE_CONTEXT_REQUIRED"
    ? "Choose the workspace you want to work in before continuing."
    : "Your workspace session is no longer valid. Choose your workspace again.";
}

const workspaceFailure = (code: string, message: string): ApiFailure => ({
  ok: false,
  kind: "forbidden",
  code,
  message,
});

// --- Requests ---------------------------------------------------------------

const FIELD_LABELS: Record<string, string> = {
  legal_name: "Legal name",
  display_name: "Display name",
  timezone: "Time zone",
  contact_email: "Contact email",
  contact_phone: "Contact phone",
  contact_address: "Contact address",
  login_email: "Email",
  invited_email: "Email",
  role_code: "Role code",
  role_id: "Role",
  school_id: "School ID",
  expires_at: "Expiry",
  starts_at: "Start date",
  ends_at: "End date",
  reason: "Reason",
  expected_row_version: "Record version",
  permissions: "Permissions",
};

function withFieldLabels(message: string) {
  return message.replace(/\b[a-z]+(?:_[a-z]+)*\b/g, (word) =>
    word.includes("_") || word === "timezone" || word === "reason"
      ? (FIELD_LABELS[word] ?? word)
      : word,
  );
}

/** Backend envelope `{code, message}`, or FastAPI's own `{detail: [...]}` for 422. */
function serverMessage(body: unknown): string | null {
  if (!body || typeof body !== "object") return null;
  const { message, detail } = body as { message?: unknown; detail?: unknown };
  if (typeof message === "string" && message) return withFieldLabels(message);
  if (Array.isArray(detail)) {
    const parts = detail.map((item: { loc?: unknown[]; msg?: string }) => {
      const field = String(item.loc?.at(-1) ?? "value");
      return `${FIELD_LABELS[field] ?? field}: ${item.msg ?? "is not valid"}`;
    });
    if (parts.length) return parts.join("; ");
  }
  return null;
}

const KINDS: Record<number, FailureKind> = {
  401: "unauthenticated",
  403: "forbidden",
  404: "not_found",
  409: "conflict",
  422: "invalid",
  429: "rate_limited",
  502: "unavailable",
  503: "unavailable",
  504: "unavailable",
};

const DEFAULT_MESSAGES: Record<FailureKind, string> = {
  unauthenticated: "Your session has ended or you are not signed in.",
  forbidden: "You do not have permission to do this.",
  not_found: "This record was not found, or it is outside your access.",
  conflict: "This change conflicts with the current record.",
  invalid: "Some details are not valid. Check the form and try again.",
  rate_limited: "Too many attempts. Please wait a moment and try again.",
  unavailable: "This service is temporarily unavailable. Please try again shortly.",
  network: "The VEENAKSHARA server could not be reached. Check your connection and try again.",
  error: "The server could not complete the request. Please try again.",
};

// --- CSRF -------------------------------------------------------------------

type CsrfToken = { csrf_token: string; header_name: string; expires_at: string };

let csrf: Promise<ApiResult<CsrfToken>> | null = null;
/** The session the screen was drawn for; set from /auth/me. */
let sessionId: number | null = null;

export const rememberSession = (id: number | null) => {
  if (sessionId !== id) forgetCsrfToken();
  sessionId = id;
};

export function forgetCsrfToken() {
  csrf = null;
}

const SESSION_CHANGED: ApiFailure = {
  ok: false,
  kind: "forbidden",
  code: "SESSION_CHANGED",
  message: "Your sign-in changed, so nothing was sent. Check the page and submit again.",
};

/**
 * A new token, refused if the browser's sign-in is no longer the one the screen was
 * drawn for (for example, someone else signed in on another tab).
 */
async function newToken(): Promise<ApiResult<CsrfToken>> {
  const token = await send<CsrfToken>("GET", "/auth/csrf");
  if (!token.ok || sessionId === null) return token;
  const current = await send<{ id: number }>("GET", "/auth/session");
  if (!current.ok) return current;
  return current.data.id === sessionId ? token : SESSION_CHANGED;
}

/** One token, shared by concurrent requests and renewed shortly before it expires. */
async function csrfToken(): Promise<ApiResult<CsrfToken>> {
  if (csrf) {
    const held = await csrf;
    if (held.ok && parseInstant(held.data.expires_at).getTime() - Date.now() > 60_000) return held;
    forgetCsrfToken();
  }
  csrf ??= newToken();
  const result = await csrf;
  if (!result.ok) forgetCsrfToken();
  return result;
}

// --- Sending ----------------------------------------------------------------

async function send<T>(
  method: Method,
  path: string,
  options: { body?: unknown; headers?: Record<string, string>; as?: "blob"; nullable?: boolean } = {},
): Promise<ApiResult<T>> {
  const headers: Record<string, string> = { Accept: options.as === "blob" ? "*/*" : "application/json", ...options.headers };
  // A file upload is sent as multipart; the browser supplies the boundary header.
  const isForm = typeof FormData !== "undefined" && options.body instanceof FormData;
  if (options.body !== undefined && !isForm) headers["Content-Type"] = "application/json";

  let response: Response;
  try {
    response = await fetch(`${API_BASE}/api/v1${path}`, {
      method,
      headers,
      credentials: "include",
      cache: "no-store",
      body: options.body === undefined ? undefined : isForm ? (options.body as FormData) : JSON.stringify(options.body),
    });
  } catch {
    return { ok: false, kind: "network", message: DEFAULT_MESSAGES.network };
  }

  if (options.as === "blob" && response.ok) {
    // The file is held in memory only; it is never given a public address.
    const blob = await response.blob();
    const named = /filename="([^"]+)"/.exec(response.headers.get("Content-Disposition") ?? "");
    return { ok: true, data: { blob, filename: named?.[1] ?? "document" } as T };
  }

  let body: unknown = null;
  let parsed = false;
  try {
    body = await response.json();
    parsed = true;
  } catch {
    // A non-JSON body is handled below by status.
  }

  if (response.ok) {
    // An endpoint that documents "no record yet" as JSON null opts in; anything else is an unusable answer.
    if (body === null && parsed && options.nullable) return { ok: true, data: null as T };
    if (body === null) {
      return { ok: false, kind: "error", status: response.status, message: DEFAULT_MESSAGES.error };
    }
    return { ok: true, data: body as T };
  }

  const kind = KINDS[response.status] ?? "error";
  const code = (body as { code?: string } | null)?.code;
  const correlationId =
    (body as { correlation_id?: string } | null)?.correlation_id ??
    response.headers.get("X-Correlation-ID") ??
    undefined;
  const wait = Number(response.headers.get("Retry-After"));
  // Known codes have wording written for the user; so do conflicts and validation
  // errors. Anything else gets a generic message, never the server's raw text.
  const message =
    code === "CSRF_INVALID"
      ? "The security check failed, so nothing was changed. Reload the page and try again."
      : ((code === "CONFLICT" && kind === "conflict"
          ? serverMessage(body)
          : null) ??
        messageForCode(code) ??
        (kind === "conflict" || kind === "invalid" ? serverMessage(body) : null) ??
        DEFAULT_MESSAGES[kind]);
  return {
    ok: false,
    kind,
    status: response.status,
    code,
    message,
    correlationId,
    retryAfter: Number.isFinite(wait) && wait > 0 ? wait : undefined,
  };
}

export async function request<T>(
  method: Method,
  path: string,
  options: {
    body?: unknown;
    headers?: Record<string, string>;
    /** For endpoints that also serve signed-out visitors: send a token only if one exists. */
    anonymousAllowed?: boolean;
    /** Public, read-only POSTs that the server accepts without any CSRF token. */
    noCsrf?: boolean;
    /** Read-only POSTs (e.g., impact preview) that mutate nothing and must not trigger access refresh. */
    readOnly?: boolean;
    /** Read the answer as a file instead of JSON. */
    as?: "blob";
    /** The endpoint answers JSON `null` when there is nothing to return yet (not an error). */
    nullable?: boolean;
  } = {},
): Promise<ApiResult<T>> {
  // Institutional requests carry the context of the workspace they were made for.
  const orgInPath = organizationOf(path);
  const dispatchEpoch = workspaceEpoch;
  if (workspaceRequired && orgInPath !== undefined) {
    if (!workspaceToken || !workspaceInfo || workspaceInfo.organizationId !== Number(orgInPath)) {
      return workspaceFailure(
        "WORKSPACE_CONTEXT_REQUIRED",
        "Choose the workspace you want to work in before continuing.",
      );
    }
    options = { ...options, headers: { ...options.headers, [WORKSPACE_HEADER]: workspaceToken } };
  }

  const attempt = async (): Promise<ApiResult<T>> => {
    if (method === "GET" || options.noCsrf) return send<T>(method, path, options);
    const token = await csrfToken();
    if (!token.ok) {
      if (!(options.anonymousAllowed && token.kind === "unauthenticated")) return token;
      return send<T>(method, path, options);
    }
    return send<T>(method, path, {
      ...options,
      headers: { ...options.headers, [token.data.header_name]: token.data.csrf_token },
    });
  };

  const drawnFor = sessionId;
  let result = await attempt();

  // Only CSRF_INVALID is ever repeated: the server checks the token before it does
  // anything, so that request changed nothing. A lost connection or a server error
  // is never repeated, because the change may already have been made. Nor is
  // anything repeated if the sign-in changed in the meantime; newToken() checks the
  // browser's session again before the second attempt.
  if (!result.ok && result.code === "CSRF_INVALID") {
    forgetCsrfToken();
    if (drawnFor !== null && drawnFor === sessionId) result = await attempt();
  }

  // A refusal for want of recent confirmation changed nothing, so it is safe to send
  // again once the person has confirmed. Never for the confirmation calls themselves.
  if (
    !result.ok &&
    result.code &&
    PROOF_CODES.has(result.code) &&
    !path.startsWith("/auth/reauthenticate") &&
    (await confirmIdentity(result.code)) &&
    drawnFor === sessionId
  ) {
    result = await attempt();
  }

  // The workspace changed while this was on its way: its answer belongs to the old one.
  if (dispatchEpoch !== workspaceEpoch && orgInPath !== undefined && workspaceRequired) {
    return workspaceFailure(
      "WORKSPACE_CHANGED",
      "The workspace changed, so this answer was discarded.",
    );
  }
  if (!result.ok && result.code && WORKSPACE_FAULTS.has(result.code)) {
    faultListeners.forEach((listener) => listener(result.code!));
    return { ...result, message: workspaceFaultMessage(result.code) };
  }

  if (!result.ok && result.kind === "unauthenticated") {
    if (!options.anonymousAllowed) sessionState.end();
  } else if (path !== "/auth/workspaces/select") {
    // Do not let workspace context refresh trigger itself recursively.
    if (!result.ok && result.kind === "forbidden") {
      accessMayHaveChanged();
    } else if (result.ok && method !== "GET" && !options.readOnly && !isRoutineMutation(path)) {
      accessMayHaveChanged();
    }
  }
  return result;
}

// --- Public requests (signed out) -------------------------------------------
// Login, registration and password recovery use a separate token: GET
// /auth/login/csrf sets a short-lived cookie and returns the value to send back.
// A failed credential check (401) here means "wrong details", not "session ended",
// so these never end the session.

let loginCsrf: Promise<ApiResult<CsrfToken>> | null = null;

export const forgetLoginCsrf = () => {
  loginCsrf = null;
};

async function loginToken(): Promise<ApiResult<CsrfToken>> {
  if (loginCsrf) {
    const held = await loginCsrf;
    if (held.ok && parseInstant(held.data.expires_at).getTime() - Date.now() > 60_000) return held;
    forgetLoginCsrf();
  }
  loginCsrf ??= send<CsrfToken>("GET", "/auth/login/csrf");
  const result = await loginCsrf;
  if (!result.ok) forgetLoginCsrf();
  return result;
}

export async function publicPost<T>(
  path: string,
  body: unknown,
  options: { headers?: Record<string, string> } = {},
): Promise<ApiResult<T>> {
  const attempt = async (): Promise<ApiResult<T>> => {
    const token = await loginToken();
    if (!token.ok) return token;
    return send<T>("POST", path, {
      body,
      headers: { ...options.headers, [token.data.header_name]: token.data.csrf_token },
    });
  };
  let result = await attempt();
  // The server checks the token before doing anything, so only this is repeated.
  if (!result.ok && result.code === "CSRF_INVALID") {
    forgetLoginCsrf();
    result = await attempt();
  }
  return result;
}

/** Read every page of a bounded list, so search and filters cover all records. */
export async function fetchAll<T>(
  path: string,
  query: Record<string, string> = {},
): Promise<ApiResult<T[]>> {
  const items: T[] = [];
  for (;;) {
    const params = new URLSearchParams({ ...query, limit: "100", offset: String(items.length) });
    const result = await request<Page<T>>("GET", `${path}?${params}`);
    if (!result.ok) return result;
    items.push(...result.data.items);
    if (result.data.items.length === 0 || items.length >= result.data.total) {
      return { ok: true, data: items };
    }
  }
}
