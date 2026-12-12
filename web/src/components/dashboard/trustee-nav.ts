import type { WorkspaceNavSection, WorkspaceTopItem } from "@/components/platform/shell";
import type { Membership } from "@/lib/api/auth";

export interface TrusteeNavInput {
  orgId: number;
  permissions: readonly string[];
  pathname: string;
}

export function buildTrusteeNav({ orgId, permissions, pathname }: TrusteeNavInput): {
  topNav: WorkspaceTopItem[];
  sideSections: WorkspaceNavSection[];
} {
  const perms = new Set(permissions);
  const canViewSchools = perms.has("school.view");
  const canViewStaff = perms.has("membership.view");
  const canViewRoles = perms.has("role.view");
  const canViewSupport = perms.has("support_grant.view");
  const canViewPrivacy = perms.has("privacy_request.view");

  const base = `/trusts/${orgId}`;
  const isOverview = pathname === "/dashboard";
  const isProfile = pathname === base;
  const isSchools = pathname.startsWith(`${base}/schools`);
  const isStaff = pathname.startsWith(`${base}/staff`);
  const isRoles = pathname.startsWith(`${base}/roles`);
  const isAssignments = pathname.startsWith(`${base}/assignments`);
  const isAdmins = pathname.startsWith(`${base}/administrators`);
  const isSupport = pathname.startsWith(`${base}/support`);
  const isApprovals = pathname.startsWith(`${base}/approvals`);
  const isPrivacyRequests = pathname.startsWith(`${base}/privacy-requests`);
  const isPrivacyPrefs = pathname.startsWith("/account/privacy");
  const isMyAccount = pathname.startsWith("/account") && !isPrivacyPrefs;

  const topNav: WorkspaceTopItem[] = [
    { href: "/dashboard", label: "Overview", current: isOverview },
    ...(canViewSchools ? [{ href: `${base}/schools`, label: "Schools", current: isSchools }] : []),
    ...(canViewStaff ? [{ href: `${base}/staff`, label: "Staff & Invitations", current: isStaff }] : []),
    { href: `${base}/approvals`, label: "Approvals", current: isApprovals },
  ];

  const peopleItems: WorkspaceNavSection["items"] = [
    ...(canViewStaff
      ? [{ href: `${base}/staff`, label: "Staff & Invitations", icon: "operators" as const, tone: "teal" as const, current: isStaff }]
      : []),
    ...(canViewRoles
      ? [{ href: `${base}/roles`, label: "Roles", icon: "lock" as const, tone: "purple" as const, current: isRoles }]
      : []),
    ...(canViewRoles
      ? [{ href: `${base}/assignments`, label: "Role Assignments", icon: "checklist" as const, tone: "indigo" as const, current: isAssignments }]
      : []),
    ...(canViewRoles && canViewStaff
      ? [{ href: `${base}/administrators`, label: "Super Admins", icon: "operators" as const, tone: "teal" as const, current: isAdmins }]
      : []),
  ];

  const sideSections: WorkspaceNavSection[] = [
    {
      heading: "TRUST",
      items: [
        { href: "/dashboard", label: "Overview", icon: "overview", tone: "orange", current: isOverview },
        { href: base, label: "Trust Profile", icon: "organizations", tone: "purple", current: isProfile },
        ...(canViewSchools
          ? [{ href: `${base}/schools`, label: "Schools", icon: "schools" as const, tone: "blue" as const, current: isSchools }]
          : []),
      ],
    },
    ...(peopleItems.length > 0 ? [{ heading: "PEOPLE & ACCESS", items: peopleItems }] : []),
    {
      heading: "GOVERNANCE",
      items: [
        ...(canViewSupport
          ? [{ href: `${base}/support`, label: "Support Access", icon: "support" as const, tone: "green" as const, current: isSupport }]
          : []),
        { href: `${base}/approvals`, label: "Approvals", icon: "check", tone: "green", current: isApprovals },
        ...(canViewPrivacy
          ? [{ href: `${base}/privacy-requests`, label: "Privacy Requests", icon: "legal" as const, tone: "brown" as const, current: isPrivacyRequests }]
          : []),
      ],
    },
    {
      heading: "ACCOUNT",
      items: [
        { href: "/account", label: "My Account", icon: "account", tone: "cyan", current: isMyAccount },
        { href: "/account/privacy", label: "Privacy Preferences", icon: "audit", tone: "indigo", current: isPrivacyPrefs },
      ],
    },
  ];

  return { topNav, sideSections };
}

export function resolveActiveTrustMembership(
  memberships: readonly Membership[] | undefined,
  pathname: string,
  selectedOrgId?: number | null,
): Membership | null {
  const active = (memberships ?? []).filter(
    (m) =>
      m.membership_status === "ACTIVE" &&
      m.organization_type === "TRUST" &&
      m.tenant_permissions.length > 0,
  );
  if (active.length === 0) return null;

  const urlMatch = /^\/trusts\/(\d+)(?:\/|$)/.exec(pathname);
  if (urlMatch) {
    const urlId = Number(urlMatch[1]);
    return active.find((m) => m.organization_id === urlId) ?? null;
  }
  if (selectedOrgId) {
    return active.find((m) => m.organization_id === selectedOrgId) ?? null;
  }
  const firstInstitution = memberships?.find((m) => m.membership_status === "ACTIVE");
  return active.find((m) => m.organization_id === firstInstitution?.organization_id) ?? null;
}
