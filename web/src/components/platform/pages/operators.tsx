"use client";

import { useEffect, useState, type FormEvent } from "react";

import { ConfirmDialog, useAction } from "@/components/api-states";
import type { ApiResult } from "@/lib/api/client";
import {
  PAGE_SIZE,
  acceptOperatorInvitation,
  activatePlatformOperator,
  getOperatorRecoveryStatus,
  getOperatorRoles,
  grantOperatorRole,
  issueOperatorInvitation,
  listOperatorInvitations,
  listPlatformOperators,
  listPlatformRoles,
  personName,
  resendOperatorInvitation,
  resetOperatorRecoverySessions,
  retryOperatorInvitationDelivery,
  revokeOperatorInvitation,
  revokeOperatorRole,
  suspendPlatformOperator,
  type OperatorInvitation,
  type PlatformOperator,
} from "@/lib/api/platform";
import { readLinkToken, scrubLinkToken } from "@/lib/link-token";
import { formatDate } from "@/lib/format";
import { PLATFORM_OWNER, useSession } from "@/lib/session";
import { useResource } from "@/lib/use-resource";

import {
  Badge,
  Callout,
  DataTable,
  FailureCallout,
  Field,
  Loading,
  Metrics,
  NotAvailable,
  PageHeading,
  Pager,
  Panel,
  Tabs,
  buttonProps,
  notPermitted,
} from "../ui";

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
  NO_ROLES: { label: "No active roles", tone: "grey" },
  INACTIVE: { label: "Inactive", tone: "grey" },
};

export function PlatformOperators() {
  const { status } = useSession();
  const owner = status.state === "ready" && status.me.platform_roles.includes(PLATFORM_OWNER);
  const selfId = status.state === "ready" ? status.me.user.id : null;
  const [offset, setOffset] = useState(0);
  const [selectedUserId, setSelectedUserId] = useState<number | null>(null);
  const { resource, reload, retry } = useResource(
    () => (owner ? listPlatformOperators({ limit: PAGE_SIZE, offset }) : notPermitted()),
    `operators:${owner}:${offset}`,
  );
  if (status.state !== "ready") return null;
  const directory = resource.state === "ready" ? resource.data : null;
  const selectedOp =
    directory?.items.find((o) => o.user_id === selectedUserId) ?? null;

  return (
    <>
      <PageHeading
        title="Platform Operators"
        back={{ href: "/platform", label: "Back to Overview" }}
        description="Authorized AMANEX personnel, invitations, delegated roles and recovery readiness."
      />
      <Metrics
        items={[
          { label: "Total Operators", icon: "operators", tone: "teal", value: directory?.total ?? null },
          { label: "Active", icon: "check", tone: "green", value: directory?.active ?? null },
          { label: "Pending", icon: "clock", tone: "orange", value: directory?.pending ?? null },
        ]}
      />
      {!owner ? (
        <Panel title="Operator Directory" icon="filter" testId="operator-directory">
          <NotAvailable>
            Platform operator administration is visible to the Platform Owner only.
          </NotAvailable>
        </Panel>
      ) : (
        <Tabs
          label="Platform operator management"
          tabs={[
            { key: "directory", label: "Operators" },
            { key: "invitations", label: "Invitations" },
            { key: "roles", label: "Role Catalogue" },
          ]}
        >
          {(tab) =>
            tab === "directory" ? (
              <>
                <Panel title="Operator Directory" icon="filter" testId="operator-directory">
                  {resource.state === "loading" && <Loading label="Loading operators" />}
                  {resource.state === "failed" && (
                    <FailureCallout failure={resource.failure} onRetry={retry} />
                  )}
                  {directory && (
                    <>
                      <DataTable
                        columns={["Operator", "Active Roles", "Status", "Manage"]}
                        empty="No platform operators."
                      >
                        {directory.items.map((operator) => (
                          <OperatorRow
                            key={operator.user_id}
                            operator={operator}
                            self={operator.user_id === selfId}
                            selected={operator.user_id === selectedUserId}
                            onSelect={() => setSelectedUserId(operator.user_id)}
                          />
                        ))}
                      </DataTable>
                      <Pager
                        total={directory.total}
                        pageSize={PAGE_SIZE}
                        offset={offset}
                        onMove={setOffset}
                      />
                    </>
                  )}
                </Panel>
                {selectedOp && (
                  <OperatorDetailPanel
                    key={selectedOp.user_id}
                    operator={selectedOp}
                    onChanged={() => {
                      reload();
                    }}
                  />
                )}
              </>
            ) : tab === "invitations" ? (
              <OperatorInvitationsTab />
            ) : (
              <RoleCatalogueTab held={status.me.platform_roles} />
            )
          }
        </Tabs>
      )}
    </>
  );
}

