"use client";

import { useParams } from "next/navigation";
import { useState } from "react";

import { ActionError, ResourceView, useAction } from "@/components/api-states";
import {
  BackLink,
  Badge,
  Button,
  DataTable,
  DetailList,
  EmptyState,
  FormDialog,
  FormField,
  Notice,
  PageHeader,
  Section,
  StatusBadge,
  Textarea,
} from "@/design-system";
import { approveCapacityPlan, rejectCapacityPlan } from "@/lib/api/academic-planning";
import type { ApiFailure, ApiResult } from "@/lib/api/client";
import { decideApproval, getApproval, type ApprovalRequest } from "@/lib/api/organizations";
import { formatApprovalPermission } from "@/lib/api/policies";
import { formatDate, formatDateTime, isPast } from "@/lib/format";
import { useAccess } from "@/lib/session";
import { useResource } from "@/lib/use-resource";

import { approvalLabel } from "./approvals";
import { useSchoolScope, useTrust } from "./trust-shell";

type Choice = "approve" | "reject" | "cancel" | "complete" | "rejectPlan";
const COPY: Record<Choice, { title: string; button: string; danger?: boolean; note?: boolean }> = {
  approve: { title: "Approve this request", button: "Approve", note: true },
  reject: { title: "Reject this request", button: "Reject", danger: true, note: true },
  cancel: { title: "Cancel your request", button: "Cancel request", danger: true, note: true },
  complete: { title: "Complete this approval", button: "Complete" },
  rejectPlan: { title: "Reject this capacity plan", button: "Reject plan", danger: true, note: true },
};
const FORBIDDEN =
  "You do not have permission to decide this request. If it was delegated to you, the delegation may have ended or been revoked.";

/** What an action left behind: what was done, and any refusal that must stay on screen. */
type Outcome = { done: string | null; failure: ApiFailure | null };

