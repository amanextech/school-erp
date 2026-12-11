/**
 * GROUP-B-LEGAL-AND-UX-001: where "Back" on a public legal page goes.
 *
 * The destination comes from trusted context only: the signed-in account (read from the
 * server through the session) decides first. For a signed-out reader, the `from` value a
 * VEENAKSHARA footer link added may pick between the two fixed sign-in entry points. `from`
 * is matched against a closed list and never used as an address, so it cannot redirect
 * anywhere else (no open redirect).
 */
import { homeFor, type Me } from "./api/auth";
import { INSTITUTIONAL_ENTRY, PLATFORM_ENTRY } from "./entry";

export const LEGAL_ORIGIN_PARAM = "from";
export type LegalOrigin = "platform" | "app";

/** The origin a link claimed, if it is one of the known values. */
export function legalOrigin(value: string | null | undefined): LegalOrigin | null {
  return value === "platform" || value === "app" ? value : null;
}

export interface LegalReturn {
  href: string;
  label: string;
  /** Carried on the page's own legal links, so moving between policies keeps it. */
  origin: LegalOrigin | null;
}

export function legalReturn(
  me: Pick<Me, "is_platform_operator" | "platform_activation_pending"> | null,
  claimed: LegalOrigin | null,
): LegalReturn {
  if (me) {
    // Signed in: the account decides, whatever the link said.
    if (me.is_platform_operator) {
      return { href: PLATFORM_ENTRY, label: "Back to Platform Administration", origin: "platform" };
    }
    return { href: homeFor(me), label: "Back to VEENAKSHARA", origin: "app" };
  }
  if (claimed === "platform") {
    return {
      href: PLATFORM_ENTRY,
      label: "Back to Platform Administration sign-in",
      origin: "platform",
    };
  }
  return { href: INSTITUTIONAL_ENTRY, label: "Back to sign in", origin: null };
}
