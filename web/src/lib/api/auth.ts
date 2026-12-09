/** Session, current-user and invitation calls (TRUST-009). */

import { request, type ApiResult } from "./client";

export interface SessionInfo {
  id: number;
  status: string;
  issued_at: string;
  last_activity_at: string;
  expires_at: string;
  idle_expires_at: string | null;
  mfa_verified: boolean;
  redirect_to: string | null;
}

export interface Membership {
  organization_id: number;
  legal_name: string;
  display_name: string;
  organization_status: string;
  membership_id: number;
  membership_status: string;
  tenant_permissions: string[];
  school_permissions: Record<string, string[]>;
}

export interface Me {
  user: {
    id: number;
    login_email: string | null;
    email_verified: boolean;
    account_status: string;
  };
  session: SessionInfo;
  is_platform_operator: boolean;
  platform_roles: string[];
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

export const getMe = () => request<Me>("GET", "/auth/me");
export const getSession = () => request<SessionInfo>("GET", "/auth/session");
export const logout = () => request<{ status: string }>("POST", "/auth/logout");

export const checkInvitation = (token: string) =>
  request<InvitationDetails>("POST", "/invitations/check", {
    body: { token },
    anonymousAllowed: true,
  });

export const acceptInvitation = (token: string): Promise<ApiResult<AcceptedInvitation>> =>
  request<AcceptedInvitation>("POST", "/invitations/accept", { body: { token } });

export const loginPath = (next: string) => `/api/v1/auth/login?next=${encodeURIComponent(next)}`;

/**
 * Whether sign-in can be started. The redirect is not followed: the browser must
 * navigate to the provider itself.
 */
export async function loginAvailability(): Promise<"available" | "not_configured" | "unknown"> {
  try {
    const response = await fetch(loginPath("/"), {
      redirect: "manual",
      cache: "no-store",
      credentials: "include",
    });
    if (response.type === "opaqueredirect" || response.status === 302) return "available";
    if (response.status === 503) {
      const body = (await response.json().catch(() => null)) as { code?: string } | null;
      if (body?.code === "IDP_NOT_CONFIGURED") return "not_configured";
    }
  } catch {
    // Reported as unknown below.
  }
  return "unknown";
}
