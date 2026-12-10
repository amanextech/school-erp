"use client";

import Link from "next/link";
import { useRef, useState } from "react";

import { ActionError, ResourceView, useAction } from "@/components/api-states";
import {
  Button,
  DataTable,
  EmptyState,
  FormDialog,
  FormField,
  Input,
  Notice,
  Pagination,
  Section,
  Select,
  StatusBadge,
  Textarea,
  linkClass,
} from "@/design-system";
import {
  createApproval,
  listApprovalTypes,
  pageApprovals,
  type ApprovalRequest,
  type ApprovalStatus,
  type ApprovalType,
  type ScopeType,
} from "@/lib/api/organizations";
import { formatDateTime } from "@/lib/format";
import { newKey } from "@/lib/organization";
import { useAccess } from "@/lib/session";
import { useResource } from "@/lib/use-resource";

import { useTrust } from "./trust-shell";

const LIMIT = 25;
const STATUSES: ApprovalStatus[] = ["PENDING", "APPROVED", "REJECTED", "CANCELLED", "EXPIRED"];

export const approvalLabel = (value: string) =>
  value.toLowerCase().replaceAll("_", " ").replace(/^./, (c) => c.toUpperCase());

/** The approval inbox. Types come from the server: none are assumed here. */
export function Approvals() {
  const { trust } = useTrust();
  const { can } = useAccess(trust.id);
  const [status, setStatus] = useState<ApprovalStatus | "">("");
  const [offset, setOffset] = useState(0);
  const [creating, setCreating] = useState(false);
  const [made, setMade] = useState(false);

  const types = useResource(() => listApprovalTypes(trust.id), `approval-types-${trust.id}`);
  const list = useResource(
    () => pageApprovals(trust.id, { status, limit: LIMIT, offset }),
    `approvals-${trust.id}-${status}-${offset}`,
  );
  const usable = (types.resource.state === "ready" ? types.resource.data.items : []).filter(
    // Types limited to one school are offered once a school-level request form exists.
    (type) => type.scopes.includes("TENANT") && can(type.create_permission),
  );

  return (
    <div className="space-y-4">
      {made && <Notice tone="success">The approval request was sent.</Notice>}
      <Section
        title="Approval requests"
        description="Requests that need someone with the right authority to approve them."
        actions={
          usable.length > 0 ? (
            <Button variant="primary" onClick={() => setCreating(true)}>
              New request
            </Button>
          ) : undefined
        }
      >
        <div className="max-w-xs">
          <FormField label="Show">
            {(props) => (
              <Select
                {...props}
                value={status}
                onChange={(event) => {
                  setStatus(event.target.value as ApprovalStatus | "");
                  setOffset(0);
                }}
              >
                <option value="">All requests</option>
                {STATUSES.map((value) => (
                  <option key={value} value={value}>
                    {approvalLabel(value)}
                  </option>
                ))}
              </Select>
            )}
          </FormField>
        </div>
        <ResourceView resource={list.resource} onRetry={list.retry} label="Loading approval requests">
          {(page) =>
            page.items.length === 0 ? (
              <EmptyState title={status ? "No requests with this status" : "No approval requests"}>
                {types.resource.state === "ready" && types.resource.data.total === 0
                  ? "No kinds of approval have been set up for this organization yet, so nothing can be requested. Requests will appear here once approval types are introduced."
                  : "Requests you made, and requests waiting for your decision, appear here."}
              </EmptyState>
            ) : (
              <div className="space-y-3">
                <DataTable
                  label="Approval requests"
                  rows={page.items}
                  rowKey={(row) => row.id}
                  columns={[
                    {
                      header: "Request",
                      cell: (row: ApprovalRequest) => (
                        <>
                          <Link href={`/trusts/${trust.id}/approvals/${row.id}`} className={linkClass}>
                            {approvalLabel(row.request_type)}
                          </Link>
                          <span className="block text-xs text-secondary">
                            {approvalLabel(row.requested_action)} · {approvalLabel(row.target_kind)}
                          </span>
                        </>
                      ),
                    },
                    { header: "Status", cell: (row) => <StatusBadge status={row.status} /> },
                    {
                      header: "Needed by",
                      cell: (row) => (row.expires_at ? formatDateTime(row.expires_at) : "No deadline"),
                      nowrap: true,
                    },
                    { header: "Requested", cell: (row) => formatDateTime(row.created_at), nowrap: true },
                  ]}
                />
                <Pagination offset={offset} limit={LIMIT} total={page.total} onChange={setOffset} />
              </div>
            )
          }
        </ResourceView>
      </Section>
      {creating && (
        <NewRequest
          types={usable}
          onClose={() => setCreating(false)}
          onDone={() => {
            setCreating(false);
            setMade(true);
            list.retry();
          }}
        />
      )}
    </div>
  );
}