export function ApprovalDetail() {
  const { trust } = useTrust();
  const { requestId } = useParams<{ requestId: string }>();
  const id = Number(requestId);
  const { me } = useAccess(trust.id);
  const { schoolId } = useSchoolScope(trust.id);
  const load = async () =>
    Number.isSafeInteger(id) && id > 0
      ? getApproval(trust.id, id, schoolId)
      : { ok: false as const, kind: "not_found" as const, message: "This request address is not valid." };
  const { resource, reload, retry } = useResource(load, `approval-${trust.id}-${schoolId ?? "trust"}-${requestId}`);
  const [choice, setChoice] = useState<Choice | null>(null);
  const [outcome, setOutcome] = useState<Outcome>({ done: null, failure: null });

  return (
    <div className="space-y-4">
      <BackLink href={`/trusts/${trust.id}/approvals`}>All approval requests</BackLink>
      {outcome.done && <Notice tone="success">{outcome.done}</Notice>}
      <ActionError failure={outcome.failure} forbidden={FORBIDDEN} />
      <ResourceView resource={resource} onRetry={retry} label="Loading approval request">
        {({ request, history }) => {
          // What is offered follows the server's own answer for this person; nothing is inferred
          // from their permissions, and nobody decides a request they submitted.
          const mine = me?.user.id === request.requested_by_user_id;
          const open = request.status === "PENDING";
          const mayDecide = open && !mine && request.may_decide === true;
          const plan = request.capacity_plan ?? null;
          const waiting = plan !== null && plan.status === "PENDING_APPROVAL";
          const incomplete = waiting && request.status === "APPROVED";
          const mayComplete = incomplete && !mine && plan.may_approve;
          const mayRejectPlan =
            waiting && !mine && plan.may_reject && (request.status === "APPROVED" || request.status === "EXPIRED");
          return (
            <>
              <PageHeader
                title={approvalLabel(request.request_type)}
                description={`${approvalLabel(request.requested_action)} · ${approvalLabel(request.target_kind)}`}
                badge={
                  incomplete ? (
                    <Badge tone="amber">Approved, not yet completed</Badge>
                  ) : (
                    <StatusBadge status={request.status} />
                  )
                }
                actions={
                  open || mayComplete || mayRejectPlan ? (
                    <>
                      {mayDecide && (
                        <>
                          <Button variant="primary" onClick={() => setChoice("approve")}>Approve</Button>
                          <Button onClick={() => setChoice("reject")}>Reject</Button>
                        </>
                      )}
                      {mayComplete && <Button variant="primary" onClick={() => setChoice("complete")}>Complete</Button>}
                      {mayRejectPlan && (
                        <Button onClick={() => setChoice("rejectPlan")}>
                          {mayComplete ? "Reject" : "Reject and plan again"}
                        </Button>
                      )}
                      {open && mine && <Button onClick={() => setChoice("cancel")}>Cancel request</Button>}
                    </>
                  ) : undefined
                }
              />
              {incomplete && (
                <Notice tone="warning">{incompleteText(request, mine, mayComplete, mayRejectPlan)}</Notice>
              )}
              {request.status === "EXPIRED" && (
                <Notice tone="warning">
                  This request passed its deadline without a decision. It can no longer be approved.{" "}
                  {mayRejectPlan
                    ? "Reject the plan so that it can be submitted again."
                    : waiting
                      ? "An authorised approver must reject the plan before it can be submitted again."
                      : "A new request can be made."}
                </Notice>
              )}
              {request.status === "APPROVED" && plan?.status === "REJECTED" && (
                <Notice>The capacity plan was rejected after this approval, so it did not take effect.</Notice>
              )}
              {open && mine && (
                <Notice>You made this request, so someone else must decide it.</Notice>
              )}
              <DetailList
                items={[
                  ["Reason", request.reason],
                  ["Needs approval from", formatApprovalPermission(request.required_permission)],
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
                {history.length === 0 ? (
                  <EmptyState title="No decisions recorded">
                    Nobody has approved or rejected this request.
                  </EmptyState>
                ) : (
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
                )}
              </Section>
              {choice && (
                <Decide
                  choice={choice}
                  request={request}
                  reread={load}
                  onClose={() => setChoice(null)}
                  onSettled={(next) => {
                    setChoice(null);
                    setOutcome(next);
                    // Whatever happened, the next actions come from the server's latest answer.
                    void reload();
                  }}
                />
              )}
            </>
          );
        }}
      </ResourceView>
    </div>
  );
}

function incompleteText(request: ApprovalRequest, mine: boolean, mayComplete: boolean, mayReject: boolean) {
  const start = "This request is approved, but the capacity plan is not yet in effect.";
  const expired = request.expires_at !== null && isPast(request.expires_at);
  if (mayComplete) return `${start} Choose Complete to put it into effect.`;
  if (mayReject) {
    return expired
      ? `${start} The approval expired before it was completed. Reject the plan so that it can be submitted again.`
      : `${start} This approval can no longer be completed, for example because the approval rule changed. Reject the plan so that it can be submitted again.`;
  }
  if (mine) return `${start} Because you made the request, another authorised person must complete or reject it.`;
  return expired
    ? `${start} The approval has expired. An authorised approver must reject the plan before it can be submitted again.`
    : `${start} An authorised approver must complete it.`;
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
  request,
  reread,
  onClose,
  onSettled,
}: {
  choice: Choice;
  request: ApprovalRequest;
  reread: () => ReturnType<typeof getApproval>;
  onClose: () => void;
  onSettled: (outcome: Outcome) => void;
}) {
  const { trust } = useTrust();
  const [remarks, setRemarks] = useState("");
  const { pending, failure, run } = useAction();
  const copy = COPY[choice];
  const governsPlan = request.target_kind === "CAPACITY_PLAN" && request.school_id !== null;

  async function submit() {
    const note = remarks.trim() || null;
    const plan = request.capacity_plan;
    const settled: Outcome = { done: null, failure: null };
    const result = await run(async (): Promise<ApiResult<unknown>> => {
      if (choice === "complete" || choice === "rejectPlan") {
        const school = request.school_id as number;
        const planResult =
          choice === "complete"
            ? await approveCapacityPlan(trust.id, school, plan!.id, plan!.row_version)
            : await rejectCapacityPlan(trust.id, school, plan!.id, plan!.row_version, note);
        if (planResult.ok) {
          settled.done =
            choice === "complete"
              ? "Approval completed. The capacity plan is now in effect."
              : "The capacity plan was rejected. It can be planned and submitted again.";
        }
        return planResult;
      }
      const decided = await decideApproval(trust.id, request.id, choice, note);
      if (!decided.ok) return decided;
      settled.done = `The request was ${decided.data.status.toLowerCase()}.`;
      if (choice !== "approve" || !governsPlan) return decided;
      // One action for the person, two on the server: finish the plan with a fresh reading of it.
      const fresh = await reread();
      if (!fresh.ok) {
        settled.failure = fresh;
        return decided;
      }
      const current = fresh.data.request.capacity_plan;
      if (!current?.may_approve) return decided;
      const finished = await approveCapacityPlan(trust.id, request.school_id as number, current.id, current.row_version);
      if (finished.ok) settled.done = "Approved. The capacity plan is now in effect.";
      else settled.failure = finished;
      return decided;
    });
    if (!result) return;
    if (result.ok) onSettled(settled);
    // These say the screen is out of date: leave the dialog and look again.
    else if (["conflict", "forbidden", "not_found"].includes(result.kind)) onSettled({ done: null, failure: result });
  }

  return (
    <FormDialog title={copy.title} submitLabel={copy.button} danger={copy.danger} pending={pending} onSubmit={() => void submit()} onClose={onClose}>
      {(choice === "approve" || choice === "complete") && governsPlan && (
        <p className="text-sm text-secondary">Approving puts this capacity plan into effect.</p>
      )}
      {copy.note && (
        <FormField label="Note" optional hint="Kept with the decision in the history.">
          {(props) => <Textarea {...props} rows={3} maxLength={500} value={remarks} onChange={(e) => setRemarks(e.target.value)} />}
        </FormField>
      )}
      <ActionError failure={failure} forbidden={FORBIDDEN} />
    </FormDialog>
  );
}
