/**
 * AUTH-ROUTING-001-R2: VEENAKSHARA has exactly two sign-in entry points, both rendering the
 * one shared sign-in component (components/auth/login.tsx) against the same API:
 *
 * - "/"          institutional sign-in (Trustees, Principals, staff);
 * - "/platform"  Platform Administration sign-in (platform operators).
 *
 * These helpers only choose where the screens send people. The server still decides every
 * request: navigation is never a security boundary.
 */
import type { Me } from "./api/auth";

export type SignInContext = "institutional" | "platform";

export const INSTITUTIONAL_ENTRY = "/";
export const PLATFORM_ENTRY = "/platform";

export const ENTRY: Record<SignInContext, string> = {
  institutional: INSTITUTIONAL_ENTRY,
  platform: PLATFORM_ENTRY,
};

/** Screens that only platform operators use; a signed-out visit signs in at /platform. */
const PLATFORM_PATHS = ["/platform", "/trusts/platform", "/trusts/new", "/trusts/onboard-school"];

/** The sign-in entry point for a protected address. */
export function entryFor(path: string): string {
  const platform = PLATFORM_PATHS.some((p) => path === p || path.startsWith(`${p}/`));
  return platform ? PLATFORM_ENTRY : INSTITUTIONAL_ENTRY;
}

/** Where to sign in for a protected address, coming back to it afterwards. */
export function signInHref(path: string): string {
  const entry = entryFor(path);
  return path === entry ? entry : `${entry}?next=${encodeURIComponent(path)}`;
}

/**
 * Whether an authenticated account may use a sign-in entry point. Platform operators use
 * Platform Administration only; everyone else uses the institutional entry. Checked only
 * after the server has accepted the credentials, so nothing about the account is revealed
 * before then.
 */
export function mayUseEntry(
  context: SignInContext,
  me: Pick<Me, "is_platform_operator">,
): boolean {
  return context === "platform" ? me.is_platform_operator : !me.is_platform_operator;
}

/** Where a person lands after signing out: the entry point they sign in at. */
export function signOutEntry(me: Pick<Me, "is_platform_operator"> | null): string {
  return me?.is_platform_operator ? PLATFORM_ENTRY : INSTITUTIONAL_ENTRY;
}

/** The entry point after a sign-out the person chose, which then confirms it. */
export const SIGNED_OUT_PARAM = "signed_out";
export function signedOutHref(me: Pick<Me, "is_platform_operator"> | null): string {
  return `${signOutEntry(me)}?${SIGNED_OUT_PARAM}=1`;
}
