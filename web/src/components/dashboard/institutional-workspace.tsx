"use client";

import Link from "next/link";
import { useState } from "react";

import { ResourceView } from "@/components/api-states";
import {
  Badge,
  Card,
  EmptyState,
  Notice,
  PageHeader,
  Select,
  StatusBadge,
  buttonClass,
  linkClass,
} from "@/design-system";
import type { Membership } from "@/lib/api/auth";
import { getOrganization, listMembers, pageSchools, type School } from "@/lib/api/organizations";
import { typeLabel } from "@/lib/organization";
import { useAccess } from "@/lib/session";
import { useResource } from "@/lib/use-resource";

import { WorkspaceFrame, type WorkspaceNavGroup } from "./workspace-frame";

/**
 * Institutional landing workspace (/dashboard).
 * Adapts to Trust-wide (Trustee / Super Admin) vs School-scoped (Principal / School Admin)
 * purely from server-verified `/auth/me` memberships and permissions.
 */
export function InstitutionalWorkspace() {
  const { me, isPlatformOperator } = useAccess();
  const activeMemberships = (me?.memberships ?? []).filter(
    (m) => m.membership_status === "ACTIVE",
  );
  const [selectedOrgId, setSelectedOrgId] = useState<number | null>(null);

  if (!me) return null;

  if (isPlatformOperator) {
    return (
      <div className="mx-auto max-w-xl space-y-4">
        <Notice tone="info">
          Platform operators do not hold institutional dashboards. Use Platform Administration.
        </Notice>
        <Link href="/platform" className={buttonClass("primary")}>
          Open Platform Administration
        </Link>
      </div>
    );
  }

  if (activeMemberships.length === 0) {
    return (
      <div className="mx-auto max-w-xl space-y-4">
        <PageHeader
          accent
          title="Welcome to VEENAKSHARA"
          description="You do not have an active organization or school membership yet."
        />
        <EmptyState title="No active institution">
          Check your pending invitations or manage your account settings below.
        </EmptyState>
        <div className="flex flex-wrap gap-2">
          <Link href="/trusts" className={buttonClass("primary")}>
            View invitations & organizations
          </Link>
          <Link href="/account" className={buttonClass("secondary")}>
            My account
          </Link>
        </div>
      </div>
    );
  }

  const membership =
    activeMemberships.find((m) => m.organization_id === selectedOrgId) ?? activeMemberships[0];

  const isTrustWide =
    membership.organization_type === "TRUST" && membership.tenant_permissions.length > 0;

  return (
    <div className="space-y-4">
      {activeMemberships.length > 1 && (
        <div className="flex flex-wrap items-center justify-end gap-2">
          <label htmlFor="workspace-org-select" className="text-xs font-medium text-secondary">
            Institution
          </label>
          <Select
            id="workspace-org-select"
            value={String(membership.organization_id)}
            onChange={(e) => setSelectedOrgId(Number(e.target.value))}
            className="w-auto py-1.5 text-sm"
          >
            {activeMemberships.map((m) => (
              <option key={m.organization_id} value={m.organization_id}>
                {m.display_name}
              </option>
            ))}
          </Select>
        </div>
      )}

      {isTrustWide ? (
        <TrusteeWorkspace membership={membership} />
      ) : (
        <PrincipalWorkspace membership={membership} />
      )}
    </div>
  );
}

