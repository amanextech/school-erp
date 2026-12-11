"use client";

import { listPlatformOperators, personName, type PlatformOperator } from "@/lib/api/platform";
import { PLATFORM_OWNER, useSession } from "@/lib/session";
import { useResource } from "@/lib/use-resource";

import { Badge, DataTable, FailureCallout, Loading, Metrics, NotAvailable, PageHeading, Panel, notPermitted } from "../ui";

/** The delegable platform roles (backend app/platform), with their readable names. */
export const PLATFORM_ROLES: [code: string, label: string][] = [
  ["PLATFORM_OWNER", "Platform Owner"],
  ["PLATFORM_SUPPORT", "Support"],
  ["PLATFORM_SECURITY", "Security"],
  ["PLATFORM_LEGAL_EDITOR", "Legal Editor"],
  ["PLATFORM_LEGAL_PUBLISHER", "Legal Publisher"],
  ["PLATFORM_PRIVACY", "Privacy"],
];

const roleLabel = (code: string) => PLATFORM_ROLES.find(([c]) => c === code)?.[1] ?? code;

const ACTIVATION: Record<string, { label: string; tone: "green" | "orange" | "grey" }> = {
  ACTIVE: { label: "Active", tone: "green" },
  PENDING_CREDENTIALS: { label: "Awaiting credentials", tone: "orange" },
  PENDING_EMAIL: { label: "Awaiting email verification", tone: "orange" },
  INACTIVE: { label: "Inactive", tone: "grey" },
};

/**
 * Page 8 — Platform Operators (GROUP-C-PLATFORM-OPERATIONS-001). The directory comes from
 * GET /platform/operators (Platform Owner): stored profile names, username, active roles and
 * activation state; never an email, password, hash or token.
 *
 * Operators are added, given roles and activated with the administrative CLI, which holds
 * the only database identity allowed to write platform operator records. There is no
 * in-application invitation workflow, so no invitation or role control is offered here.
 */
export function PlatformOperators() {
  const { status } = useSession();
  const owner = status.state === "ready" && status.me.platform_roles.includes(PLATFORM_OWNER);
  const selfId = status.state === "ready" ? status.me.user.id : null;
  const { resource, retry } = useResource(() => (owner ? listPlatformOperators() : notPermitted()), `operators:${owner}`);
  if (status.state !== "ready") return null;
  const directory = resource.state === "ready" ? resource.data : null;
  const held = status.me.platform_roles;

  return (
    <>
      <PageHeading
        title="Platform Operators"
        back={{ href: "/platform", label: "Back to Overview" }}
        description="Authorized AMANEX personnel and their delegated platform roles."
      />
      <Metrics
        items={[
          { label: "Total Operators", icon: "operators", tone: "teal", value: directory?.total ?? null },
          { label: "Active", icon: "check", tone: "green", value: directory?.active ?? null },
          { label: "Pending", icon: "clock", tone: "orange", value: directory?.pending ?? null },
        ]}
      />
      <Panel title="Operator Directory" icon="filter" testId="operator-directory">
        {!owner && <NotAvailable>The operator directory is visible to the Platform Owner only.</NotAvailable>}
        {owner && resource.state === "loading" && <Loading label="Loading operators" />}
        {owner && resource.state === "failed" && <FailureCallout failure={resource.failure} onRetry={retry} />}
        {directory && (
          <DataTable columns={["Operator", "Active Roles", "Status"]} empty="No platform operators.">
            {directory.items.map((operator) => (
              <OperatorRow key={operator.user_id} operator={operator} self={operator.user_id === selfId} />
            ))}
          </DataTable>
        )}
        <p className="pa-muted pa-tiny">
          Operators are provisioned, given roles and activated with the platform administration CLI;
          each change is audited. The operator completes activation by setting their own credentials
          and verifying their login email. No password is created or shown here.
        </p>
      </Panel>
      <Panel title="Delegated Roles & Safeguards" icon="support">
        <div className="pa-role-chips" aria-label="Platform roles">
          {PLATFORM_ROLES.map(([code, label]) => {
            const mine = held.includes(code);
            return (
              <span key={code} data-held={mine}>
                {label}
                {mine && <span className="sr-only"> (you hold this role)</span>}
              </span>
            );
          })}
        </div>
        <p className="pa-muted">
          The Platform Owner holds legal drafting and publishing authority; Legal Editor and Legal
          Publisher remain available for delegation. The backend refuses any change that would leave
          the platform without an active Platform Owner. Roles you hold are highlighted.
        </p>
      </Panel>
    </>
  );
}

function OperatorRow({ operator, self }: { operator: PlatformOperator; self: boolean }) {
  const name = personName(operator.first_name, operator.last_name);
  const state = ACTIVATION[operator.activation_state] ?? { label: operator.activation_state, tone: "grey" as const };
  return (
    <tr data-testid={self ? "operator-self-row" : "operator-row"}>
      <td>
        <strong>{name ?? "Display name not set"}</strong>
        <small>
          {operator.username ?? "No username yet"}
          {self && " · You"}
        </small>
      </td>
      <td>
        {operator.roles.map(roleLabel).join(", ") || "None"}{" "}
        {operator.is_owner && <Badge tone="blue">Owner</Badge>}
      </td>
      <td>
        <Badge tone={state.tone}>{state.label}</Badge>
      </td>
    </tr>
  );
}
