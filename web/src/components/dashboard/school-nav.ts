import type { WorkspaceNavSection, WorkspaceTopItem } from "@/components/platform/shell";
import type { Membership } from "@/lib/api/auth";

export interface SchoolNavInput {
  orgId: number;
  membership: Membership;
  pathname: string;
  schoolId?: number;
  /** Whether assisted recovery is offered here (useCapabilities). */
  assisted?: boolean;
}

export function buildSchoolNav({ orgId, membership, pathname, schoolId, assisted }: SchoolNavInput): {
  topNav: WorkspaceTopItem[];
  sideSections: WorkspaceNavSection[];
} {
  const primarySchoolId = schoolId ?? resolveSchoolId(membership, pathname);
  const hasPerm = (code: string) =>
    primarySchoolId !== undefined &&
    (membership.tenant_permissions.includes(code) ||
      membership.school_permissions[String(primarySchoolId)]?.includes(code));

  const canViewSchools = hasPerm("school.view");
  const canViewCampuses = hasPerm("campus.view");
  const canViewStaff = hasPerm("membership.view");
  const canViewRoles = hasPerm("role.view");
  const canViewAcademic = hasPerm("academic.view");
  const canViewStudents = hasPerm("student.view");

  const canViewRegulatory = hasPerm("school_regulatory.view");
  const canViewDocuments = hasPerm("document.view");
  const canViewCommittees = hasPerm("committee.view");
  const canViewBranding = hasPerm("branding.view");
  const canViewPolicies = hasPerm("policy.view");
  const canViewNumbering = hasPerm("numbering.view");
  const canViewBulkData = canViewAcademic || canViewCampuses;

  const canAdminTeaching = ["teaching_assignment.view", "teaching_assignment.manage", "role.manage", "student_relationship.manage"]
    .some(hasPerm);
  const base = `/trusts/${orgId}`;
  const schoolProfileHref = `${base}/schools/${primarySchoolId}`;
  const campusesHref = `${base}/schools/${primarySchoolId}/campuses`;
  const isOverview = pathname === "/dashboard";
  const isCampuses = pathname.startsWith(`${base}/schools/`) && pathname.endsWith("/campuses");
  const isTemplates = pathname.startsWith(`${base}/schools/`) && pathname.endsWith("/trust-templates");
  const isAcademic = pathname.startsWith(`${base}/schools/`) && pathname.endsWith("/academic-setup");
  const inSection = (section: string) => pathname.startsWith(`${base}/schools/`) && pathname.endsWith(`/${section}`);
  const isRegulatory = inSection("regulatory-profile");
  const isAffiliations = inSection("affiliations");
  const isDocuments = inSection("documents");
  const isCommittees = inSection("committees");
  const isBranding = inSection("branding");
  const isSettings = inSection("settings");
  const isNumbering = inSection("numbering");
  const isBulkData = inSection("bulk-data");
  const isRollover = inSection("academic-rollover");
  const isReadiness = inSection("readiness");
  const isMyTeaching = pathname.startsWith(`${base}/schools/`) && pathname.includes("/my-classes");
  const isTeachingAdmin = inSection("teaching");
  const isStudents = pathname.startsWith(`${base}/schools/`) && pathname.includes("/students");
  const isSchools = (pathname === `${base}/schools` || pathname.startsWith(`${base}/schools/`)) && !isCampuses && !isTemplates && !isAcademic && !isRegulatory && !isAffiliations && !isDocuments && !isCommittees && !isBranding && !isSettings && !isNumbering && !isBulkData && !isRollover && !isReadiness && !isStudents && !isMyTeaching && !isTeachingAdmin;
  const isStaff = pathname.startsWith(`${base}/staff`);
  const isDelegations = pathname.startsWith(`${base}/delegations`);
  const isHistory = pathname.startsWith(`${base}/access-history`);
  const isRoles = pathname.startsWith(`${base}/roles`);
  const isAssignments = pathname.startsWith(`${base}/assignments`);
  const isApprovals = pathname.startsWith(`${base}/approvals`);
  const isPrivacyPrefs = pathname.startsWith("/account/privacy");
  const isMyAccount = pathname.startsWith("/account") && !isPrivacyPrefs;

  const topNav: WorkspaceTopItem[] = [
    { href: "/dashboard", label: "Overview", current: isOverview },
    ...(canViewSchools ? [{ href: schoolProfileHref, label: "School Profile", current: isSchools }] : []),
    ...(canViewStaff ? [{ href: `${base}/staff`, label: "Staff & Invitations", current: isStaff }] : []),
    { href: `${base}/approvals`, label: "Approvals", current: isApprovals },
  ];

  const adminItems: WorkspaceNavSection["items"] = [
    ...(canViewStaff
      ? [{ href: `${base}/staff`, label: "Staff & Invitations", icon: "operators" as const, tone: "teal" as const, current: isStaff }]
      : []),
    ...(canViewRoles
      ? [{ href: `${base}/roles`, label: "Roles", icon: "lock" as const, tone: "purple" as const, current: isRoles }]
      : []),
    ...(canViewRoles
      ? [{ href: `${base}/assignments`, label: "Role Assignments", icon: "checklist" as const, tone: "indigo" as const, current: isAssignments }]
      : []),
    ...(canViewRoles
      ? [{ href: `${base}/delegations`, label: "Delegation", icon: "operators" as const, tone: "green" as const, current: isDelegations }]
      : []),
    ...(hasPerm("audit.view")
      ? [{ href: `${base}/access-history`, label: "Access History", icon: "audit" as const, tone: "brown" as const, current: isHistory }]
      : []),
    ...(assisted && hasPerm("account_recovery.manage")
      ? [{ href: `${base}/recovery-cases`, label: "Account Recovery", icon: "support" as const, tone: "green" as const, current: pathname.startsWith(`${base}/recovery-cases`) }]
      : []),
  ];

  const complianceItems: WorkspaceNavSection["items"] = [
    ...(canViewRegulatory
      ? [
          { href: `${base}/schools/${primarySchoolId}/regulatory-profile`, label: "Regulatory Profile", icon: "legal" as const, tone: "orange" as const, current: isRegulatory },
          { href: `${base}/schools/${primarySchoolId}/affiliations`, label: "Affiliations & Recognition", icon: "organizations" as const, tone: "green" as const, current: isAffiliations },
        ]
      : []),
    ...(canViewDocuments
      ? [{ href: `${base}/schools/${primarySchoolId}/documents`, label: "Compliance Documents", icon: "checklist" as const, tone: "cyan" as const, current: isDocuments }]
      : []),
  ];

  const sideSections: WorkspaceNavSection[] = [
    {
      heading: "SCHOOL",
      items: [
        { href: "/dashboard", label: "Overview", icon: "overview", tone: "orange", current: isOverview },
        ...(canViewSchools
          ? [{ href: schoolProfileHref, label: "School Profile", icon: "schools" as const, tone: "blue" as const, current: isSchools }]
          : []),
        ...(canViewSchools
          ? [{ href: `${base}/schools/${primarySchoolId}/readiness`, label: "Setup Readiness", icon: "checklist" as const, tone: "green" as const, current: isReadiness }]
          : []),
        ...(canViewCampuses
          ? [{ href: campusesHref, label: "Campuses", icon: "pin" as const, tone: "purple" as const, current: isCampuses }]
          : []),
        ...(canViewAcademic
          ? [{ href: `${base}/schools/${primarySchoolId}/trust-templates`, label: "Trust Templates", icon: "checklist" as const, tone: "teal" as const, current: isTemplates }]
          : []),
        ...(canViewAcademic
          ? [{ href: `${base}/schools/${primarySchoolId}/academic-setup`, label: "Academic Setup", icon: "legal" as const, tone: "brown" as const, current: isAcademic }]
          : []),
        ...(canViewAcademic
          ? [{ href: `${base}/schools/${primarySchoolId}/academic-rollover`, label: "Academic Rollover", icon: "checklist" as const, tone: "orange" as const, current: isRollover }]
          : []),
        ...(canViewBulkData
          ? [{ href: `${base}/schools/${primarySchoolId}/bulk-data`, label: "Bulk Master Data", icon: "checklist" as const, tone: "cyan" as const, current: isBulkData }]
          : []),
        ...(canViewStudents
          ? [{ href: `${base}/schools/${primarySchoolId}/students`, label: "Students", icon: "account" as const, tone: "teal" as const, current: isStudents }]
          : []),
        ...(primarySchoolId !== undefined
          ? [{ href: `${base}/schools/${primarySchoolId}/my-classes`, label: "My Teaching", icon: "account" as const, tone: "green" as const, current: isMyTeaching }]
          : []),
        ...(canAdminTeaching
          ? [{ href: `${base}/schools/${primarySchoolId}/teaching`, label: "Teaching Access", icon: "checklist" as const, tone: "indigo" as const, current: isTeachingAdmin }]
          : []),
        ...(canViewBranding
          ? [{ href: `${base}/schools/${primarySchoolId}/branding`, label: "School Branding", icon: "overview" as const, tone: "purple" as const, current: isBranding }]
          : []),
      ],
    },
    ...(complianceItems.length > 0 ? [{ heading: "COMPLIANCE", items: complianceItems }] : []),
    ...(adminItems.length > 0 ? [{ heading: "ADMINISTRATION", items: adminItems }] : []),
    {
      heading: "GOVERNANCE",
      items: [
        ...(canViewCommittees
          ? [{ href: `${base}/schools/${primarySchoolId}/committees`, label: "Committees", icon: "operators" as const, tone: "teal" as const, current: isCommittees }]
          : []),
        { href: `${base}/approvals`, label: "Approvals", icon: "check", tone: "green", current: isApprovals },
        ...(canViewPolicies
          ? [{ href: `${base}/schools/${primarySchoolId}/settings`, label: "School Settings", icon: "settings" as const, tone: "purple" as const, current: isSettings }]
          : []),
        ...(canViewNumbering
          ? [{ href: `${base}/schools/${primarySchoolId}/numbering`, label: "Numbering Schemes", icon: "checklist" as const, tone: "indigo" as const, current: isNumbering }]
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

export function resolveActiveSchoolMembership(
  memberships: readonly Membership[] | undefined,
  pathname: string,
  selectedOrgId?: number | null,
): Membership | null {
  const active = (memberships ?? []).filter((m) => m.membership_status === "ACTIVE");
  if (active.length === 0) return null;

  const urlMatch = /^\/trusts\/(\d+)(?:\/|$)/.exec(pathname);
  const candidate =
    urlMatch
      ? active.find((m) => m.organization_id === Number(urlMatch[1]))
      : (selectedOrgId ? active.find((m) => m.organization_id === selectedOrgId) : undefined) ?? active[0];
  if (!candidate) return null;

  const isTrustWide =
    candidate.organization_type === "TRUST" && candidate.tenant_permissions.length > 0;
  return isTrustWide ? null : candidate;
}

export function resolveSchoolId(membership: Membership, pathname: string): number | undefined {
  const ids = Object.keys(membership.school_permissions).map(Number)
    .filter((id) => Number.isSafeInteger(id) && id > 0);
  const match = /^\/trusts\/(\d+)\/schools\/(\d+)(?:\/|$)/.exec(pathname);
  if (match) {
    const id = Number(match[2]);
    return Number(match[1]) === membership.organization_id && ids.includes(id) ? id : undefined;
  }
  return ids.length === 1 ? ids[0] : undefined;
}
