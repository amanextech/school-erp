/**
 * Works out, from its format alone, whether what a person typed in the single
 * "Username, email or mobile number" box is a username, an email address or a mobile
 * number. Nothing is sent to the server to decide, so the answer never depends on
 * whether an account exists (no account enumeration).
 *
 * Rules, matching the server's validation (backend/app/authn/accounts.py,
 * backend/app/authn/phones.py, backend/app/validation.py):
 *
 * 1. Contains "@"                                  → email.
 * 2. Only digits, spaces, "+", "(", ")" and "-", and either starts with "+" or contains
 *    a space, bracket or hyphen                     → mobile. Usernames may hold only
 *    a–z, 0–9, "." and "_", so these cannot be usernames.
 * 3. Only digits, 7 to 15 of them                   → mobile, but *ambiguous*: a username
 *    may also be all digits. The screen offers "use it as a username" instead.
 * 4. Only letters, digits, "." and "_"             → username (the server lower-cases it).
 * 5. Anything else                                 → not recognised.
 *
 * Mobile numbers without a country code are read by the server as Indian (+91).
 */

import { emailError } from "./format";

export type IdentifierKind = "username" | "email" | "mobile";

export type Identifier =
  | { kind: "empty" }
  | { kind: "unknown" }
  | { kind: IdentifierKind; ambiguous: boolean };

const PHONE_CHARS = /^\+?[0-9 ()-]+$/;
const DIGITS_ONLY = /^[0-9]{7,15}$/;
const USERNAME_CHARS = /^[A-Za-z0-9._]+$/;

export function classifyIdentifier(raw: string): Identifier {
  const value = raw.trim();
  if (!value) return { kind: "empty" };
  if (value.includes("@")) return { kind: "email", ambiguous: false };
  if (DIGITS_ONLY.test(value)) return { kind: "mobile", ambiguous: true };
  if (PHONE_CHARS.test(value) && /[0-9]/.test(value) && /[+ ()-]/.test(value)) {
    return { kind: "mobile", ambiguous: false };
  }
  if (USERNAME_CHARS.test(value)) return { kind: "username", ambiguous: false };
  return { kind: "unknown" };
}

/** The mobile number format the server accepts: digits with an optional leading +. */
export const mobileError = (value: string) =>
  /^\+?[0-9][0-9 ()-]{6,18}$/.test(value.trim()) ? undefined : "Enter a valid mobile number.";

/** A username the server could accept: 3–32 of a–z, 0–9, "." and "_". */
export const usernameError = (value: string) => {
  const v = value.trim().toLowerCase();
  if (v.length < 3 || v.length > 32) return "A username has 3 to 32 characters.";
  if (!/^[a-z0-9._]+$/.test(v)) return "Use only letters, digits, full stops and underscores.";
  if (/^[._]|[._]$/.test(v)) return "A username cannot start or end with a full stop or underscore.";
  if (v.includes("..")) return "A username cannot contain two full stops together.";
  return undefined;
};

export const IDENTIFIER_REQUIRED = "Enter your username, email address or mobile number.";
export const IDENTIFIER_UNKNOWN =
  "Enter a username (letters, digits, . and _), an email address or a mobile number.";

/** The problem with the value for the kind it was taken as, if any. */
export function identifierError(value: string, kind: IdentifierKind | "empty" | "unknown") {
  if (kind === "empty") return IDENTIFIER_REQUIRED;
  if (kind === "unknown") return IDENTIFIER_UNKNOWN;
  if (kind === "email") return emailError(value);
  if (kind === "mobile") return mobileError(value);
  return undefined;
}

/** A one-line, format-only description of what happens next for this value. */
export function identifierHint(kind: IdentifierKind | "empty" | "unknown", purpose: "sign-in" | "register") {
  if (purpose === "sign-in") {
    switch (kind) {
      // GROUP-B-LEGAL-AND-UX-001: identifier and password are shown together, so the hint
      // no longer announces a separate password step.
      case "email":
        return "A verified email address can also receive a one-time sign-in code.";
      case "mobile":
        return "A verified mobile number can also receive a one-time sign-in code. Without a country code, +91 is used.";
      case "username":
        return undefined;
      default:
        return "Sign in with your password. Verified email and mobile can also use a one-time code.";
    }
  }
  switch (kind) {
    case "email":
      return "We will email you a 6-digit verification code.";
    case "mobile":
      return "We will text you a 6-digit code. Without a country code, +91 is used.";
    case "username":
      return "You will choose a password next.";
    default:
      return "Email and mobile are verified by a code; a username needs a password.";
  }
}
