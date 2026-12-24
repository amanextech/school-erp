/**
 * Authentication and account calls. Field names follow backend/app/api/schemas.py;
 * tests/contract checks them against the backend's OpenAPI document.
 *
 * Public calls (sign-in, registration, recovery) use the login CSRF token; calls for a
 * signed-in person use the session CSRF token. See client.ts.
 */

import { botCheckHeaders } from "../turnstile";
import { publicPost, request, type ApiResult } from "./client";
import type { LegalAcceptanceIn } from "./legal";

export type AuthMethod = "PASSWORD" | "MOBILE_OTP" | "EMAIL_OTP" | "EXTERNAL_IDP";

export interface SessionInfo {
  id: number;
  status: string;
  issued_at: string;
  last_activity_at: string;
  expires_at: string;
  idle_expires_at: string | null;
  auth_method: AuthMethod | null;
  reauthenticated_at: string | null;
  reauth_expires_at: string | null;
  /** True for 15 minutes after sign-in or after confirming identity again. */
  reauth_fresh: boolean;
  redirect_to: string | null;
}

export type OrganizationType = "TRUST" | "STANDALONE_SCHOOL";

export interface Membership {
  organization_id: number;
  legal_name: string;
  display_name: string;
  organization_status: string;
  organization_type: OrganizationType;
  membership_id: number;
  membership_status: string;
  tenant_permissions: string[];
  school_permissions: Record<string, string[]>;
}

export interface Me {
  user: {
    id: number;
    username: string | null;
    first_name: string | null;
    last_name: string | null;
    login_email: string | null;
    email_verified: boolean;
    mobile_number: string | null;
    mobile_verified: boolean;
    account_status: string;
  };
  session: SessionInfo;
  is_platform_operator: boolean;
  /** Effective platform roles; empty while platform_activation_pending is true. */
  platform_roles: string[];
  /** A platform operator who has not verified the login email yet holds no authority. */
  platform_activation_pending?: boolean;
  memberships: Membership[];
}

export interface InvitationDetails {
  valid: boolean;
  organization_id: number;
  organization_name: string;
  role_code: string;
  role_name: string;
  is_super_admin: boolean;
  scope_type: "TENANT" | "SCHOOL";
  school_id: number | null;
  expires_at: string;
  masked_email: string;
}

export interface AcceptedInvitation {
  organization_id: number;
  membership_id: number;
  role_assignment_id: number;
  scope_type: "TENANT" | "SCHOOL";
  school_id: number | null;
  redirect_to: string;
}

/** What the server says after it accepts a request to send a code. */
export interface OtpRequested {
  status: string; // OTP_REQUESTED (login) or OTP_SENT (registration, contacts)
  message?: string;
  masked_mobile?: string | null;
  masked_email?: string | null;
  masked_destination?: string | null;
  masked_target?: string | null;
  channel?: string;
  expires_at: string;
  resend_available_at?: string;
}

export interface RegistrationIntent {
  registration_status: string;
  next_step: string;
  otp_available: boolean;
  masked_email?: string;
  masked_mobile?: string;
  expires_at: string;
  intent_token: string;
}

export type ReauthMethod = "PASSWORD" | "EMAIL_OTP" | "SMS_OTP";
export type PasswordChangeMethod = "CURRENT_PASSWORD" | "EMAIL_OTP";

export interface ContactStatus {
  has_password?: boolean;
  /** What the server will accept from this session; screens offer nothing else. */
  reauthentication_methods?: ReauthMethod[];
  password_change_methods?: PasswordChangeMethod[];
  has_verified_email: boolean;
  masked_email: string | null;
  has_verified_mobile: boolean;
  masked_mobile: string | null;
}

export interface SessionSummary {
  id: number;
  status: string;
  auth_method: AuthMethod | null;
  reauthenticated_at: string | null;
  issued_at: string;
  last_activity_at: string;
  expires_at: string;
  is_current: boolean;
}

