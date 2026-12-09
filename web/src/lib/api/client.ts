/**
 * The one place the browser talks to the FastAPI backend.
 *
 * Authentication is the server-managed HttpOnly session cookie, which this code
 * cannot read. The only token held is the CSRF token, in memory, sent as a header
 * on state-changing requests. Nothing is cached or written to browser storage, and
 * the server alone decides what the caller may see or change.
 */

import { parseInstant } from "../format";

export type FailureKind =
  | "unauthenticated"
  | "forbidden"
  | "not_found"
  | "conflict"
  | "invalid"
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
};

export type ApiResult<T> = { ok: true; data: T } | ApiFailure;

export interface Page<T> {
  items: T[];
  total: number;
  limit: number;
  offset: number;
}

type Method = "GET" | "POST" | "PATCH";

const API_BASE = process.env.NEXT_PUBLIC_API_BASE_URL ?? "";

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

export const sessionState = {
  end: () => {
    forgetCsrfToken();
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
};

const DEFAULT_MESSAGES: Record<FailureKind, string> = {
  unauthenticated: "Your session has ended or you are not signed in.",
  forbidden: "You do not have permission to do this.",
  not_found: "This record was not found, or it is outside your access.",
  conflict: "This change conflicts with the current record.",
  invalid: "Some details are not valid. Check the form and try again.",
  network: "The School ERP server could not be reached. Check your connection and try again.",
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
  options: { body?: unknown; headers?: Record<string, string> } = {},
): Promise<ApiResult<T>> {
  const headers: Record<string, string> = { Accept: "application/json", ...options.headers };
  if (options.body !== undefined) headers["Content-Type"] = "application/json";

  let response: Response;
  try {
    response = await fetch(`${API_BASE}/api/v1${path}`, {
      method,
      headers,
      credentials: "include",
      cache: "no-store",
      body: options.body === undefined ? undefined : JSON.stringify(options.body),
    });
  } catch {
    return { ok: false, kind: "network", message: DEFAULT_MESSAGES.network };
  }

  let body: unknown = null;
  try {
    body = await response.json();
  } catch {
    // A non-JSON body is handled below by status.
  }

  if (response.ok) {
    if (body === null) {
      return { ok: false, kind: "error", status: response.status, message: DEFAULT_MESSAGES.error };
    }
    return { ok: true, data: body as T };
  }

  const kind = KINDS[response.status] ?? "error";
  const code = (body as { code?: string } | null)?.code;
  // Only conflicts and validation errors carry wording written for the user.
  const message =
    code === "CSRF_INVALID"
      ? "The security check failed, so nothing was changed. Reload the page and try again."
      : ((kind === "conflict" || kind === "invalid" ? serverMessage(body) : null) ??
        DEFAULT_MESSAGES[kind]);
  return { ok: false, kind, status: response.status, code, message };
}

export async function request<T>(
  method: Method,
  path: string,
  options: {
    body?: unknown;
    headers?: Record<string, string>;
    /** For endpoints that also serve signed-out visitors: send a token only if one exists. */
    anonymousAllowed?: boolean;
  } = {},
): Promise<ApiResult<T>> {
  const attempt = async (): Promise<ApiResult<T>> => {
    if (method === "GET") return send<T>(method, path, options);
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

  if (!result.ok && result.kind === "unauthenticated") {
    if (!options.anonymousAllowed) sessionState.end();
  } else if (!result.ok && result.kind === "forbidden") {
    accessMayHaveChanged();
  } else if (result.ok && method !== "GET") {
    accessMayHaveChanged();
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
