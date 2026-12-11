/**
 * Cloudflare Turnstile loader (SEC-BOT-001).
 *
 * Only the public site key reaches the browser (NEXT_PUBLIC_TURNSTILE_SITE_KEY); the secret
 * stays on the FastAPI server, which alone decides whether a token is acceptable. With no
 * site key configured the check is off in the browser and no token is sent; the server
 * then accepts or refuses according to its own configuration (strict environments refuse).
 */

export const TURNSTILE_ORIGIN = "https://challenges.cloudflare.com";
/** Loaded from Cloudflare's exact URL: Cloudflare warns that proxying or caching it breaks updates. */
export const TURNSTILE_SCRIPT = `${TURNSTILE_ORIGIN}/turnstile/v0/api.js?render=explicit`;
/** The header the backend reads the token from. */
export const TURNSTILE_HEADER = "X-Turnstile-Token";

/** One action per public journey; the server checks the token was solved for that action. */
export type TurnstileAction = "login" | "register" | "password_recovery";

export interface TurnstileRenderOptions {
  sitekey: string;
  action: TurnstileAction;
  theme: "light" | "dark" | "auto";
  size: "normal" | "flexible" | "compact";
  appearance?: "always" | "execute" | "interaction-only";
  language?: string;
  retry?: "auto" | "never";
  "refresh-expired"?: "auto" | "manual" | "never";
  "refresh-timeout"?: "auto" | "manual" | "never";
  "response-field"?: boolean;
  callback: (token: string) => void;
  "expired-callback": () => void;
  "timeout-callback": () => void;
  "error-callback": (code: string) => boolean | void;
}

export interface TurnstileApi {
  render: (container: HTMLElement, options: TurnstileRenderOptions) => string | undefined;
  reset: (widgetId: string) => void;
  remove: (widgetId: string) => void;
}

declare global {
  interface Window {
    turnstile?: TurnstileApi;
  }
}

/** The public site key, or "" when bot protection is not configured for this build. */
export function turnstileSiteKey(): string {
  return (process.env.NEXT_PUBLIC_TURNSTILE_SITE_KEY ?? "").trim();
}

let loading: Promise<TurnstileApi> | null = null;

/** Loads Cloudflare's script once per page; later callers share the same promise. */
export function loadTurnstile(): Promise<TurnstileApi> {
  if (typeof window === "undefined") return Promise.reject(new Error("no window"));
  if (window.turnstile) return Promise.resolve(window.turnstile);
  if (loading) return loading;
  loading = new Promise<TurnstileApi>((resolve, reject) => {
    const script = document.createElement("script");
    script.src = TURNSTILE_SCRIPT;
    script.async = true;
    script.onload = () => {
      if (window.turnstile) resolve(window.turnstile);
      else reject(new Error("turnstile unavailable"));
    };
    script.onerror = () => reject(new Error("turnstile script failed"));
    document.head.appendChild(script);
  }).catch((error: unknown) => {
    // Allow a later attempt (for example after the connection returns).
    loading = null;
    document.querySelector(`script[src="${TURNSTILE_SCRIPT}"]`)?.remove();
    throw error;
  });
  return loading;
}

/** Test hook: forget the shared loader between tests. */
export function resetTurnstileLoaderForTests() {
  loading = null;
}

/** Headers carrying a token, or none when there is no token to send. */
export function botCheckHeaders(token: string | null | undefined): Record<string, string> {
  return token ? { [TURNSTILE_HEADER]: token } : {};
}