// --- Signed-in session -------------------------------------------------------
export const getMe = () => request<Me>("GET", "/auth/me");
export const getSession = () => request<SessionInfo>("GET", "/auth/session");
export const logout = () => request<{ status: string }>("POST", "/auth/logout");

// --- Sign in (public) --------------------------------------------------------
/** How a password sign-in identifier is read; stated explicitly, never guessed by the server. */
export type PasswordIdentifierType = "username" | "email" | "mobile";

/** Password sign-in with a username, verified email or verified mobile (AUTH-CLOSURE-001). */
export const loginWithPassword = (
  identifier_type: PasswordIdentifierType,
  identifier: string,
  password: string,
  botToken?: string | null,
) =>
  publicPost<SessionInfo>(
    "/auth/login/password",
    { identifier_type, identifier, password },
    { headers: botCheckHeaders(botToken) },
  );

/** Bot-checked (SEC-BOT-001): each request, including a resend, needs a fresh token. */
export const requestLoginOtp = (channel: "EMAIL" | "SMS", target: string, botToken?: string | null) =>
  channel === "EMAIL"
    ? publicPost<OtpRequested>("/auth/login/email/otp", { email: target }, { headers: botCheckHeaders(botToken) })
    : publicPost<OtpRequested>(
        "/auth/login/mobile/otp",
        { mobile_number: target },
        { headers: botCheckHeaders(botToken) },
      );

export const verifyLoginOtp = (channel: "EMAIL" | "SMS", target: string, otp_code: string) =>
  channel === "EMAIL"
    ? publicPost<SessionInfo>("/auth/login/email/verify", { email: target, otp_code })
    : publicPost<SessionInfo>("/auth/login/mobile/verify", { mobile_number: target, otp_code });

// --- Registration (public; creates an account, never signs in, grants nothing) --
export interface Names {
  first_name: string;
  last_name: string;
}

export const checkUsername = (username: string) =>
  request<{ username: string; available: boolean; reason: string | null }>(
    "POST",
    "/auth/username-availability",
    { body: { username }, anonymousAllowed: true, noCsrf: true },
  );

export const registerWithUsername = (
  body: Names & {
    username: string;
    password: string;
    password_confirmation: string;
    legal_acceptances?: LegalAcceptanceIn[] | null;
  },
  botToken?: string | null,
) =>
  publicPost<{ user_id: number; username: string }>("/auth/register/username", body, {
    headers: botCheckHeaders(botToken),
  });

export const startContactRegistration = (
  channel: "EMAIL" | "SMS",
  body: Names & { target: string; legal_acceptances?: LegalAcceptanceIn[] | null },
) =>
  channel === "EMAIL"
    ? publicPost<RegistrationIntent>("/auth/register/email", {
        first_name: body.first_name,
        last_name: body.last_name,
        email: body.target,
        ...(body.legal_acceptances !== undefined
          ? { legal_acceptances: body.legal_acceptances }
          : {}),
      })
    : publicPost<RegistrationIntent>("/auth/register/mobile", {
        first_name: body.first_name,
        last_name: body.last_name,
        mobile_number: body.target,
        ...(body.legal_acceptances !== undefined
          ? { legal_acceptances: body.legal_acceptances }
          : {}),
      });

export const requestRegistrationOtp = (
  channel: "EMAIL" | "SMS",
  intent_token: string,
  botToken?: string | null,
) =>
  publicPost<OtpRequested>(
    channel === "EMAIL" ? "/auth/register/email/otp" : "/auth/register/mobile/otp",
    { intent_token },
    { headers: botCheckHeaders(botToken) },
  );

export const completeRegistration = (
  channel: "EMAIL" | "SMS",
  intent_token: string,
  otp_code: string,
) =>
  publicPost<{ user_id: number }>(
    channel === "EMAIL" ? "/auth/register/email/verify" : "/auth/register/mobile/verify",
    { intent_token, otp_code },
  );