function TrusteeWorkspace({ membership }: { membership: Membership }) {
  const orgId = membership.organization_id;
  const perms = new Set(membership.tenant_permissions);
  const canViewSchools = perms.has("school.view");
  const canViewStaff = perms.has("membership.view");
  const canViewRoles = perms.has("role.view");
  const canViewSupport = perms.has("support_grant.view");

  const orgResource = useResource(() => getOrganization(orgId), `dash-org-${orgId}`);
  const schoolsResource = useResource(
    () => (canViewSchools ? pageSchools(orgId, 10, 0) : Promise.resolve({ ok: true as const, data: { items: [], total: 0, limit: 10, offset: 0 } })),
    `dash-schools-${orgId}`,
  );
  const membersResource = useResource(
    () => (canViewStaff ? listMembers(orgId) : Promise.resolve({ ok: true as const, data: [] })),
    `dash-members-${orgId}`,
  );

  const navGroups: WorkspaceNavGroup[] = [
    {
      heading: "Trust Administration",
      items: [
        { label: "Overview", href: "/dashboard", current: true },
        { label: "Trust Profile", href: `/trusts/${orgId}` },
        ...(canViewSchools ? [{ label: "Schools", href: `/trusts/${orgId}/schools` }] : []),
        ...(canViewStaff ? [{ label: "Staff & Invitations", href: `/trusts/${orgId}/staff` }] : []),
        ...(canViewRoles ? [{ label: "Roles", href: `/trusts/${orgId}/roles` }] : []),
        ...(canViewRoles
          ? [{ label: "Role Assignments", href: `/trusts/${orgId}/assignments` }]
          : []),
        ...(canViewRoles && canViewStaff
          ? [{ label: "Super Admins", href: `/trusts/${orgId}/administrators` }]
          : []),
        ...(canViewSupport
          ? [{ label: "Support Access", href: `/trusts/${orgId}/support` }]
          : []),
        { label: "Approvals", href: `/trusts/${orgId}/approvals` },
      ],
    },
    {
      heading: "Account",
      items: [{ label: "My Account", href: "/account" }],
    },
  ];

  const org = orgResource.resource.state === "ready" ? orgResource.resource.data : null;

  return (
    <WorkspaceFrame sidebarLabel="Trust navigation" groups={navGroups}>
      <PageHeader
        accent
        title={membership.display_name}
        description="Trust Administration"
        badge={<StatusBadge status={org?.status ?? membership.organization_status} />}
      />

      <div className="grid gap-4 sm:grid-cols-2">
        <Card title="Authorized Trust Scope">
          <ResourceView resource={orgResource.resource} onRetry={orgResource.retry} label="Loading Trust">
            {(data) => (
              <dl className="space-y-2 text-sm">
                <div className="flex flex-wrap justify-between gap-2">
                  <dt className="text-secondary">Organization</dt>
                  <dd className="font-medium text-heading">{data.display_name}</dd>
                </div>
                <div className="flex flex-wrap justify-between gap-2">
                  <dt className="text-secondary">Type</dt>
                  <dd>{typeLabel(data.organization_type)}</dd>
                </div>
                <div className="flex flex-wrap justify-between gap-2">
                  <dt className="text-secondary">Time zone</dt>
                  <dd>{data.timezone}</dd>
                </div>
                <div className="flex flex-wrap justify-between gap-2">
                  <dt className="text-secondary">Scope</dt>
                  <dd>
                    <Badge tone="blue">Trust-wide ({perms.size} permissions)</Badge>
                  </dd>
                </div>
              </dl>
            )}
          </ResourceView>
        </Card>

        <Card title="Schools">
          {!canViewSchools ? (
            <EmptyState title="School list unavailable">
              Your current role does not include school viewing permission.
            </EmptyState>
          ) : (
            <ResourceView
              resource={schoolsResource.resource}
              onRetry={schoolsResource.retry}
              label="Loading schools"
            >
              {(page) =>
                page.items.length === 0 ? (
                  <EmptyState title="No schools added yet">
                    Add a school from the Schools section.
                  </EmptyState>
                ) : (
                  <div className="space-y-3">
                    <ul className="divide-y divide-line text-sm">
                      {page.items.map((school) => (
                        <li key={school.id} className="flex items-center justify-between gap-2 py-2">
                          <div className="min-w-0">
                            <p className="truncate font-medium text-heading">{school.display_name}</p>
                            <p className="truncate text-xs text-secondary">{school.legal_name}</p>
                          </div>
                          <StatusBadge status={school.status} />
                        </li>
                      ))}
                    </ul>
                    <Link href={`/trusts/${orgId}/schools`} className={linkClass}>
                      Manage schools ({page.total}) →
                    </Link>
                  </div>
                )
              }
            </ResourceView>
          )}
        </Card>

        <Card title="Supported Trust Actions">
          <p className="text-sm leading-6 text-secondary">
            Manage Trust profile, schools, staff invitations, role definitions, and governance
            approvals.
          </p>
          <div className="mt-4 flex flex-wrap gap-2">
            {canViewSchools && (
              <Link href={`/trusts/${orgId}/schools`} className={buttonClass("primary")}>
                Schools
              </Link>
            )}
            {canViewStaff && (
              <Link href={`/trusts/${orgId}/staff`} className={buttonClass("secondary")}>
                Staff & invitations
                {membersResource.resource.state === "ready"
                  ? ` (${membersResource.resource.data.length})`
                  : ""}
              </Link>
            )}
            {canViewRoles && (
              <Link href={`/trusts/${orgId}/roles`} className={buttonClass("secondary")}>
                Roles
              </Link>
            )}
            <Link href={`/trusts/${orgId}/approvals`} className={buttonClass("secondary")}>
              Approvals
            </Link>
          </div>
        </Card>

        <Card title="Upcoming Modules">
          <p className="text-sm leading-6 text-secondary">
            Academic structures, Admissions, Student Management, and Student Fee Management will
            appear here as subsequent milestones are delivered.
          </p>
        </Card>
      </div>
    </WorkspaceFrame>
  );
}