function OperatorRow({
  operator,
  self,
  selected,
  onSelect,
}: {
  operator: PlatformOperator;
  self: boolean;
  selected: boolean;
  onSelect: () => void;
}) {
  const name = personName(operator.first_name, operator.last_name);
  const state = ACTIVATION[operator.activation_state] ?? {
    label: operator.activation_state,
    tone: "grey" as const,
  };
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
      <td>
        <button
          type="button"
          onClick={onSelect}
          data-testid={`manage-operator-${operator.user_id}`}
          {...buttonProps(selected ? "primary" : "secondary")}
        >
          {selected ? "Managing" : "Manage"}
        </button>
      </td>
    </tr>
  );
}

function OperatorDetailPanel({
  operator,
  onChanged,
}: {
  operator: PlatformOperator;
  onChanged: () => void;
}) {
  const [reason, setReason] = useState("");
  const [roleCode, setRoleCode] = useState(PLATFORM_ROLES[1][0]);
  const [pendingAction, setPendingAction] = useState<null | {
    kind: "activate" | "suspend" | "grant" | "revoke" | "recovery_reset";
    userId: number;
    targetRole: string;
    reason: string;
  }>(null);
  const [notice, setNotice] = useState<string>();
  const [error, setError] = useState<string>();

  const rolesRes = useResource(
    () => getOperatorRoles(operator.user_id),
    `operator-roles:${operator.user_id}:${operator.roles.join(",")}:${operator.operator_status}`,
  );
  const recRes = useResource(
    () => getOperatorRecoveryStatus(operator.user_id),
    `operator-rec:${operator.user_id}:${operator.operator_status}`,
  );

  const rolesData = rolesRes.resource.state === "ready" ? rolesRes.resource.data : null;
  const recData = recRes.resource.state === "ready" ? recRes.resource.data : null;
  const isOpActive = operator.operator_status === "ACTIVE";
  const name = personName(operator.first_name, operator.last_name) ?? operator.username ?? `User #${operator.user_id}`;

  function startAction(
    kind: "activate" | "suspend" | "grant" | "revoke" | "recovery_reset",
    targetRole = "",
  ) {
    const clean = reason.trim();
    if (!clean) {
      setError("Enter a clear reason for this audited action.");
      return;
    }
    setError(undefined);
    setNotice(undefined);
    setPendingAction({
      kind,
      userId: operator.user_id,
      targetRole: kind === "grant" ? roleCode : targetRole,
      reason: clean,
    });
  }

  function runConfirmedAction(): Promise<ApiResult<unknown>> {
    if (!pendingAction) return notPermitted();
    const { kind, userId, targetRole, reason: clean } = pendingAction;
    if (kind === "activate") return activatePlatformOperator(userId, { reason: clean });
    if (kind === "suspend") return suspendPlatformOperator(userId, { reason: clean });
    if (kind === "grant") return grantOperatorRole(userId, { role_code: targetRole, reason: clean });
    if (kind === "revoke") return revokeOperatorRole(userId, { role_code: targetRole, reason: clean });
    return resetOperatorRecoverySessions(userId, { reason: clean });
  }

  return (
    <Panel title={`Manage Operator: ${name}`} icon="operators" testId="operator-manage-panel">
      {notice && <Callout tone="success">{notice}</Callout>}
      {error && <Callout tone="error">{error}</Callout>}

      <Field label="Audit reason (required for lifecycle, role, or recovery actions)">
        {(props) => (
          <input
            {...props}
            type="text"
            value={reason}
            maxLength={240}
            onChange={(e) => setReason(e.target.value)}
            placeholder="Reason recorded in platform audit history"
            data-testid="operator-action-reason"
          />
        )}
      </Field>

      <div className="pa-actions" style={{ marginTop: "0.75rem" }}>
        {isOpActive ? (
          <button
            type="button"
            onClick={() => startAction("suspend")}
            data-testid="operator-suspend-btn"
            {...buttonProps("danger")}
          >
            Suspend Operator
          </button>
        ) : (
          <button
            type="button"
            onClick={() => startAction("activate")}
            data-testid="operator-activate-btn"
            {...buttonProps("primary")}
          >
            Activate Operator
          </button>
        )}
        <button
          type="button"
          onClick={() => startAction("recovery_reset")}
          data-testid="operator-recovery-reset-btn"
          {...buttonProps("secondary")}
        >
          Reset Active Sessions (Recovery)
        </button>
      </div>

      <hr style={{ margin: "1rem 0" }} />

      <div>
        <strong>Assigned Roles</strong>
        {rolesData ? (
          <div style={{ marginTop: "0.5rem" }}>
            {rolesData.active_roles.length === 0 ? (
              <p className="pa-muted">No active roles assigned.</p>
            ) : (
              <ul className="pa-settings-list">
                {rolesData.active_roles.map((code) => (
                  <li key={code}>
                    <span>
                      <strong>{roleLabel(code)}</strong>
                      <small>{code}</small>
                    </span>
                    <button
                      type="button"
                      onClick={() => startAction("revoke", code)}
                      data-testid={`revoke-role-${code}`}
                      {...buttonProps("secondary")}
                    >
                      Revoke
                    </button>
                  </li>
                ))}
              </ul>
            )}
            <div className="pa-toolbar" style={{ marginTop: "0.75rem" }}>
              <label>
                <span className="sr-only">Role to grant</span>
                <select
                  value={roleCode}
                  onChange={(e) => setRoleCode(e.target.value)}
                  data-testid="grant-role-select"
                >
                  {PLATFORM_ROLES.map(([code, label]) => (
                    <option key={code} value={code}>
                      {label}
                    </option>
                  ))}
                </select>
              </label>
              <button
                type="button"
                onClick={() => startAction("grant", roleCode)}
                data-testid="grant-role-btn"
                {...buttonProps("primary")}
              >
                Grant Role
              </button>
            </div>
          </div>
        ) : (
          <Loading label="Loading role assignments" />
        )}
      </div>

      <hr style={{ margin: "1rem 0" }} />

      <div data-testid="operator-recovery-status">
        <strong>Recovery Readiness (PLAT-030)</strong>
        {recData ? (
          <dl className="pa-data-grid" style={{ marginTop: "0.5rem" }}>
            <div>
              <dt>Self-service recovery eligible</dt>
              <dd>{recData.self_service_recovery_eligible ? "Yes" : "No"}</dd>
            </div>
            <div>
              <dt>Verified email</dt>
              <dd>{recData.has_verified_email ? "Verified" : "Unverified"}</dd>
            </div>
            <div>
              <dt>Active sessions</dt>
              <dd>{recData.active_session_count}</dd>
            </div>
            <div>
              <dt>Password credential</dt>
              <dd>{recData.has_password_credential ? "Configured" : "Not set"}</dd>
            </div>
          </dl>
        ) : (
          <Loading label="Loading recovery readiness" />
        )}
        <p className="pa-muted pa-tiny">
          Administrators never set or distribute operator passwords. Operators recover credentials
          through verified self-service recovery.
        </p>
      </div>

      {pendingAction && (
        <ConfirmDialog
          title={
            pendingAction.kind === "activate"
              ? `Activate ${name}?`
              : pendingAction.kind === "suspend"
                ? `Suspend ${name}?`
                : pendingAction.kind === "grant"
                  ? `Grant ${roleLabel(pendingAction.targetRole)} to ${name}?`
                  : pendingAction.kind === "revoke"
                    ? `Revoke ${roleLabel(pendingAction.targetRole)} from ${name}?`
                    : `Reset active sessions for ${name}?`
          }
          confirmLabel="Confirm"
          danger={pendingAction.kind === "suspend" || pendingAction.kind === "revoke"}
          forbidden="This operation requires Platform Owner authority."
          action={runConfirmedAction}
          onDone={() => {
            setPendingAction(null);
            setReason("");
            setNotice("Operator record updated and audited.");
            rolesRes.reload();
            recRes.reload();
            onChanged();
          }}
          onClose={() => setPendingAction(null)}
        >
          <p>Reason: {pendingAction.reason}</p>
        </ConfirmDialog>
      )}
    </Panel>
  );
}

