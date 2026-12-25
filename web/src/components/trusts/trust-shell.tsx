"use client";

import { useParams, usePathname, useRouter } from "next/navigation";
import { createContext, useContext, type ReactNode } from "react";

import { ResourceView } from "@/components/api-states";
import { resolveActiveSchoolMembership, resolveSchoolId } from "@/components/dashboard/school-nav";
import { useInsideWorkspaceShell } from "@/components/dashboard/workspace-host";
import { PageHeading } from "@/components/platform/ui";
import { BackLink, FormField, Notice, PageHeader, Select, StatusBadge, Tabs } from "@/design-system";
import { getOrganization, getSchool, type Organization } from "@/lib/api/organizations";
import { useCapabilities } from "@/lib/capabilities";
import { typeLabel } from "@/lib/organization";
import { useAccess } from "@/lib/session";
import { useResource } from "@/lib/use-resource";

type TrustContext = {
  trust: Organization;
  reload: () => Promise<void>;
  selectedSchool?: { id: number; name: string; reload: () => Promise<void> };
};

const Context = createContext<TrustContext | null>(null);

export function useTrust(): TrustContext {
  const value = useContext(Context);
  if (!value) throw new Error("useTrust needs a TrustShell.");
  return value;
}

export const TrustProvider = Context.Provider;

export function useSchoolScope(organizationId: number) {
  const { membership } = useAccess(organizationId);
  const pathname = usePathname();
  const { school } = useInsideWorkspaceShell();
  const schoolMembership = resolveActiveSchoolMembership(
    membership ? [membership] : [], pathname, organizationId,
  );
  return {
    isSchoolWorkspace: !!schoolMembership,
    schoolId: school?.organizationId === organizationId
      ? school.id
      : schoolMembership ? resolveSchoolId(schoolMembership, pathname) : undefined,
  };
}

/** Each section with the permissions needed to read it. */
// The last flag marks a section that a school-level role can open (records are limited to
// that role's schools by the server).
const TABS: [path: string, label: string, needs: string[], anySchool?: boolean][] = [
  ["", "Profile", []],
  ["/legal-entity", "Legal entity", ["trust_legal.view"]],
  ["/branding", "Branding", ["trust_branding.view"]],
  ["/campuses", "Campuses", ["campus.view"]],
  ["/governance-register", "Governance register", ["trust_governance.view"]],
  ["/documents", "Documents", ["trust_document.view"]],
  ["/document-requirements", "School requirements", ["document_requirement.manage"]],
  ["/templates", "Templates", ["trust_template.view"]],
  ["/administrators", "Super Admins", ["role.view", "membership.view"]],
  ["/staff", "Staff", ["membership.view"]],
  ["/roles", "Roles", ["role.view"]],
  ["/assignments", "Role assignments", ["role.view"]],
  ["/schools", "Schools", ["school.view"], true],
  ["/support", "Support access", ["support_grant.view"]],
  ["/privacy-requests", "Privacy requests", ["privacy_request.view"]],
  ["/approvals", "Approvals", []],
  ["/recovery-cases", "Account recovery", ["account_recovery.manage"], true],
];

/** Name, status and tabs for one Trust. Nothing shows until the server allows it. */
/** Its own component so the capability lookup only happens for a Trust that loaded. */
function TrustTabs({ base, pathname, tabs }: { base: string; pathname: string; tabs: typeof TABS }) {
  const { assisted } = useCapabilities();
  return (
    <Tabs
      label="Trust sections"
      items={tabs
        .filter(([path]) => path !== "/recovery-cases" || assisted)
        .map(([path, label]) => ({
          href: `${base}${path}`,
          label,
          current: path ? pathname.startsWith(`${base}${path}`) : pathname === base,
        }))}
    />
  );
}