function PrincipalWorkspace({ membership }: { membership: Membership }) {
  const orgId = membership.organization_id;
  const schoolIds = Object.keys(membership.school_permissions).map(Number);
  const canViewSchools =
    membership.tenant_permissions.includes("school.view") ||
    Object.values(membership.school_permissions).some((codes) => codes.includes("school.view"));

  const orgResource = useResource(() => getOrganization(orgId), `dash-p-org-${orgId}`);
  const schoolsResource = useResource(
    () =>
      canViewSchools
        ? pageSchools(orgId, 10, 0)
        : Promise.resolve({ ok: true as const, data: { items: [], total: 0, limit: 10, offset: 0 } }),
    `dash-p-schools-${orgId}`,
  );

  const assignedSchools: School[] =
    schoolsResource.resource.state === "ready" ? schoolsResource.resource.data.items : [];
  const primarySchool =
    assignedSchools.find((s) => schoolIds.includes(s.id)) ?? assignedSchools[0] ?? null;

  const headingTitle = primarySchool?.display_name ?? membership.display_name;

  const navGroups: WorkspaceNavGroup[] = [
    {
      heading: "School Administration",
      items: [
        { label: "Overview", href: "/dashboard", current: true },
        ...(canViewSchools
          ? [{ label: "School & Campus", href: `/trusts/${orgId}/schools` }]
          : []),
        { label: "My Account", href: "/account" },
        { label: "Security & Sessions", href: "/account/security" },
      ],
    },
    {
      heading: "Upcoming Modules",
      items: [
        { label: "Academic Setup", statusLabel: "Planned" },
        { label: "Admissions", statusLabel: "Planned" },
        { label: "Student Records", statusLabel: "Planned" },
        { label: "Student Fees", statusLabel: "Planned" },
      ],
    },
  ];

  return (
    <WorkspaceFrame sidebarLabel="School navigation" groups={navGroups}>
      <PageHeader
        accent
        title={headingTitle}
        description="School Administration"
        badge={
          <StatusBadge
            status={primarySchool?.status ?? membership.organization_status}
          />
        }
      />

      <div className="grid gap-4 sm:grid-cols-2">
        <Card title="Active School Identity">
          {primarySchool ? (
            <dl className="space-y-2 text-sm">
              <div className="flex flex-wrap justify-between gap-2">
                <dt className="text-secondary">School name</dt>
                <dd className="font-medium text-heading">{primarySchool.display_name}</dd>
              </div>
              <div className="flex flex-wrap justify-between gap-2">
                <dt className="text-secondary">Legal name</dt>
                <dd>{primarySchool.legal_name}</dd>
              </div>
              <div className="flex flex-wrap justify-between gap-2">
                <dt className="text-secondary">School code</dt>
                <dd>{primarySchool.school_code}</dd>
              </div>
              {orgResource.resource.state === "ready" && (
                <div className="flex flex-wrap justify-between gap-2">
                  <dt className="text-secondary">Time zone</dt>
                  <dd>{orgResource.resource.data.timezone}</dd>
                </div>
              )}
              {membership.organization_type === "TRUST" && (
                <div className="flex flex-wrap justify-between gap-2">
                  <dt className="text-secondary">Parent Trust</dt>
                  <dd>{membership.display_name}</dd>
                </div>
              )}
            </dl>
          ) : (
            <ResourceView
              resource={orgResource.resource}
              onRetry={orgResource.retry}
              label="Loading school"
            >
              {(org) => (
                <dl className="space-y-2 text-sm">
                  <div className="flex flex-wrap justify-between gap-2">
                    <dt className="text-secondary">Institution</dt>
                    <dd className="font-medium text-heading">{org.display_name}</dd>
                  </div>
                  <div className="flex flex-wrap justify-between gap-2">
                    <dt className="text-secondary">Time zone</dt>
                    <dd>{org.timezone}</dd>
                  </div>
                </dl>
              )}
            </ResourceView>
          )}
        </Card>

        <Card title="School & Account Settings">
          <p className="text-sm leading-6 text-secondary">
            View assigned school and campus details, or manage your account security and active
            sessions.
          </p>
          <div className="mt-4 flex flex-wrap gap-2">
            {canViewSchools && (
              <Link href={`/trusts/${orgId}/schools`} className={buttonClass("primary")}>
                School & campus details
              </Link>
            )}
            <Link href="/account/security" className={buttonClass("secondary")}>
              Password & security
            </Link>
            <Link href="/account/contacts" className={buttonClass("secondary")}>
              Email & mobile
            </Link>
          </div>
        </Card>
      </div>

      <Card title="Upcoming Academic & Student Modules">
        <EmptyState title="School operations modules not yet enabled">
          Academic years, classes, admissions, student records, and fee management will appear here
          once School Foundation and Release 1 business modules are implemented.
        </EmptyState>
      </Card>
    </WorkspaceFrame>
  );
}
