"use client";

import Link from "next/link";
import { useState } from "react";

import { Icon } from "@/components/platform/icons";
import { WorkspaceShell, displayName } from "@/components/platform/shell";
import { buildSchoolNav, resolveSchoolId } from "./school-nav";
import { useCapabilities } from "@/lib/capabilities";

import { buildTrusteeNav, holdsRecovery } from "./trustee-nav";
import { useInsideWorkspaceShell } from "./workspace-host";
import {
  Badge,
  DataTable,
  Loading,
  Metrics,
  PageHeading,
  Panel,
  buttonProps,
} from "@/components/platform/ui";
import { EmptyState, Notice, Select, buttonClass } from "@/design-system";
import type { Membership } from "@/lib/api/auth";
import {
  getOrganization,
  listMemberInvitations,
  listMembers,
  pageApprovals,
  pageSchools,
  type School,
} from "@/lib/api/organizations";
import { useAccess } from "@/lib/session";
import { useWorkspace } from "@/lib/workspace";
import { scopeMembership, useActiveWorkspaceInfo } from "@/lib/workspace-scope";
import { useResource } from "@/lib/use-resource";

/**
 * Institutional landing workspace (/dashboard).
 * Adapts to Trust-wide (Trustee / Super Admin) vs School-scoped (Principal / School Admin)
 * purely from server-verified `/auth/me` memberships and permissions.
 */
