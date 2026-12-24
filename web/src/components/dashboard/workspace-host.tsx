"use client";

import { usePathname } from "next/navigation";
import { createContext, Suspense, useContext, useState, type ReactNode } from "react";

import { AppShellFrame, SessionGate } from "@/components/app-shell";
import { LegalStatusBanner } from "@/components/legal/legal-status-banner";
import { WorkspaceShell } from "@/components/platform/shell";
import { Loading } from "@/components/platform/ui";
import { pageSchools } from "@/lib/api/organizations";
import { WorkspacePicker } from "@/components/workspace/picker";
import { useSession } from "@/lib/session";
import { useWorkspace } from "@/lib/workspace";
import { scopeMembership, useActiveWorkspaceInfo } from "@/lib/workspace-scope";
import { useResource } from "@/lib/use-resource";

import { buildSchoolNav, resolveActiveSchoolMembership, resolveSchoolId } from "./school-nav";
import { useCapabilities } from "@/lib/capabilities";

import { buildTrusteeNav, holdsRecovery, resolveActiveTrustMembership } from "./trustee-nav";

interface WorkspaceShellContextValue {
  inside: boolean;
  selectedOrgId: number | null;
  setSelectedOrgId: (id: number | null) => void;
  school?: { organizationId: number; id?: number };
}

const WorkspaceShellContext = createContext<WorkspaceShellContextValue>({
  inside: false,
  selectedOrgId: null,
  setSelectedOrgId: () => {},
});

export function useInsideWorkspaceShell(): WorkspaceShellContextValue {
  return useContext(WorkspaceShellContext);
}

/**
 * The key of the page content: it changes, and the page is rebuilt from nothing, when the
 * person or the workspace changes or is withdrawn. Entering the first workspace is not a
 * change: a page already on screen belongs to the same person and keeps what they typed.
 */
function useContentKey(userId: number | null, epoch: number | null): string {
  const [held, setHeld] = useState({ userId, epoch, entered: epoch !== null, generation: 0 });
  if (held.userId !== userId || held.epoch !== epoch) {
    const firstEntry = held.userId === userId && !held.entered && epoch !== null;
    setHeld({
      userId,
      epoch,
      entered: epoch !== null || (held.userId === userId && held.entered),
      generation: firstEntry ? held.generation : held.generation + 1,
    });
  }
  return `${userId}-${held.generation}`;
}

/**
 * Persistent, role-aware shell for all institutional routes (/dashboard, /trusts/*, /account/*).
 * Keeps the Trustee WorkspaceShell mounted across all 12 Trustee sections so the sidebar,
 * header, identity, footer, and session never unmount or flash during navigation.
 */
