"use client";

import Link from "next/link";

import { auditCategoryLabel, getPlatformMetrics, listAuditEvents } from "@/lib/api/platform";
import { formatDateTime } from "@/lib/format";
import { PLATFORM_OWNER, useSession } from "@/lib/session";
import { useResource } from "@/lib/use-resource";

import { ActivationPending } from "../gate";
import { Icon, type IconName, type IconTone } from "../icons";
import { displayName } from "../shell";
import { Badge, DataTable, FailureCallout, Loading, Metrics, PageHeading, Panel, buttonProps, notPermitted } from "../ui";

const QUICK_ACTIONS: { href: string; label: string; icon: IconName; tone: IconTone }[] = [
  { href: "/platform/organizations/new", label: "Register Trust", icon: "organizations", tone: "purple" },
  { href: "/platform/schools/new", label: "Onboard School", icon: "schools", tone: "blue" },
  { href: "/platform/operators", label: "Manage Operators", icon: "operators", tone: "teal" },
  { href: "/platform/legal", label: "Legal Documents", icon: "legal", tone: "brown" },
];

/** Page 1 — Platform Overview (/platform). Rendered inside PlatformEntry. */
export function PlatformOverview() {
  const { status } = useSession();
  if (status.state !== "ready") return null;
  const me = status.me;
  if (me.platform_activation_pending) return <ActivationPending />;
  return <OverviewBody name={displayName(me)} owner={me.platform_roles.includes(PLATFORM_OWNER)} auditor={me.platform_roles.some((r) => r === PLATFORM_OWNER || r === "PLATFORM_SECURITY")} />;
}

/**
 * GROUP-C-PLATFORM-OPERATIONS-001: the four cards come from GET /platform/metrics (Platform
 * Owner) and recent activity from GET /platform/audit-events (Owner or Security). A number the
 * signed-in operator may not read stays "—"; nothing is estimated.
 */
function OverviewBody({ name, owner, auditor }: { name: string | null; owner: boolean; auditor: boolean }) {
  const metrics = useResource(
    () => (owner ? getPlatformMetrics() : notPermitted()),
    `metrics:${owner}`,
  ).resource;
  const recent = useResource(
    () => (auditor ? listAuditEvents({ limit: 5 }) : notPermitted()),
    `recent:${auditor}`,
  );
  const m = metrics.state === "ready" ? metrics.data : null;

  return (
    <>
      <PageHeading
        title="Platform Overview"
        description={`${name ? `Welcome back, ${name} · ` : ""}Monitor and manage your VEENAKSHARA platform.`}
      />
      <Metrics
        items={[
          { label: "Registered Trusts", icon: "organizations", tone: "purple", value: m?.registered_trusts ?? null, note: m && m.standalone_school_organizations ? `${m.standalone_school_organizations} standalone school organization(s) also registered` : undefined },
          { label: "Registered Schools", icon: "schools", tone: "blue", value: m?.registered_schools ?? null },
          { label: "Active Operators", icon: "operators", tone: "teal", value: m?.active_operators ?? null },
          {
            label: "Pending Actions",
            icon: "clock",
            tone: "orange",
            value: m?.pending_actions ?? null,
            note: m ? `${m.pending_onboarding} onboarding · ${m.pending_operator_activation} operator activation` : undefined,
          },
        ]}
      />
      <Panel title="Quick Actions" icon="pulse">
        <div className="pa-action-grid">
          {QUICK_ACTIONS.map((action) => (
            <Link key={action.href} href={action.href} className="pa-action-tile">
              <Icon name={action.icon} tone={action.tone} size={25} />
              <strong>{action.label}</strong>
              <Icon name="arrow" size={16} className="pa-action-arrow" />
            </Link>
          ))}
        </div>
      </Panel>
      <Panel
        title="Recent Platform Activity"
        icon="history"
        action={
          <Link href="/platform/audit" {...buttonProps("link")}>
            View all
          </Link>
        }
      >
        {recent.resource.state === "loading" && <Loading label="Loading recent activity" />}
        {recent.resource.state === "failed" && recent.resource.failure.kind !== "forbidden" && (
          <FailureCallout failure={recent.resource.failure} onRetry={recent.retry} />
        )}
        <DataTable
          columns={["Timestamp", "Action", "Status"]}
          empty={
            recent.resource.state === "failed" && recent.resource.failure.kind === "forbidden"
              ? "Platform activity is visible to the Platform Owner and Security roles."
              : "No activity to show."
          }
        >
          {recent.resource.state === "ready"
            ? recent.resource.data.items.map((event) => (
                <tr key={event.id} data-testid="recent-activity-row">
                  <td>{formatDateTime(event.occurred_at)}</td>
                  <td>
                    <strong>{event.action_code}</strong>
                    <small>{auditCategoryLabel(event.category)}</small>
                  </td>
                  <td>
                    <Badge tone={event.outcome === "SUCCESS" ? "green" : "red"}>{event.outcome === "SUCCESS" ? "Success" : event.outcome}</Badge>
                  </td>
                </tr>
              ))
            : []}
        </DataTable>
      </Panel>
    </>
  );
}