function NewRequest({
  types,
  onClose,
  onDone,
}: {
  types: ApprovalType[];
  onClose: () => void;
  onDone: () => void;
}) {
  const { trust } = useTrust();
  const [typeName, setTypeName] = useState(types[0].request_type);
  const type = types.find((item) => item.request_type === typeName) ?? types[0];
  const [target, setTarget] = useState(type.target_kinds[0]);
  const [action, setAction] = useState(type.actions[0]);
  const [targetId, setTargetId] = useState("");
  const [reason, setReason] = useState("");
  const [error, setError] = useState<string>();
  const { pending, failure, run } = useAction();
  const attempt = useRef<{ key: string; details: string } | null>(null);

  function chooseType(name: string) {
    const next = types.find((item) => item.request_type === name) ?? types[0];
    setTypeName(name);
    setTarget(next.target_kinds[0]);
    setAction(next.actions[0]);
  }

  async function submit() {
    if (!reason.trim()) return setError("Say why this is needed.");
    setError(undefined);
    const scope: ScopeType = type.scopes.includes("TENANT") ? "TENANT" : "SCHOOL";
    const body = {
      request_type: type.request_type,
      target_kind: target,
      target_id: targetId ? Number(targetId) : null,
      requested_action: action,
      reason: reason.trim(),
      scope_type: scope,
      school_id: null,
    };
    const details = JSON.stringify(body);
    if (attempt.current?.details !== details) attempt.current = { key: newKey(), details };
    const { key } = attempt.current;
    const result = await run(() => createApproval(trust.id, body, key));
    if (result?.ok) onDone();
  }

  return (
    <FormDialog title="New approval request" submitLabel="Send request" pending={pending} onSubmit={() => void submit()} onClose={onClose}>
      <FormField label="Kind of request" hint={type.description}>
        {(props) => (
          <Select {...props} value={typeName} onChange={(e) => chooseType(e.target.value)}>
            {types.map((item) => (
              <option key={item.request_type} value={item.request_type}>
                {approvalLabel(item.request_type)}
              </option>
            ))}
          </Select>
        )}
      </FormField>
      <FormField label="About">
        {(props) => (
          <Select {...props} value={target} onChange={(e) => setTarget(e.target.value)}>
            {type.target_kinds.map((kind) => (
              <option key={kind} value={kind}>{approvalLabel(kind)}</option>
            ))}
          </Select>
        )}
      </FormField>
      <FormField label="Requested change">
        {(props) => (
          <Select {...props} value={action} onChange={(e) => setAction(e.target.value)}>
            {type.actions.map((value) => (
              <option key={value} value={value}>{approvalLabel(value)}</option>
            ))}
          </Select>
        )}
      </FormField>
      <FormField label="Record number" optional>
        {(props) => <Input {...props} inputMode="numeric" value={targetId} onChange={(e) => setTargetId(e.target.value.replace(/\D/g, ""))} />}
      </FormField>
      <FormField label="Reason" error={error}>
        {(props) => <Textarea {...props} rows={3} maxLength={500} value={reason} onChange={(e) => setReason(e.target.value)} />}
      </FormField>
      <p className="text-xs text-secondary">
        The person who can approve this is decided by the system, not chosen here.
      </p>
      <ActionError failure={failure} forbidden="You do not have permission to make this request." />
    </FormDialog>
  );
}