export function WorkspaceHost({ children }: { children: ReactNode }) {
  const { assisted } = useCapabilities();
  const pathname = usePathname();
  const { status } = useSession();
  const [chosenOrgId, setSelectedOrgId] = useState<number | null>(null);
  const workspace = useWorkspace();
  const activeInfo = useActiveWorkspaceInfo();
  // Inside a workspace the shell follows the workspace the server issued, not a local guess.
  const selectedOrgId = activeInfo?.organizationId ?? chosenOrgId;

  const isDashboard = pathname === "/dashboard";
  const contentKey = useContentKey(
    status.state === "ready" ? status.me.user.id : null,
    activeInfo?.epoch ?? null,
  );

  const sessionMe = status.state === "ready" ? status.me : null;
  const me = sessionMe && {
    ...sessionMe,
    memberships: sessionMe.memberships.map((m) => scopeMembership(m, activeInfo)),
  };
  const trustMembership =
    me && !me.is_platform_operator
      ? resolveActiveTrustMembership(me.memberships, pathname, selectedOrgId)
      : null;
  const schoolMembership =
    me && !me.is_platform_operator && !trustMembership
      ? resolveActiveSchoolMembership(me.memberships, pathname, selectedOrgId)
      : null;
  const standaloneOrg = schoolMembership?.organization_type === "STANDALONE_SCHOOL" &&
    schoolMembership.tenant_permissions.includes("school.view") &&
    Object.keys(schoolMembership.school_permissions).length === 0
    ? schoolMembership.organization_id
    : undefined;
  const standalone = useResource(
    () => standaloneOrg === undefined
      ? Promise.resolve({ ok: false as const, kind: "forbidden" as const, message: "No standalone school." })
      : pageSchools(standaloneOrg, 2, 0),
    `standalone-workspace-${standaloneOrg ?? "none"}`,
  );
  const standaloneId = standalone.resource.state === "ready" && standalone.resource.data.total === 1
    ? standalone.resource.data.items[0]?.id
    : undefined;
  const requestedSchool = /^\/trusts\/\d+\/schools\/(\d+)(?:\/|$)/.exec(pathname);
  const schoolId = schoolMembership
    ? resolveSchoolId(schoolMembership, pathname) ??
      (standaloneOrg !== undefined && (!requestedSchool || Number(requestedSchool[1]) === standaloneId)
        ? standaloneId
        : undefined)
    : undefined;

  if (status.state === "signed_out" || status.state === "unavailable") {
    return isDashboard ? (
      <>{children}</>
    ) : (
      <AppShellFrame>
        <SessionGate>{children}</SessionGate>
      </AppShellFrame>
    );
  }

  // Loading state: keep WorkspaceShell rendered on /trusts/* and /account/* so the
  // layout never flashes from the legacy AppShell to WorkspaceShell. The page itself is not
  // mounted until the person is known: it would be rebuilt then, losing anything typed.
  if (status.state === "loading") {
    if (isDashboard) {
      return <>{children}</>;
    }
    return (
      <WorkspaceShellContext.Provider value={{ inside: true, selectedOrgId, setSelectedOrgId }}>
        <WorkspaceShell
          subtitle="Institutional Administration"
          topNav={[]}
          sideSections={[]}
          sidebarLabel="Workspace navigation"
          testId="workspace-loading-shell"
        >
          <Loading label="Checking your sign-in" />
        </WorkspaceShell>
      </WorkspaceShellContext.Provider>
    );
  }

  // An institutional person must have a workspace before any institutional screen is drawn:
  // wait while it is found, or ask them to choose when the server lists more than one.
  const wsStatus = workspace.status;
  const hasActiveMembership = !!me?.memberships.some((m) => m.membership_status === "ACTIVE");
  const waitingForWorkspace =
    wsStatus.state === "idle" ||
    wsStatus.state === "loading" ||
    wsStatus.state === "choose" ||
    wsStatus.state === "failed" ||
    (wsStatus.state === "empty" && hasActiveMembership);
  const isWorkspaceRoute = isDashboard || /^\/trusts\/\d+(?:\/|$)/.test(pathname);
  if (me && !me.is_platform_operator && isWorkspaceRoute && waitingForWorkspace) {
    return (
      <WorkspaceShellContext.Provider value={{ inside: true, selectedOrgId, setSelectedOrgId }}>
        <WorkspaceShell
          subtitle="Institutional Administration"
          topNav={[]}
          sideSections={[]}
          sidebarLabel="Workspace navigation"
          testId="workspace-choice-shell"
        >
          <WorkspacePicker />
        </WorkspaceShell>
      </WorkspaceShellContext.Provider>
    );
  }

  // Trustee Administration: one persistent WorkspaceShell across /dashboard, /trusts/*, /account/*
  if (me && trustMembership) {
    const { topNav, sideSections } = buildTrusteeNav({
      orgId: trustMembership.organization_id,
      permissions: trustMembership.tenant_permissions,
      pathname,
      recovery: assisted && holdsRecovery(trustMembership),
    });

    return (
      <WorkspaceShellContext.Provider value={{ inside: true, selectedOrgId, setSelectedOrgId }}>
        <WorkspaceShell
          subtitle="Trust Administration"
          topNav={topNav}
          sideSections={sideSections}
          sidebarLabel="Trust navigation"
          testId="trustee-shell"
        >
          <div key={contentKey}>
            <LegalStatusBanner />
            <Suspense fallback={<Loading label="Loading" />}>{children}</Suspense>
          </div>
        </WorkspaceShell>
      </WorkspaceShellContext.Provider>
    );
  }

  // School Administration: one persistent WorkspaceShell across /dashboard, /trusts/*, /account/*
  if (me && schoolMembership) {
    const { topNav, sideSections } = buildSchoolNav({
      orgId: schoolMembership.organization_id,
      membership: schoolMembership,
      pathname,
      schoolId,
      assisted,
    });

    return (
      <WorkspaceShellContext.Provider value={{
        inside: true,
        selectedOrgId,
        setSelectedOrgId,
        school: { organizationId: schoolMembership.organization_id, id: schoolId },
      }}>
        <WorkspaceShell
          subtitle="School Administration"
          topNav={topNav}
          sideSections={sideSections}
          sidebarLabel="School navigation"
          testId="school-shell"
        >
          <div key={contentKey}>
            <LegalStatusBanner />
            <Suspense fallback={<Loading label="Loading" />}>{children}</Suspense>
          </div>
        </WorkspaceShell>
      </WorkspaceShellContext.Provider>
    );
  }

  // Platform Operator / unassigned user: preserve existing behavior unchanged.
  if (isDashboard) {
    return <>{children}</>;
  }

  return (
    <AppShellFrame>
      <div key={contentKey}>
        <LegalStatusBanner />
        <Suspense fallback={<Loading label="Loading" />}>{children}</Suspense>
      </div>
    </AppShellFrame>
  );
}
