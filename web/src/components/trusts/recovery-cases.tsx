"use client";

/**
 * AUTH-034: the institution's part in assisted recovery. One person checks identity, a
 * different person approves. The server decides who may do either; the screen never holds
 * the person's recovery secret.
 */

import { useState, type FormEvent } from "react";

import { ActionError, ConfirmDialog, ResourceView, useAction } from "@/components/api-states";
import {
  Button,
  DataTable,
  DetailList,
  EmptyState,
  FormField,
  Input,
  Notice,
  Section,
  Select,
  StatusBadge,
} from "@/design-system";
import { listMembers, type Member } from "@/lib/api/organizations";
import {
  approveRecoveryCase,
  cancelRecoveryCase,
  getOrganizationRecoveryCase,
  listOrganizationRecoveryCases,
  verifyRecoveryIdentity,
  type IdentityMethod,
  type RecoveryCaseView,
} from "@/lib/api/recovery-cases";
import { useCapabilities } from "@/lib/capabilities";
import { formatDateTime } from "@/lib/format";
import { useAccess } from "@/lib/session";
import { useResource } from "@/lib/use-resource";

import { useTrust } from "./trust-shell";

const name = (item: RecoveryCaseView) =>
  [item.first_name, item.last_name].filter(Boolean).join(" ") || "—";

export function RecoveryCases() {
  const capabilities = useCapabilities();
  if (capabilities.loading) return null;
  if (!capabilities.assisted) {
    return <Notice>Assisted recovery is not available.</Notice>;
  }
  return <Cases />;
}

function Cases() {
  const { trust } = useTrust();
  const list = useResource(() => listOrganizationRecoveryCases(trust.id), `recovery-${trust.id}`);
  const [open, setOpen] = useState<string | null>(null);
  const [message, setMessage] = useState("");

  return (
    <div className="space-y-6">
      {message && <Notice tone="success">{message}</Notice>}
      <Section
        title="Account recovery requests"
        description="Check the person in front of you against your records. A different authorised person must then approve."
      >
        <ResourceView resource={list.resource} onRetry={list.retry} label="Loading recovery cases">
          {({ items }) =>
            items.length === 0 ? (
              <EmptyState title="No open recovery cases" />
            ) : (
              <DataTable
                label="Account recovery requests"
                rows={items}
                rowKey={(item) => item.case_number}
                columns={[
                  { header: "Case", cell: (item) => item.case_number },
                  { header: "Person", cell: name },
                  { header: "Status", cell: (item) => <StatusBadge status={item.status} /> },
                  { header: "Expires", cell: (item) => formatDateTime(item.expires_at) },
                  {
                    header: "Action",
                    align: "right",
                    cell: (item) => (
                      <Button variant="subtle" onClick={() => setOpen(item.case_number)}>
                        Open
                      </Button>
                    ),
                  },
                ]}
              />
            )
          }
        </ResourceView>
      </Section>
      {open && (
        <CaseDetail
          key={open}
          organizationId={trust.id}
          caseNumber={open}
          onChanged={(note) => {
            setMessage(note);
            setOpen(null);
            void list.reload();
          }}
        />
      )}
    </div>
  );
}

function CaseDetail({
  organizationId,
  caseNumber,
  onChanged,
}: {
  organizationId: number;
  caseNumber: string;
  onChanged: (note: string) => void;
}) {
  const detail = useResource(
    () => getOrganizationRecoveryCase(organizationId, caseNumber),
    `recovery-${organizationId}-${caseNumber}`,
  );

  return (
    <Section title={`Case ${caseNumber}`}>
      <ResourceView resource={detail.resource} onRetry={detail.retry}>
        {(item) => (
          <CaseActions organizationId={organizationId} item={item} onChanged={onChanged} />
        )}
      </ResourceView>
    </Section>
  );
}