// --- Password recovery and change -----------------------------------------------
/**
 * Recovery goes by email only. Text-message recovery is prohibited, so no screen asks for
 * it; CODE sends a one-time code instead of a link.
 */
export const forgotPassword = (
  identifier: string,
  botToken?: string | null,
  method: "LINK" | "CODE" = "LINK",
) =>
  publicPost<{ status: string; message: string }>(
    "/auth/password/forgot",
    method === "CODE" ? { identifier, channel: "EMAIL", method } : { identifier },
    { headers: botCheckHeaders(botToken) },
  );

export const verifyRecoveryCode = (identifier: string, otp_code: string) =>
  publicPost<{ reset_token: string; expires_in_seconds: number }>("/auth/password/recovery/verify", {
    identifier,
    otp_code,
  });

export const resetPassword = (body: {
  token: string;
  new_password: string;
  new_password_confirmation: string;
}) => publicPost<{ status: string; message: string }>("/auth/password/reset", body);

export const changePassword = (
  body: { new_password: string; new_password_confirmation: string } & (
    | { current_password: string }
    | { otp_channel: "EMAIL"; otp_code: string }
  ),
) => request<{ status: string }>("POST", "/auth/password/change", { body });

export const requestPasswordChangeOtp = (channel: "EMAIL") =>
  request<OtpRequested>("POST", "/auth/password/change/otp", { body: { channel } });

// --- Account activation (public) ----------------------------------------------
export type ActivationContact = { email: string } | { mobile_number: string };

/** The answer is the same whether or not an invitation exists. */
export const startActivation = (contact: ActivationContact, botToken?: string | null) =>
  publicPost<{ status: string; message: string }>("/auth/activation/start", contact, {
    headers: botCheckHeaders(botToken),
  });

export const completeActivation = (
  body: Names & {
    password: string;
    password_confirmation: string;
    legal_acceptances?: LegalAcceptanceIn[];
  } & ({ token: string } | (ActivationContact & { otp_code: string })),
) => publicPost<{ status: string; message: string }>("/auth/activation/complete", body);

// --- Assisted recovery: the person's own device --------------------------------
/**
 * The device's credential is an HttpOnly cookie the server sets and reads; this application
 * never sees it. Only the case number and expiry come back.
 */
export interface AssistedRecoveryRequest {
  case_number: string;
  expires_at: string;
}

/** What this browser is holding, or nulls. */
export const currentAssistedRecovery = () =>
  request<{ case_number: string | null; expires_at: string | null }>(
    "GET",
    "/auth/recovery/assisted/current",
  );

export const discardAssistedRecovery = () =>
  publicPost<{ status: string; message: string }>("/auth/recovery/assisted/discard", undefined);

export const requestAssistedRecovery = (identifier: string, botToken?: string | null) =>
  publicPost<AssistedRecoveryRequest>(
    "/auth/recovery/assisted/request",
    { identifier },
    { headers: botCheckHeaders(botToken) },
  );

export const completeAssistedRecovery = (body: {
  case_number: string;
  new_password: string;
  new_password_confirmation: string;
  username?: string;
}) => publicPost<{ status: string; message: string }>("/auth/recovery/assisted/complete", body);

// --- What this deployment offers ----------------------------------------------
export const getCapabilities = () =>
  request<{
    email_codes: boolean;
    mobile_codes: boolean;
    sms_recovery: boolean;
    assisted_recovery: boolean;
  }>("GET", "/auth/capabilities");

// --- Reauthentication --------------------------------------------------------
export const requestReauthOtp = (channel: "EMAIL" | "SMS") =>
  request<OtpRequested>("POST", "/auth/reauthenticate/otp", { body: { channel } });

export const reauthenticate = (
  proof: { password: string } | { otp_channel: "EMAIL" | "SMS"; otp_code: string },
) => request<SessionInfo>("POST", "/auth/reauthenticate", { body: proof });

// --- Verified contacts ---------------------------------------------------------
export const getContacts = () => request<ContactStatus>("GET", "/auth/contacts");

