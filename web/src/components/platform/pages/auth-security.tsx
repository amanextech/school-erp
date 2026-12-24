"use client";

/**
 * Authentication monitoring (AUTH-028) and Platform assisted-recovery cases (AUTH-034),
 * shown as tabs of Emergency Governance. Read and decision rights are the server's.
 */

import { useState, type FormEvent } from "react";

import { ConfirmDialog, useAction } from "@/components/api-states";
import { Button, Input } from "@/design-system";
import { listMaintenanceRuns, listSecurityAlerts } from "@/lib/api/platform";
import {
  approvePlatformAssistedCase,
  cancelPlatformAssistedCase,
  getPlatformAssistedCase,
  listPlatformAssistedCases,
  type RecoveryCaseView,
} from "@/lib/api/recovery-cases";
import { formatDateTime as when } from "@/lib/format";
import { useResource } from "@/lib/use-resource";

import {
  Badge,
  Callout,
  DataTable,
  FailureCallout,
  Field,
  Loading,
  Panel,
} from "../ui";

export function SecurityAlertsPanel() {
  const { resource, retry } = useResource(listSecurityAlerts, "security-alerts");
  return (
    <Panel title="Authentication Alerts" icon="warning" testId="security-alerts">
      {resource.state === "loading" && <Loading label="Loading alerts" />}
      {resource.state === "failed" && <FailureCallout failure={resource.failure} onRetry={retry} />}
      {resource.state === "ready" && (
        <DataTable columns={["Alert", "Count", "Threshold", "Window", "User", "Last seen"]} empty="No alerts.">
          {resource.data.items.map((item) => (
            <tr key={`${item.alert}-${item.user_id}-${item.first_at}`}>
              <td><strong>{item.alert}</strong></td>
              <td>{item.count}</td>
              <td>{item.threshold}</td>
              <td>{item.window_minutes} min</td>
              <td>{item.user_id === null ? "—" : `#${item.user_id}`}</td>
              <td>{when(item.last_at)}</td>
            </tr>
          ))}
        </DataTable>
      )}
    </Panel>
  );
}

export function MaintenancePanel() {
  const { resource, retry } = useResource(() => listMaintenanceRuns(), "authentication-maintenance");
  return (
    <Panel title="Authentication Maintenance Runs" icon="clock" testId="maintenance-runs">
      {resource.state === "loading" && <Loading label="Loading maintenance runs" />}
      {resource.state === "failed" && <FailureCallout failure={resource.failure} onRetry={retry} />}
      {resource.state === "ready" && (
        <DataTable columns={["Ran At", "Outcome", "Detail"]} empty="No maintenance run has been recorded.">
          {resource.data.items.map((item) => (
            <tr key={item.ran_at}>
              <td>{when(item.ran_at)}</td>
              <td><Badge tone={item.outcome === "SUCCESS" ? "green" : "red"}>{item.outcome}</Badge></td>
              <td>{item.detail}</td>
            </tr>
          ))}
        </DataTable>
      )}
    </Panel>
  );
}

export function AssistedCasesPanel() {
  const list = useResource(listPlatformAssistedCases, "platform-assisted-cases");
  const [open, setOpen] = useState<string | null>(null);
  const [message, setMessage] = useState("");

  return (
    <Panel title="Assisted Account Recovery" icon="support" testId="assisted-cases">
      {message && <Callout tone="success">{message}</Callout>}
      {list.resource.state === "loading" && <Loading label="Loading recovery cases" />}
      {list.resource.state === "failed" && <FailureCallout failure={list.resource.failure} onRetry={list.retry} />}
      {list.resource.state === "ready" && (
        <DataTable columns={["Case", "Organization", "Status", "Expires", "Action"]} empty="No open cases.">
          {list.resource.data.items.map((item) => (
            <tr key={item.case_number}>
              <td><strong>{item.case_number}</strong></td>
              <td>{item.organization_name ?? `Org #${item.organization_id}`}</td>
              <td>{item.status}</td>
              <td>{when(item.expires_at)}</td>
              <td>
                <Button variant="subtle" onClick={() => setOpen(item.case_number)}>
                  Open
                </Button>
              </td>
            </tr>
          ))}
        </DataTable>
      )}
      {open && (
        <AssistedCase
          key={open}
          caseNumber={open}
          onChanged={(note) => {
            setMessage(note);
            setOpen(null);
            void list.reload();
          }}
        />
      )}
    </Panel>
  );
}

function AssistedCase({ caseNumber, onChanged }: { caseNumber: string; onChanged: (note: string) => void }) {
  const { resource, retry } = useResource(
    () => getPlatformAssistedCase(caseNumber),
    `platform-assisted-${caseNumber}`,
  );
  if (resource.state === "loading") return <Loading label="Loading case" />;
  if (resource.state === "failed") return <FailureCallout failure={resource.failure} onRetry={retry} />;
  return <AssistedDecision item={resource.data} onChanged={onChanged} />;
}

function AssistedDecision({ item, onChanged }: { item: RecoveryCaseView; onChanged: (note: string) => void }) {
  const [member, setMember] = useState("");
  const [cancelling, setCancelling] = useState(false);
  const { pending, failure, run } = useAction();

  async function approve(event: FormEvent) {
    event.preventDefault();
    const result = await run(() => approvePlatformAssistedCase(item.case_number, Number(member)));
    if (result?.ok) onChanged(`${item.case_number} approved.`);
  }

  return (
    <div data-testid="assisted-case-detail">
      <p>
        <strong>{item.case_number}</strong> · {[item.first_name, item.last_name].filter(Boolean).join(" ") || "—"} ·
        membership record {item.membership_id} · identity check: {item.identity_method ?? "not yet"} ·
        reference: {item.evidence_reference ?? "—"}
      </p>
      {item.status === "VERIFIED" && (
        <form onSubmit={approve} className="pa-filters">
          <Field label="Membership record number you confirmed">
            {(props) => (
              <Input {...props} type="number" min={1} required value={member} onChange={(e) => setMember(e.target.value)} />
            )}
          </Field>
          <Button type="submit" variant="primary" disabled={pending}>
            {pending ? "Approving…" : "Approve recovery"}
          </Button>
        </form>
      )}
      {failure && (
        <Callout tone="error">
          {failure.message}
          {failure.correlationId ? ` Reference: ${failure.correlationId}` : ""}
        </Callout>
      )}
      {item.status !== "APPROVED" ? null : <p className="pa-muted">Approved: waiting for the person to set a password.</p>}
      <Button variant="danger" onClick={() => setCancelling(true)}>
        Cancel case
      </Button>
      {cancelling && (
        <ConfirmDialog
          title={`Cancel ${item.case_number}?`}
          confirmLabel="Cancel case"
          danger
          action={() => cancelPlatformAssistedCase(item.case_number)}
          onClose={() => setCancelling(false)}
          onDone={() => onChanged(`${item.case_number} was cancelled.`)}
        >
          <p>Use this for a suspicious or mistaken request. It can never be completed afterwards.</p>
        </ConfirmDialog>
      )}
    </div>
  );
}
