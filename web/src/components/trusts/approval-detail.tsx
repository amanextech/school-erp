"use client";

import { useParams } from "next/navigation";
import { useState } from "react";

import { ActionError, ResourceView, useAction } from "@/components/api-states";
import {
  BackLink,
  Button,
  DataTable,
  DetailList,
  FormDialog,
  FormField,
  Notice,
  PageHeader,
  Section,
  StatusBadge,
  Textarea,
} from "@/design-system";
import { decideApproval, getApproval } from "@/lib/api/organizations";
import { formatDate, formatDateTime } from "@/lib/format";
import { useAccess } from "@/lib/session";
import { useResource } from "@/lib/use-resource";

import { approvalLabel } from "./approvals";
import { useSchoolScope, useTrust } from "./trust-shell";

type Choice = "approve" | "reject" | "cancel";
const COPY: Record<Choice, { title: string; button: string; danger?: boolean }> = {
  approve: { title: "Approve this request", button: "Approve" },
  reject: { title: "Reject this request", button: "Reject", danger: true },
  cancel: { title: "Cancel your request", button: "Cancel request", danger: true },
};

export function ApprovalDetail() {
  const { trust } = useTrust();
  const { requestId } = useParams<{ requestId: string }>();
  const id = Number(requestId);
  const { me, can } = useAccess(trust.id);
  const { schoolId } = useSchoolScope(trust.id);
  const { resource, reload, retry } = useResource(
    async () =>
      Number.isSafeInteger(id) && id > 0
        ? getApproval(trust.id, id, schoolId)
        : { ok: false as const, kind: "not_found" as const, message: "This request address is not valid." },
    `approval-${trust.id}-${schoolId ?? "trust"}-${requestId}`,
  );
  const [choice, setChoice] = useState<Choice | null>(null);
  const [done, setDone] = useState<string | null>(null);

  return (
    <div className="space-y-4">
      <BackLink href={`/trusts/${trust.id}/approvals`}>All approval requests</BackLink>
      <ResourceView resource={resource} onRetry={retry} label="Loading approval request">
        {({ request, history }) => {
          const open = request.status === "PENDING";
          const mine = me?.user.id === request.requested_by_user_id;
          const mayDecide = open && !mine && can(request.required_permission, request.school_id);
          return (
            <>
              <PageHeader
                title={approvalLabel(request.request_type)}
                description={`${approvalLabel(request.requested_action)} · ${approvalLabel(request.target_kind)}`}
                badge={<StatusBadge status={request.status} />}
                actions={
                  open ? (
                    <>
                      {mayDecide && (
                        <>
                          <Button variant="primary" onClick={() => setChoice("approve")}>Approve</Button>
                          <Button onClick={() => setChoice("reject")}>Reject</Button>
                        </>
                      )}
                      {mine && <Button onClick={() => setChoice("cancel")}>Cancel request</Button>}
                    </>
                  ) : undefined
                }
              />
              {done && <Notice tone="success">{done}</Notice>}
              {request.status === "EXPIRED" && (
                <Notice tone="warning">
                  This request passed its deadline without a decision. It can no longer be
                  approved or rejected. A new request can be made.
                </Notice>
              )}
              {open && mine && !mayDecide && (
                <Notice>You made this request, so someone else must decide it.</Notice>
              )}
              <DetailList
                items={[
                  ["Reason", request.reason],
                  ["Needs approval from", `Someone holding “${request.required_permission}”`],
                  ["Requested", formatDateTime(request.created_at)],
                  ["Deadline", request.expires_at ? formatDateTime(request.expires_at) : "None"],
                  ["Decided", request.decided_at ? formatDateTime(request.decided_at) : "—"],
                  ["Decision note", request.decision_remarks ?? "—"],
                  ["Carried out", request.executed_at ? formatDateTime(request.executed_at) : "Not yet"],
                ]}
              />
              {request.target_kind === "CAPACITY_PLAN" && request.payload_json && (
                <CapacitySummary payload={request.payload_json} />
              )}
              <Section title="History">
                <DataTable
                  label="Decision history"
                  rows={history}
                  rowKey={(row) => row.id}
                  columns={[
                    { header: "What happened", cell: (row) => approvalLabel(row.decision) },
                    { header: "By", cell: (row) => `User #${row.actor_user_id}`, nowrap: true },
                    { header: "Note", cell: (row) => row.remarks ?? "—" },
                    { header: "When", cell: (row) => formatDateTime(row.created_at), nowrap: true },
                  ]}
                />
              </Section>
              {choice && (
                <Decide
                  choice={choice}
                  onClose={() => setChoice(null)}
                  onDone={(message) => {
                    setChoice(null);
                    setDone(message);
                    void reload();
                  }}
                  organizationId={trust.id}
                  requestId={request.id}
                />
              )}
            </>
          );
        }}
      </ResourceView>
    </div>
  );
}

const LEVELS: Record<string, string> = { SCHOOL: "Whole School", CLASS: "Class", STREAM: "Stream", SECTION: "Section" };

/** The capacity plan in words, from the request itself: nothing here is looked up for the approver. */
function CapacitySummary({ payload }: { payload: Record<string, unknown> }) {
  const text = (key: string) => (typeof payload[key] === "string" && payload[key] ? (payload[key] as string) : null);
  const num = (key: string) => (typeof payload[key] === "number" ? (payload[key] as number) : null);
  const level = text("scope_level");
  const unit = [text("class_name"), text("stream_name"), text("section_name")].filter(Boolean).join(" · ");
  const planned = num("planned_capacity");
  const previous = num("previous_approved_capacity");
  const from = text("effective_from");
  const to = text("effective_to");
  const items: [string, string][] = [
    ["School", text("school_name") ?? "—"],
    ["Academic year", text("academic_year_name") ?? "—"],
    ["Academic configuration", text("configuration_name") ?? "—"],
    ["Applies to", level ? `${LEVELS[level] ?? level}${unit ? `: ${unit}` : ""}` : "—"],
    ["Campus", text("campus_name") ?? "Any Campus"],
    ["Proposed seats", planned === null ? "—" : String(planned)],
    ["Currently approved seats", previous === null ? "None approved yet" : `${previous} seats`],
    ["Revision", num("revision_number") === null ? "—" : `Revision ${num("revision_number")}`],
    ["Period", from ? `${formatDate(from)} to ${to ? formatDate(to) : "the end of the year"}` : "—"],
  ];
  return (
    <Section title="Capacity plan">
      <DetailList items={items} />
    </Section>
  );
}

function Decide({
  choice,
  organizationId,
  requestId,
  onClose,
  onDone,
}: {
  choice: Choice;
  organizationId: number;
  requestId: number;
  onClose: () => void;
  onDone: (message: string) => void;
}) {
  const [remarks, setRemarks] = useState("");
  const { pending, failure, run } = useAction();
  const copy = COPY[choice];
  async function submit() {
    const result = await run(() => decideApproval(organizationId, requestId, choice, remarks.trim() || null));
    if (result?.ok) onDone(`The request was ${result.data.status.toLowerCase()}.`);
  }
  return (
    <FormDialog title={copy.title} submitLabel={copy.button} danger={copy.danger} pending={pending} onSubmit={() => void submit()} onClose={onClose}>
      <FormField label="Note" optional hint="Kept with the decision in the history.">
        {(props) => <Textarea {...props} rows={3} maxLength={500} value={remarks} onChange={(e) => setRemarks(e.target.value)} />}
      </FormField>
      <ActionError failure={failure} forbidden="You do not have permission to decide this request." />
    </FormDialog>
  );
}