export function InstitutionalWorkspace() {
  const { me, isPlatformOperator } = useAccess();
  const workspaceInfo = useActiveWorkspaceInfo();
  const { status: workspaceStatus } = useWorkspace();
  // Inside a workspace, the dashboard shows only what the server reported for it.
  const activeMemberships = (me?.memberships ?? [])
    .filter((m) => m.membership_status === "ACTIVE")
    .map((m) => scopeMembership(m, workspaceInfo));
  const { inside: insideShell, selectedOrgId: hostOrgId, setSelectedOrgId: setHostOrgId } =
    useInsideWorkspaceShell();
  const [localOrgId, setLocalOrgId] = useState<number | null>(null);
  const selectedOrgId = workspaceInfo?.organizationId ?? (insideShell ? hostOrgId : localOrgId);
  const setSelectedOrgId = insideShell ? setHostOrgId : setLocalOrgId;

  if (!me) return null;

  if (isPlatformOperator) {
    const operatorBody = (
      <div className="mx-auto max-w-xl space-y-4 p-6">
        <Notice tone="info">
          Platform operators do not hold institutional dashboards. Use Platform Administration.
        </Notice>
        <Link href="/platform" className={buttonClass("primary")}>
          Open Platform Administration
        </Link>
      </div>
    );
    return insideShell ? (
      operatorBody
    ) : (
      <WorkspaceShell
        subtitle="VEENAKSHARA"
        brandHref="/platform"
        topNav={[
          { href: "/platform", label: "Platform Administration" },
          { href: "/platform/account", label: "My Account" },
        ]}
        sideSections={[
          {
            heading: "PLATFORM",
            items: [
              { href: "/platform", label: "Platform Administration", icon: "overview", tone: "orange" },
              { href: "/platform/account", label: "My Account", icon: "account", tone: "cyan" },
            ],
          },
        ]}
        sidebarLabel="Platform navigation"
        testId="operator-dashboard-shell"
      >
        {operatorBody}
      </WorkspaceShell>
    );
  }

  if (activeMemberships.length === 0) {
    const emptyBody = (
      <div className="mx-auto max-w-xl space-y-4 p-6">
        <PageHeading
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
    return insideShell ? (
      emptyBody
    ) : (
      <WorkspaceShell
        subtitle="VEENAKSHARA"
        brandHref="/dashboard"
        topNav={[
          { href: "/dashboard", label: "Dashboard" },
          { href: "/trusts", label: "Invitations" },
          { href: "/account", label: "My Account" },
        ]}
        sideSections={[
          {
            heading: "ACCOUNT",
            items: [
              { href: "/dashboard", label: "Dashboard", icon: "overview", tone: "orange" },
              { href: "/trusts", label: "Invitations & Orgs", icon: "organizations", tone: "purple" },
              { href: "/account", label: "My Account", icon: "account", tone: "cyan" },
            ],
          },
        ]}
        sidebarLabel="Account navigation"
        testId="empty-workspace-shell"
      >
        {emptyBody}
      </WorkspaceShell>
    );
  }

  const membership =
    activeMemberships.find((m) => m.organization_id === selectedOrgId) ?? activeMemberships[0];

  const isTrustWide =
    membership.organization_type === "TRUST" && membership.tenant_permissions.length > 0;

  const orgSelector =
    activeMemberships.length > 1 && workspaceStatus.state !== "ready" ? (
      <div className="flex items-center gap-2">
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
    ) : undefined;

  const userName = displayName(me);

  return isTrustWide ? (
    <TrusteeWorkspace
      membership={membership}
      userName={userName}
      orgSelector={orgSelector}
    />
  ) : (
    <PrincipalWorkspace
      membership={membership}
      userName={userName}
      orgSelector={orgSelector}
    />
  );
}

function TrusteeWorkspace({
  membership,
  userName,
  orgSelector,
}: {
  membership: Membership;
  userName: string | null;
  orgSelector?: React.ReactNode;
}) {
  const orgId = membership.organization_id;
  const { assisted } = useCapabilities();
  const perms = new Set(membership.tenant_permissions);
  const canViewSchools = perms.has("school.view");
  const canViewStaff = perms.has("membership.view");

  const orgResource = useResource(() => getOrganization(orgId), `dash-org-${orgId}`);
  const schoolsResource = useResource(
    () =>
      canViewSchools
        ? pageSchools(orgId, 10, 0)
        : Promise.resolve({ ok: false as const, kind: "forbidden" as const, message: "Not permitted" }),
    `dash-schools-${orgId}-${canViewSchools}`,
  );
  const membersResource = useResource(
    () =>
      canViewStaff
        ? listMembers(orgId)
        : Promise.resolve({ ok: false as const, kind: "forbidden" as const, message: "Not permitted" }),
    `dash-members-${orgId}-${canViewStaff}`,
  );
  const invitationsResource = useResource(
    () =>
      canViewStaff
        ? listMemberInvitations(orgId)
        : Promise.resolve({ ok: false as const, kind: "forbidden" as const, message: "Not permitted" }),
    `dash-invs-${orgId}-${canViewStaff}`,
  );
  const approvalsResource = useResource(
    () => pageApprovals(orgId, { status: "PENDING", limit: 1, offset: 0 }),
    `dash-approvals-${orgId}`,
  );

  const { topNav, sideSections } = buildTrusteeNav({
    orgId,
    permissions: membership.tenant_permissions,
    pathname: "/dashboard",
    recovery: assisted && holdsRecovery(membership),
  });

  const { inside: insideShell } = useInsideWorkspaceShell();

  const org = orgResource.resource.state === "ready" ? orgResource.resource.data : null;
  const schoolsPage = schoolsResource.resource.state === "ready" ? schoolsResource.resource.data : null;
  const activeMembers =
    membersResource.resource.state === "ready"
      ? membersResource.resource.data.filter((m) => m.membership_status === "ACTIVE").length
      : null;
  const pendingInvitations =
    invitationsResource.resource.state === "ready"
      ? invitationsResource.resource.data.filter((i) => i.status === "PENDING").length
      : null;
  const pendingApprovals =
    approvalsResource.resource.state === "ready" ? approvalsResource.resource.data.total : null;

  const content = (
    <>
      <PageHeading
        title="Trust Overview"
        description={`${userName ? `Welcome back, ${userName} · ` : ""}${org?.display_name ?? membership.display_name}`}
        action={orgSelector}
      />

      <Metrics
        items={[
          { label: "Schools", icon: "schools", tone: "blue", value: schoolsPage?.total ?? null },
          { label: "Active members", icon: "operators", tone: "teal", value: activeMembers },
          { label: "Pending invitations", icon: "clock", tone: "orange", value: pendingInvitations },
          { label: "Pending approvals", icon: "check", tone: "green", value: pendingApprovals },
        ]}
      />

      <Panel title="Quick Actions" icon="pulse">
        <div className="pa-action-grid">
          {canViewSchools && (
            <Link href={`/trusts/${orgId}/schools`} className="pa-action-tile">
              <Icon name="schools" tone="blue" size={25} />
              <strong>Manage Schools</strong>
              <Icon name="arrow" size={16} className="pa-action-arrow" />
            </Link>
          )}
          {canViewStaff && (
            <Link href={`/trusts/${orgId}/staff`} className="pa-action-tile">
              <Icon name="operators" tone="teal" size={25} />
              <strong>Staff &amp; Invitations</strong>
              <Icon name="arrow" size={16} className="pa-action-arrow" />
            </Link>
          )}
          <Link href={`/trusts/${orgId}/approvals`} className="pa-action-tile">
            <Icon name="check" tone="green" size={25} />
            <strong>Review Approvals</strong>
            <Icon name="arrow" size={16} className="pa-action-arrow" />
          </Link>
          <Link href={`/trusts/${orgId}`} className="pa-action-tile">
            <Icon name="organizations" tone="purple" size={25} />
            <strong>Trust Profile</strong>
            <Icon name="arrow" size={16} className="pa-action-arrow" />
          </Link>
        </div>
      </Panel>

      <Panel
        title="Schools"
        icon="schools"
        action={
          canViewSchools ? (
            <Link href={`/trusts/${orgId}/schools`} {...buttonProps("link")}>
              Manage schools
            </Link>
          ) : undefined
        }
      >
        {!canViewSchools ? (
          <p className="pa-muted">Your current role does not include school viewing permission.</p>
        ) : schoolsResource.resource.state === "loading" ? (
          <Loading label="Loading schools" />
        ) : (
          <DataTable
            columns={["School", "Code", "Status", "Action"]}
            empty="No schools added yet."
          >
            {(schoolsPage?.items ?? []).map((school) => (
              <tr key={school.id}>
                <td>{school.display_name}</td>
                <td>{school.school_code}</td>
                <td>
                  <Badge tone={school.status === "ACTIVE" ? "green" : "orange"}>
                    {school.status === "ACTIVE" ? "Active" : school.status}
                  </Badge>
                </td>
                <td>
                  <Link href={`/trusts/${orgId}/schools`} className="pa-text-link">
                    View Details
                  </Link>
                </td>
              </tr>
            ))}
          </DataTable>
        )}
      </Panel>

      <Panel title="Authorized Trust Scope" icon="support">
        <p>
          <strong>{org?.display_name ?? membership.display_name}</strong> · Trust Administration
        </p>
        <p className="pa-muted">
          Access is restricted to your assigned Trust and permitted school records.
        </p>
      </Panel>
    </>
  );

  if (insideShell) return content;

  return (
    <WorkspaceShell
      subtitle="Trust Administration"
      topNav={topNav}
      sideSections={sideSections}
      sidebarLabel="Trust navigation"
      testId="trustee-shell"
    >
      {content}
    </WorkspaceShell>
  );
}

function PrincipalWorkspace({
  membership,
  userName,
  orgSelector,
}: {
  membership: Membership;
  userName: string | null;
  orgSelector?: React.ReactNode;
}) {
  const { assisted } = useCapabilities();
  const orgId = membership.organization_id;
  const { inside: insideShell, school } = useInsideWorkspaceShell();
  const primarySchoolId = school?.organizationId === orgId ? school.id : resolveSchoolId(membership, "/dashboard");
  const hasPerm = (code: string) =>
    primarySchoolId !== undefined &&
    (membership.tenant_permissions.includes(code) ||
      membership.school_permissions[String(primarySchoolId)]?.includes(code));

  const canViewSchools = hasPerm("school.view");
  const canViewCampuses = hasPerm("campus.view");
  const canViewStaff = hasPerm("membership.view");

  const orgResource = useResource(() => getOrganization(orgId), `dash-p-org-${orgId}`);
  const schoolsResource = useResource(
    () =>
      canViewSchools
        ? pageSchools(orgId, 10, 0)
        : Promise.resolve({ ok: false as const, kind: "forbidden" as const, message: "Not permitted" }),
    `dash-p-schools-${orgId}-${canViewSchools}`,
  );
  const membersResource = useResource(
    () =>
      canViewStaff
        ? listMembers(orgId, primarySchoolId)
        : Promise.resolve({ ok: false as const, kind: "forbidden" as const, message: "Not permitted" }),
    `dash-p-members-${orgId}-${primarySchoolId}-${canViewStaff}`,
  );
  const invitationsResource = useResource(
    () =>
      canViewStaff
        ? listMemberInvitations(orgId, primarySchoolId)
        : Promise.resolve({ ok: false as const, kind: "forbidden" as const, message: "Not permitted" }),
    `dash-p-invs-${orgId}-${primarySchoolId}-${canViewStaff}`,
  );
  const approvalsResource = useResource(
    () => primarySchoolId === undefined
      ? Promise.resolve({ ok: false as const, kind: "forbidden" as const, message: "No school selected." })
      : pageApprovals(orgId, { status: "PENDING", schoolId: primarySchoolId, limit: 1, offset: 0 }),
    `dash-p-approvals-${orgId}-${primarySchoolId}`,
  );

  const assignedSchools: School[] =
    schoolsResource.resource.state === "ready" ? schoolsResource.resource.data.items : [];
  const primarySchool = assignedSchools.find((s) => s.id === primarySchoolId) ?? null;

  const { topNav, sideSections } = buildSchoolNav({
    orgId,
    membership,
    pathname: "/dashboard",
    schoolId: primarySchoolId,
    assisted,
  });

  const activeStaff =
    membersResource.resource.state === "ready"
      ? membersResource.resource.data.filter((m) => m.membership_status === "ACTIVE").length
      : null;
  const pendingInvitations =
    invitationsResource.resource.state === "ready"
      ? invitationsResource.resource.data.filter((i) => i.status === "PENDING").length
      : null;
  const pendingApprovals =
    approvalsResource.resource.state === "ready" ? approvalsResource.resource.data.total : null;

  const orgName =
    orgResource.resource.state === "ready"
      ? orgResource.resource.data.display_name
      : membership.display_name;

  const content = (
    <>
      <PageHeading
        title="School Overview"
        description={`${userName ? `Welcome back, ${userName} · ` : ""}${primarySchool?.display_name ?? orgName}`}
        action={orgSelector}
      />

      <Metrics
        items={[
          {
            label: "Assigned schools",
            icon: "schools",
            tone: "blue",
            value: schoolsResource.resource.state === "ready" ? schoolsResource.resource.data.total : null,
          },
          { label: "Active staff", icon: "operators", tone: "teal", value: activeStaff },
          { label: "Pending invitations", icon: "clock", tone: "orange", value: pendingInvitations },
          { label: "Pending approvals", icon: "check", tone: "green", value: pendingApprovals },
        ]}
      />

      <Panel title="Quick Actions" icon="pulse">
        <div className="pa-action-grid">
          {canViewSchools && (
            <Link href={`/trusts/${orgId}/schools/${primarySchoolId}`} className="pa-action-tile">
              <Icon name="schools" tone="blue" size={25} />
              <strong>School Profile</strong>
              <Icon name="arrow" size={16} className="pa-action-arrow" />
            </Link>
          )}
          {canViewCampuses && (
            <Link href={`/trusts/${orgId}/schools/${primarySchoolId}/campuses`} className="pa-action-tile">
              <Icon name="pin" tone="purple" size={25} />
              <strong>Campus Records</strong>
              <Icon name="arrow" size={16} className="pa-action-arrow" />
            </Link>
          )}
          <Link href={`/trusts/${orgId}/approvals`} className="pa-action-tile">
            <Icon name="check" tone="green" size={25} />
            <strong>Review Approvals</strong>
            <Icon name="arrow" size={16} className="pa-action-arrow" />
          </Link>
          <Link href="/account/privacy" className="pa-action-tile">
            <Icon name="audit" tone="indigo" size={25} />
            <strong>Privacy Preferences</strong>
            <Icon name="arrow" size={16} className="pa-action-arrow" />
          </Link>
        </div>
      </Panel>

      <Panel title="School Information" icon="schools">
        {!canViewSchools ? (
          <p className="pa-muted">Your current role does not include school viewing permission.</p>
        ) : schoolsResource.resource.state === "loading" ? (
          <Loading label="Loading school" />
        ) : (
          <DataTable
            columns={["School", "Code", "Status", "Action"]}
            empty="No assigned schools found."
          >
            {assignedSchools.map((school) => (
              <tr key={school.id}>
                <td>{school.display_name}</td>
                <td>{school.school_code}</td>
                <td>
                  <Badge tone={school.status === "ACTIVE" ? "green" : "orange"}>
                    {school.status === "ACTIVE" ? "Active" : school.status}
                  </Badge>
                </td>
                <td>
                  <Link href={`/trusts/${orgId}/schools/${school.id}`} className="pa-text-link">
                    View profile
                  </Link>
                </td>
              </tr>
            ))}
          </DataTable>
        )}
      </Panel>

      <Panel title="Authorized School Scope" icon="support">
        <p>
          <strong>{orgName}</strong> · {primarySchool?.display_name ?? "Assigned School"}
        </p>
        <p className="pa-muted">
          Access is restricted to the assigned school and permitted records. Trust-wide
          administration is not available here.
        </p>
      </Panel>
    </>
  );

  if (insideShell) return content;

  return (
    <WorkspaceShell
      subtitle="School Administration"
      topNav={topNav}
      sideSections={sideSections}
      sidebarLabel="School navigation"
      testId="school-shell"
    >
      {content}
    </WorkspaceShell>
  );
}