function CaseActions({
  organizationId,
  item,
  onChanged,
}: {
  organizationId: number;
  item: RecoveryCaseView;
  onChanged: (note: string) => void;
}) {
  const caseNumber = item.case_number;
  const { can } = useAccess(organizationId);
  // A school-level authority may list only their school's members.
  const schoolId = can("membership.view") ? undefined : item.school_ids?.[0];
  const members = useResource(
    () => listMembers(organizationId, schoolId),
    `recovery-members-${organizationId}-${schoolId ?? "all"}`,
  );
  const [cancelling, setCancelling] = useState(false);

  return (
          <div className="space-y-4">
            <DetailList
              items={[
                ["Person", name(item)],
                ["Status", <StatusBadge key="s" status={item.status} />],
                ["Expires", formatDateTime(item.expires_at)],
                ["Identity checked by", item.identity_method?.replaceAll("_", " ").toLowerCase() ?? "Not yet"],
                ["Evidence reference", item.evidence_reference ?? "—"],
              ]}
            />
            {item.status === "REQUESTED" && (
              <Decision
                members={members.resource.state === "ready" ? members.resource.data : null}
                submitLabel="Record identity check"
                withEvidence
                send={(membership_id, evidence) =>
                  verifyRecoveryIdentity(organizationId, caseNumber, { membership_id, ...evidence! })
                }
                onDone={() => onChanged(`Identity check recorded for ${caseNumber}. Another person must approve.`)}
              />
            )}
            {item.status === "VERIFIED" &&
              (item.platform_approval_required ? (
                <Notice>This case must be approved by Platform Administration.</Notice>
              ) : (
                <Decision
                  members={members.resource.state === "ready" ? members.resource.data : null}
                  submitLabel="Approve recovery"
                  send={(membership_id) => approveRecoveryCase(organizationId, caseNumber, membership_id)}
                  onDone={() => onChanged(`${caseNumber} approved. The person has 30 minutes to set a password.`)}
                />
              ))}
            <Button variant="danger" onClick={() => setCancelling(true)}>
              Cancel or reject case
            </Button>
            {cancelling && (
              <ConfirmDialog
                title={`Cancel ${caseNumber}?`}
                confirmLabel="Cancel case"
                danger
                action={() => cancelRecoveryCase(organizationId, caseNumber)}
                onClose={() => setCancelling(false)}
                onDone={() => onChanged(`${caseNumber} was cancelled.`)}
              >
                <p>The request can never be completed. The person must start again.</p>
              </ConfirmDialog>
            )}
          </div>
  );
}

type Evidence = { identity_method: IdentityMethod; evidence_reference: string };

/** Names the person checked, chosen deliberately: nothing is preselected from the case. */
function Decision({
  members,
  submitLabel,
  withEvidence,
  send,
  onDone,
}: {
  members: Member[] | null;
  submitLabel: string;
  withEvidence?: boolean;
  send: (membershipId: number, evidence?: Evidence) => ReturnType<typeof approveRecoveryCase>;
  onDone: () => void;
}) {
  const [member, setMember] = useState("");
  const [method, setMethod] = useState<IdentityMethod>("IN_PERSON_PHOTO_ID");
  const [reference, setReference] = useState("");
  const [errors, setErrors] = useState<{ member?: string; reference?: string }>({});
  const { pending, failure, run } = useAction();

  async function submit(event: FormEvent) {
    event.preventDefault();
    const problems = {
      member: Number(member) > 0 ? undefined : "Choose the person you checked.",
      reference:
        !withEvidence || /^[A-Za-z0-9][A-Za-z0-9/_-]{2,79}$/.test(reference.trim())
          ? undefined
          : "Use 3 to 80 letters, digits, slashes, hyphens or underscores.",
    };
    setErrors(problems);
    if (problems.member || problems.reference) return;
    const result = await run(() =>
      send(
        Number(member),
        withEvidence ? { identity_method: method, evidence_reference: reference.trim() } : undefined,
      ),
    );
    if (result?.ok) onDone();
  }

  return (
    <form onSubmit={submit} noValidate className="space-y-3">
      <FormField
        label="Person you checked"
        error={errors.member}
        hint={members ? undefined : "Enter the number from their staff record."}
      >
        {(props) =>
          members ? (
            <Select {...props} value={member} onChange={(event) => setMember(event.target.value)}>
              <option value="">Choose a staff member</option>
              {members.map((item) => (
                <option key={item.membership_id} value={item.membership_id}>
                  {[item.first_name, item.last_name].filter(Boolean).join(" ") || item.login_email} (record {item.membership_id})
                </option>
              ))}
            </Select>
          ) : (
            <Input {...props} inputMode="numeric" value={member} onChange={(e) => setMember(e.target.value)} />
          )
        }
      </FormField>
      {withEvidence && (
        <>
          <FormField label="How you checked identity">
            {(props) => (
              <Select {...props} value={method} onChange={(e) => setMethod(e.target.value as IdentityMethod)}>
                <option value="IN_PERSON_PHOTO_ID">In person, with photo identity</option>
                <option value="EMPLOYMENT_RECORD">Against the employment record</option>
              </Select>
            )}
          </FormField>
          <FormField
            label="Evidence reference"
            error={errors.reference}
            hint="A short internal reference. Never enter an identity document number."
          >
            {(props) => (
              <Input {...props} maxLength={80} value={reference} onChange={(e) => setReference(e.target.value)} />
            )}
          </FormField>
        </>
      )}
      <ActionError failure={failure} />
      <Button type="submit" variant="primary" disabled={pending}>
        {pending ? "Saving…" : submitLabel}
      </Button>
    </form>
  );
}