function OperatorInvitationsTab() {
  const [email, setEmail] = useState("");
  const [selectedRoles, setSelectedRoles] = useState<string[]>([PLATFORM_ROLES[1][0]]);
  const [statusFilter, setStatusFilter] = useState("");
  const [offset, setOffset] = useState(0);
  const [notice, setNotice] = useState<string>();
  const [error, setError] = useState<string>();
  const [revokeTarget, setRevokeTarget] = useState<OperatorInvitation | null>(null);
  const [revokeReason, setRevokeReason] = useState("");
  const { pending, failure, run } = useAction();

  const { resource, retry } = useResource(
    () =>
      listOperatorInvitations({
        status: statusFilter || undefined,
        offset,
      }),
    `op-invitations:${statusFilter}:${offset}`,
  );
  const data = resource.state === "ready" ? resource.data : null;

  function toggleRole(code: string) {
    setSelectedRoles((prev) =>
      prev.includes(code) ? prev.filter((r) => r !== code) : [...prev, code],
    );
  }

  async function onIssue(e: FormEvent) {
    e.preventDefault();
    setError(undefined);
    setNotice(undefined);
    if (!email.trim() || selectedRoles.length === 0) {
      setError("Enter a recipient email and select at least one role.");
      return;
    }
    const res = await run(() =>
      issueOperatorInvitation({ email: email.trim(), roles: selectedRoles }),
    );
    if (!res) return;
    if (res.ok) {
      setEmail("");
      setNotice("Platform Operator invitation issued (valid for 48 hours).");
      retry();
    } else {
      setError(res.message);
    }
  }

  async function onResend(id: number) {
    setError(undefined);
    setNotice(undefined);
    const res = await run(() => resendOperatorInvitation(id));
    if (!res) return;
    if (res.ok) {
      if (res.data.delivery_status === "FAILED") {
        setError(`Replacement invitation recorded, but delivery failed: ${res.data.last_delivery_error ?? "provider error"}`);
      } else {
        setNotice("Invitation resent; previous token invalidated and dispatched to delivery provider.");
      }
      retry();
    } else {
      setError(res.message);
    }
  }

  async function onRetryDelivery(id: number) {
    setError(undefined);
    setNotice(undefined);
    const res = await run(() => retryOperatorInvitationDelivery(id));
    if (!res) return;
    if (res.ok) {
      if (res.data.delivery_status === "FAILED") {
        setError(`Delivery retry failed: ${res.data.last_delivery_error ?? "provider error"}`);
      } else {
        setNotice("Invitation token rotated and dispatched to delivery provider.");
      }
      retry();
    } else {
      setError(res.message);
    }
  }

  return (
    <>
      <Panel title="Invite Platform Operator" icon="mail" testId="operator-invite-panel">
        {notice && <Callout tone="success">{notice}</Callout>}
        {error && <Callout tone="error">{error}</Callout>}
        {failure && !error && <FailureCallout failure={failure} />}
        <form onSubmit={onIssue} className="pa-form">
          <Field label="Recipient email (must not hold a tenant membership)">
            {(props) => (
              <input
                {...props}
                type="email"
                required
                value={email}
                onChange={(e) => setEmail(e.target.value)}
                placeholder="operator@amanex.example"
                data-testid="invite-operator-email"
              />
            )}
          </Field>
          <div style={{ margin: "0.75rem 0" }}>
            <strong>Assigned Roles</strong>
            <div className="pa-role-chips" style={{ marginTop: "0.4rem" }}>
              {PLATFORM_ROLES.map(([code, label]) => (
                <label key={code} style={{ display: "inline-flex", gap: "0.35rem", alignItems: "center" }}>
                  <input
                    type="checkbox"
                    checked={selectedRoles.includes(code)}
                    onChange={() => toggleRole(code)}
                    data-testid={`invite-role-${code}`}
                  />
                  <span>{label}</span>
                </label>
              ))}
            </div>
          </div>
          <button
            type="submit"
            disabled={pending}
            data-testid="invite-operator-submit"
            {...buttonProps("primary")}
          >
            {pending ? "Issuing..." : "Send Operator Invitation"}
          </button>
        </form>
      </Panel>

      <Panel title="Operator Invitation History" icon="clock" testId="operator-invitations-list">
        <div className="pa-toolbar" style={{ marginBottom: "0.75rem" }}>
          <label>
            <span className="sr-only">Filter invitations</span>
            <select
              value={statusFilter}
              onChange={(e) => {
                setStatusFilter(e.target.value);
                setOffset(0);
              }}
            >
              <option value="">All statuses</option>
              <option value="PENDING">Pending</option>
              <option value="ACCEPTED">Accepted</option>
              <option value="EXPIRED">Expired</option>
              <option value="REVOKED">Revoked</option>
            </select>
          </label>
        </div>
        {resource.state === "loading" && <Loading label="Loading invitations" />}
        {resource.state === "failed" && <FailureCallout failure={resource.failure} onRetry={retry} />}
        {data && (
          <>
            <DataTable
              columns={["Recipient", "Roles", "Issued", "Expires", "Status", "Delivery", "Actions"]}
              empty="No platform operator invitations."
            >
              {data.items.map((inv) => (
                <tr key={inv.id} data-testid="operator-invitation-row">
                  <td>{inv.recipient_masked}</td>
                  <td>{inv.roles.map(roleLabel).join(", ")}</td>
                  <td>{formatDate(inv.created_at)}</td>
                  <td>{formatDate(inv.expires_at)}</td>
                  <td>
                    <Badge
                      tone={
                        inv.status === "ACCEPTED"
                          ? "green"
                          : inv.status === "PENDING"
                            ? "orange"
                            : "grey"
                      }
                    >
                      {inv.status}
                    </Badge>
                  </td>
                  <td>
                    <Badge
                      tone={
                        inv.delivery_status === "DISPATCHED"
                          ? "green"
                          : inv.delivery_status === "FAILED"
                            ? "orange"
                            : "grey"
                      }
                    >
                      {inv.delivery_status === "DISPATCHED"
                        ? "Dispatched to provider"
                        : inv.delivery_status === "FAILED"
                          ? "Delivery failed"
                          : inv.delivery_status === "DISPATCHING"
                            ? "Dispatching"
                            : "Unknown (historical)"}
                    </Badge>
                    {inv.last_delivery_error && (
                      <small className="pa-muted">{inv.last_delivery_error}</small>
                    )}
                  </td>
                  <td>
                    {inv.status === "PENDING" && (
                      <div className="pa-actions">
                        {(inv.delivery_status === "FAILED" || inv.delivery_status === "DISPATCHING") && (
                          <button
                            type="button"
                            disabled={pending}
                            onClick={() => void onRetryDelivery(inv.id)}
                            data-testid={`retry-delivery-${inv.id}`}
                            {...buttonProps("primary")}
                          >
                            Retry Delivery
                          </button>
                        )}
                        <button
                          type="button"
                          disabled={pending}
                          onClick={() => void onResend(inv.id)}
                          data-testid={`resend-invitation-${inv.id}`}
                          {...buttonProps("secondary")}
                        >
                          Resend
                        </button>
                        <button
                          type="button"
                          disabled={pending}
                          onClick={() => {
                            setRevokeTarget(inv);
                            setRevokeReason("");
                          }}
                          data-testid={`revoke-invitation-${inv.id}`}
                          {...buttonProps("danger")}
                        >
                          Revoke
                        </button>
                      </div>
                    )}
                  </td>
                </tr>
              ))}
            </DataTable>
            <Pager total={data.total} pageSize={PAGE_SIZE} offset={offset} onMove={setOffset} />
          </>
        )}
      </Panel>

      {revokeTarget && (
        <ConfirmDialog
          title={`Revoke invitation for ${revokeTarget.recipient_masked}?`}
          confirmLabel="Revoke Invitation"
          danger
          forbidden="Revoking invitations requires Platform Owner authority."
          action={(): Promise<ApiResult<unknown>> =>
            revokeOperatorInvitation(revokeTarget.id, {
              reason: revokeReason.trim() || "Revoked by Platform Owner",
            })
          }
          onDone={() => {
            setRevokeTarget(null);
            setRevokeReason("");
            setNotice("Invitation revoked.");
            retry();
          }}
          onClose={() => setRevokeTarget(null)}
        >
          <Field label="Revocation reason">
            {(props) => (
              <input
                {...props}
                type="text"
                value={revokeReason}
                onChange={(e) => setRevokeReason(e.target.value)}
                placeholder="Reason for revocation"
              />
            )}
          </Field>
        </ConfirmDialog>
      )}
    </>
  );
}