export function TrustShell({ children }: { children: ReactNode }) {
  const { trustId } = useParams<{ trustId: string }>();
  const pathname = usePathname();
  const id = Number(trustId);
  const { can, canSomewhere, me, membership } = useAccess(id);
  const { isSchoolWorkspace, schoolId } = useSchoolScope(id);
  const canViewOrg = can("organization.view");
  const canViewAnySchool = canSomewhere("school.view");
  const { resource, reload, retry } = useResource(async () => {
    if (!Number.isSafeInteger(id) || id < 1) {
      return { ok: false, kind: "not_found", message: "This Trust address is not valid." };
    }
    if (
      membership &&
      membership.membership_status === "ACTIVE" &&
      !canViewOrg &&
      // A teacher's School workspace may carry no role permission at all (RBAC-014-R2).
      (canViewAnySchool || isSchoolWorkspace)
    ) {
      return {
        ok: true as const,
        data: {
          id: membership.organization_id,
          organization_type: membership.organization_type,
          onboarding_status: "COMPLETE" as const,
          legal_name: membership.display_name,
          display_name: membership.display_name,
          timezone: "Asia/Kolkata",
          contact_email: null,
          contact_phone: null,
          contact_address: null,
          status: membership.organization_status === "INACTIVE" ? ("INACTIVE" as const) : ("ACTIVE" as const),
          created_at: "",
          updated_at: "",
          row_version: 0,
        },
      };
    }
    return getOrganization(id);
  }, `trust-${trustId}-${canViewOrg}-${canViewAnySchool}-${isSchoolWorkspace}-${membership?.membership_status ?? "none"}`);
  const school = useResource(
    () => schoolId && can("school.view", schoolId)
      ? getSchool(id, schoolId)
      : Promise.resolve({ ok: false as const, kind: "forbidden" as const, message: "No school selected." }),
    `workspace-school-${id}-${schoolId ?? "none"}-${can("school.view", schoolId)}`,
  );
  const selectedSchool = school.resource.state === "ready"
    ? { id: school.resource.data.id, name: school.resource.data.display_name, reload: school.reload }
    : undefined;
  const { inside: insideTrusteeShell } = useInsideWorkspaceShell();
  const router = useRouter();
  const base = `/trusts/${trustId}`;
  // Only memberships that work: a revoked membership or inactive organization is not a choice.
  const choices = (me?.memberships ?? []).filter(
    (item) => item.membership_status === "ACTIVE" && item.organization_status === "ACTIVE",
  );
  const section = TABS.map(([path]) => path).find((path) => path && pathname.startsWith(`${base}${path}`)) ?? "";

  return (
    <div className="space-y-5">
      {!insideTrusteeShell && (
        <nav aria-label="Breadcrumb">
          <BackLink href="/trusts">All organizations</BackLink>
        </nav>
      )}
      {choices.length > 1 && (
        <div className="max-w-sm">
          <FormField label="Switch organization">
            {(props) => (
              <Select
                {...props}
                value={choices.some((item) => item.organization_id === id) ? String(id) : ""}
                onChange={(event) => router.push(`/trusts/${event.target.value}${section}`)}
              >
                {!choices.some((item) => item.organization_id === id) && (
                  <option value="" disabled>
                    Choose an organization
                  </option>
                )}
                {choices.map((item) => (
                  <option key={item.organization_id} value={item.organization_id}>
                    {item.display_name} ({typeLabel(item.organization_type)})
                  </option>
                ))}
              </Select>
            )}
          </FormField>
        </div>
      )}
      <ResourceView resource={resource} onRetry={retry} label="Loading Trust">
        {(trust) => (
          <Context.Provider key={trust.id} value={{ trust, reload, selectedSchool }}>
            {isSchoolWorkspace ? (
              <PageHeading
                title={selectedSchool?.name ?? "School Administration"}
                description={`Parent Trust: ${trust.display_name}`}
              />
            ) : insideTrusteeShell ? (
              <PageHeading
                title={trust.display_name}
                description={typeLabel(trust.organization_type)}
                action={<StatusBadge status={trust.status} />}
              />
            ) : (
              <PageHeader
                title={trust.display_name}
                description={typeLabel(trust.organization_type)}
                badge={<StatusBadge status={trust.status} />}
              />
            )}
            {trust.onboarding_status === "PENDING" && (
              <Notice tone="warning">
                Onboarding of this school has not finished, so it cannot be used yet. A platform
                owner can finish it by submitting the same details again.
              </Notice>
            )}
            {trust.status === "INACTIVE" && trust.onboarding_status !== "PENDING" && (
              <Notice tone="warning">
                This organization is inactive. Records can be read, but most changes are refused
                until it is activated again.
              </Notice>
            )}
            {!insideTrusteeShell && (
              <TrustTabs
                base={base}
                pathname={pathname}
                tabs={TABS.filter(([, , needs, anySchool]) =>
                  needs.every((code) => (anySchool ? canSomewhere(code) : can(code))),
                )}
              />
            )}
            {children}
          </Context.Provider>
        )}
      </ResourceView>
    </div>
  );
}