const contactBody = (channel: "EMAIL" | "SMS", target: string, replace: boolean) => ({
  ...(channel === "EMAIL" ? { email: target } : { mobile_number: target }),
  // Replacing an already verified contact is stated, never assumed.
  ...(replace ? { replace: true } : {}),
});

export const linkContact = (channel: "EMAIL" | "SMS", target: string, replace = false) =>
  request<OtpRequested>(
    "POST",
    channel === "EMAIL" ? "/auth/contacts/email/link" : "/auth/contacts/mobile/link",
    { body: contactBody(channel, target, replace) },
  );

export const verifyContact = (
  channel: "EMAIL" | "SMS",
  target: string,
  otp_code: string,
  replace = false,
) =>
  request<ContactStatus>(
    "POST",
    channel === "EMAIL" ? "/auth/contacts/email/verify" : "/auth/contacts/mobile/verify",
    { body: { ...contactBody(channel, target, replace), otp_code } },
  );

export const removeContact = (channel: "EMAIL" | "SMS") =>
  request<ContactStatus>(
    "POST",
    channel === "EMAIL" ? "/auth/contacts/email/remove" : "/auth/contacts/mobile/remove",
  );

// --- Sessions ------------------------------------------------------------------
export const listSessions = () =>
  request<{ items: SessionSummary[]; total: number }>("GET", "/auth/sessions");

export const revokeSession = (id: number) =>
  request<{ id: number; status: string; already_revoked: boolean }>(
    "POST",
    `/auth/sessions/${id}/revoke`,
  );

// --- Invitations ---------------------------------------------------------------
export const checkInvitation = (token: string) =>
  request<InvitationDetails>("POST", "/invitations/check", {
    body: { token },
    anonymousAllowed: true,
  });

/**
 * An invitation addressed to the signed-in account's verified email or mobile number. A
 * mobile invitation names no institution or role until a fresh code proves the number.
 */
export interface MyInvitation {
  id: number;
  requires_mobile_code?: boolean;
  organization_id: number | null;
  organization_name: string | null;
  role_name: string | null;
  is_super_admin: boolean;
  scope_type: "TENANT" | "SCHOOL" | null;
  school_id: number | null;
  expires_at: string;
  state: "AVAILABLE" | "EXPIRED" | "REVOKED" | "ACCEPTED" | "ORGANIZATION_INACTIVE";
}

export const listMyInvitations = () =>
  request<{ items: MyInvitation[]; total: number }>("GET", "/invitations/mine");

export const acceptMyInvitation = (
  id: number,
  mobile_code?: string,
): Promise<ApiResult<AcceptedInvitation>> =>
  request<AcceptedInvitation>(
    "POST",
    `/invitations/${id}/accept`,
    mobile_code ? { body: { mobile_code } } : {},
  );

/** Sends a code to the invited number. */
export const requestInvitationCode = (id: number) =>
  request<OtpRequested>("POST", `/invitations/${id}/mobile-code`);

/** Shows the invitation to the holder of the number; the code is still needed to accept. */
export const revealInvitation = (id: number, mobile_code: string) =>
  request<MyInvitation>("POST", `/invitations/${id}/mobile-code`, {
    body: { mobile_code },
    readOnly: true,
  });

export const acceptInvitation = (token: string): Promise<ApiResult<AcceptedInvitation>> =>
  request<AcceptedInvitation>("POST", "/invitations/accept", { body: { token } });

/** Where to go after signing in when no destination was requested. */
export function homeFor(me: Pick<Me, "is_platform_operator" | "platform_activation_pending">): string {
  if (me.is_platform_operator) {
    return me.platform_activation_pending ? "/account/contacts" : "/platform";
  }
  return "/dashboard";
}

/** Only same-site paths: a link can never send a signed-in person to another site. */
export function safeNext(value: string | null | undefined, fallback = "/trusts"): string {
  if (!value || !value.startsWith("/") || value.startsWith("//") || value.includes("\\")) {
    return fallback;
  }
  return value;
}