function RoleCatalogueTab({ held }: { held: string[] }) {
  const { resource, retry } = useResource(() => listPlatformRoles(), "platform-roles-catalogue");
  const items = resource.state === "ready" ? resource.data.items : null;

  return (
    <Panel title="Fixed Platform Role Catalogue" icon="support" testId="platform-role-catalogue">
      {resource.state === "loading" && <Loading label="Loading role catalogue" />}
      {resource.state === "failed" && <FailureCallout failure={resource.failure} onRetry={retry} />}
      {items && (
        <DataTable columns={["Role", "Code", "Description", "Held"]} empty="No roles.">
          {items.map((r) => (
            <tr key={r.role_code}>
              <td>
                <strong>{r.label}</strong>
              </td>
              <td>{r.role_code}</td>
              <td>{r.description}</td>
              <td>{held.includes(r.role_code) ? <Badge tone="blue">You</Badge> : "—"}</td>
            </tr>
          ))}
        </DataTable>
      )}
      <p className="pa-muted pa-tiny">
        The Platform role catalogue is fixed. The backend refuses any lifecycle or role change that
        would leave the platform without an active, verified Platform Owner.
      </p>
    </Panel>
  );
}

export function AcceptOperatorInvitation() {
  // From the emailed link when there is one; it leaves the address bar at once.
  const [token, setToken] = useState(() =>
    typeof window === "undefined" ? "" : (readLinkToken() ?? ""),
  );
  useEffect(() => {
    scrubLinkToken();
  }, []);
  const [notice, setNotice] = useState<string>();
  const [error, setError] = useState<string>();
  const { pending, run } = useAction();

  async function onSubmit(e: FormEvent) {
    e.preventDefault();
    setError(undefined);
    setNotice(undefined);
    const res = await run(() => acceptOperatorInvitation({ token: token.trim() }));
    if (!res) return;
    if (res.ok) {
      setToken("");
      setNotice(
        `Invitation accepted. Assigned roles: ${res.data.roles.map(roleLabel).join(", ")}.`,
      );
    } else {
      setError(res.message);
    }
  }

  return (
    <>
      <PageHeading
        title="Accept Platform Operator Invitation"
        back={{ href: "/platform", label: "Back to Platform" }}
        description="Bind an issued single-use invitation token to your verified signed-in account."
      />
      <Panel title="Invitation Acceptance" icon="mail" testId="accept-operator-invitation">
        {notice && <Callout tone="success">{notice}</Callout>}
        {error && <Callout tone="error">{error}</Callout>}
        <form onSubmit={onSubmit} className="pa-form">
          <Field label="Invitation token">
            {(props) => (
              <input
                {...props}
                type="text"
                required
                value={token}
                onChange={(e) => setToken(e.target.value)}
                placeholder="Paste single-use invitation token"
                data-testid="accept-invitation-token"
              />
            )}
          </Field>
          <button
            type="submit"
            disabled={pending}
            data-testid="accept-invitation-submit"
            {...buttonProps("primary")}
          >
            {pending ? "Accepting..." : "Accept Invitation"}
          </button>
        </form>
      </Panel>
    </>
  );
}
