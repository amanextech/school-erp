"use client";

import { useState } from "react";

import { ActionError, ConfirmDialog, ResourceView, useAction } from "@/components/api-states";
import {
  Badge,
  Button,
  Checkbox,
  DataTable,
  EmptyState,
  FormDialog,
  FormField,
  Input,
  Notice,
  Section,
  Select,
  type BadgeTone,
} from "@/design-system";
import {
  RELATIONSHIP_TYPES,
  addGuardian,
  listDocuments,
  listGuardians,
  setPrimaryGuardian,
  endGuardian,
  updateGuardian,
  verifyGuardian,
  type Guardian,
  type GuardianVerification,
  type RelationshipType,
} from "@/lib/api/students";
import { setGuardianContactRestriction } from "@/lib/api/teaching";
import { formatDate, todayAtInstitution } from "@/lib/format";
import { useResource } from "@/lib/use-resource";

import { MaskingNotice, PERM, PersonPicker, personRequest, useStudentScope, type PersonChoice } from "./common";
import type { SectionProps } from "./student-profile";
import { ReasonDialog } from "../teaching/shared";

const typeLabel = (code: string) => RELATIONSHIP_TYPES.find(([value]) => value === code)?.[1] ?? code;
const VERIFICATION: Record<string, [BadgeTone, string]> = {
  VERIFIED: ["green", "Verified"],
  REJECTED: ["red", "Rejected"],
  UNVERIFIED: ["amber", "Not verified"],
};

type Dialog =
  | { kind: "add" }
  | { kind: "edit" | "verify" | "primary" | "end" | "restrict"; row: Guardian }
  | null;

export function Guardians({ student }: SectionProps) {
  const { trust, schoolId, can } = useStudentScope();
  const [dialog, setDialog] = useState<Dialog>(null);
  const [notice, setNotice] = useState<string | null>(null);
  const { resource, reload, retry } = useResource(
    () => listGuardians(trust.id, schoolId, student.id),
    `guardians-${trust.id}-${schoolId}-${student.id}`,
  );
  const live = student.record_status === "ACTIVE";
  const canManage = can(PERM.relationshipManage) && live;
  const canVerify = can(PERM.relationshipVerify) && live;

  async function done(message: string) {
    setDialog(null);
    setNotice(message);
    await reload();
  }

  const close = () => setDialog(null);

  return (
    <Section
      title="Parents and guardians"
      description="People related to this student. A guardian is not a user and gets no access to the student’s record."
      actions={canManage ? <Button onClick={() => setDialog({ kind: "add" })}>Add guardian</Button> : undefined}
    >
      <MaskingNotice visible={can(PERM.contactView)} />
      {notice && <Notice tone="success">{notice}</Notice>}
      <ResourceView resource={resource} onRetry={retry} label="Loading guardians">
        {(data) => {
          const current = data.items.filter((g) => g.is_current && g.status === "ACTIVE");
          const past = data.items.filter((g) => !(g.is_current && g.status === "ACTIVE"));
          const table = (rows: Guardian[], label: string, history: boolean) => (
            <DataTable
              label={label}
              rows={rows}
              rowKey={(g) => g.id}
              columns={[
                {
                  header: "Person",
                  stack: true,
                  cell: (g) => (
                    <span>
                      <span className="font-semibold text-heading">{g.person.full_name}</span>
                      <span className="block text-xs text-secondary">
                        {[g.person.mobile_number, g.person.email].filter(Boolean).join(" · ") || "No contact details"}
                      </span>
                    </span>
                  ),
                },
                { header: "Relationship", cell: (g) => typeLabel(g.relationship_type) },
                {
                  header: "Status",
                  cell: (g) => (
                    <span className="flex flex-wrap gap-1">
                      {g.is_primary && <Badge tone="blue">Primary</Badge>}
                      {g.contact_restriction === "WITHHOLD" && <Badge tone="amber">Contact restricted</Badge>}
                      <Badge tone={VERIFICATION[g.verification_status]?.[0] ?? "grey"}>
                        {VERIFICATION[g.verification_status]?.[1] ?? g.verification_status}
                      </Badge>
                    </span>
                  ),
                },
                {
                  header: history ? "Period" : "Since",
                  nowrap: true,
                  cell: (g) => (history ? `${formatDate(g.started_on)} – ${g.ended_on ? formatDate(g.ended_on) : "—"}` : formatDate(g.started_on)),
                },
                ...(history
                  ? []
                  : [
                      {
                        header: "Actions",
                        stack: true,
                        cell: (g: Guardian) => (
                          <span className="flex flex-wrap gap-2">
                            {canManage && <Button onClick={() => setDialog({ kind: "edit", row: g })}>Edit</Button>}
                            {canManage && (
                              <Button onClick={() => setDialog({ kind: "restrict", row: g })}>
                                {g.contact_restriction === "WITHHOLD" ? "Lift contact restriction" : "Restrict contact"}
                              </Button>
                            )}
                            {canVerify && <Button onClick={() => setDialog({ kind: "verify", row: g })}>Verify</Button>}
                            {canManage && (
                              <Button onClick={() => setDialog({ kind: "primary", row: g })}>
                                {g.is_primary ? "Clear primary" : "Make primary"}
                              </Button>
                            )}
                            {canManage && <Button onClick={() => setDialog({ kind: "end", row: g })}>End</Button>}
                          </span>
                        ),
                      },
                    ]),
              ]}
            />
          );
          return (
            <div className="space-y-5">
              {current.length === 0 ? (
                <EmptyState title="No current guardians">
                  {canManage ? "Add the student’s parent or guardian." : "No guardian is recorded for this student."}
                </EmptyState>
              ) : (
                table(current, "Current guardians", false)
              )}
              {past.length > 0 && (
                <div className="space-y-2">
                  <h3 className="text-sm font-semibold text-heading">Past relationships</h3>
                  {table(past, "Past guardians", true)}
                </div>
              )}
            </div>
          );
        }}
      </ResourceView>

      {dialog?.kind === "add" && <AddDialog student={student} onClose={close} onDone={() => void done("Guardian added.")} />}
      {dialog?.kind === "edit" && (
        <EditDialog student={student} row={dialog.row} onClose={close} onDone={() => void done("Relationship updated.")} onStale={() => void reload()} />
      )}
      {dialog?.kind === "verify" && (
        <VerifyDialog student={student} row={dialog.row} onClose={close} onDone={() => void done("Verification recorded.")} onStale={() => void reload()} />
      )}
      {dialog?.kind === "primary" && (
        <ConfirmDialog
          title={dialog.row.is_primary ? "Clear primary guardian" : "Make primary guardian"}
          confirmLabel={dialog.row.is_primary ? "Clear primary" : "Make primary"}
          action={() =>
            setPrimaryGuardian(trust.id, schoolId, student.id, dialog.row.id, {
              expected_row_version: dialog.row.row_version,
              primary: !dialog.row.is_primary,
            })
          }
          forbidden="Your permissions do not allow changing the primary guardian."
          onDone={() => void done(dialog.row.is_primary ? "Primary designation cleared." : "Primary guardian set.")}
          onClose={close}
          onConflict={() => void reload()}
        >
          {dialog.row.is_primary
            ? `${dialog.row.person.full_name} will no longer be the primary guardian.`
            : `${dialog.row.person.full_name} becomes the primary guardian. A student has one primary guardian, so any current primary guardian stops being primary.`}
        </ConfirmDialog>
      )}
      {dialog?.kind === "restrict" && (
        <ReasonDialog
          title={dialog.row.contact_restriction === "WITHHOLD" ? "Lift the contact restriction?" : "Restrict this contact?"}
          confirmLabel={dialog.row.contact_restriction === "WITHHOLD" ? "Lift restriction" : "Restrict contact"}
          action={(reason) =>
            setGuardianContactRestriction(trust.id, schoolId, student.id, dialog.row.id, {
              expected_row_version: dialog.row.row_version,
              contact_restriction: dialog.row.contact_restriction === "WITHHOLD" ? "NONE" : "WITHHOLD",
              reason,
            })
          }
          onClose={close}
          onDone={() => void done("Contact restriction saved.")}
        >
          A restricted contact’s phone number and email are withheld from teachers and from anyone who cannot manage guardians.
        </ReasonDialog>
      )}
      {dialog?.kind === "end" && <EndDialog student={student} row={dialog.row} onClose={close} onDone={() => void done("Relationship ended.")} onStale={() => void reload()} />}
    </Section>
  );
}

function AddDialog({ student, onClose, onDone }: { student: SectionProps["student"]; onClose: () => void; onDone: () => void }) {
  const { trust, schoolId, can } = useStudentScope();
  const action = useAction();
  const [choice, setChoice] = useState<PersonChoice | null>(null);
  const [type, setType] = useState<RelationshipType>("MOTHER");
  const [primary, setPrimary] = useState(false);
  const [since, setSince] = useState("");
  const [errors, setErrors] = useState<{ name?: string; email?: string; choice?: string }>({});

  async function submit() {
    const person = personRequest(choice);
    if (!person.ok) {
      setErrors(person.errors);
      return;
    }
    setErrors({});
    const result = await action.run(() =>
      addGuardian(trust.id, schoolId, student.id, {
        person_id: person.person_id,
        new_person: person.new_person,
        relationship_type: type,
        is_primary: primary,
        started_on: since || null,
      }),
    );
    if (result?.ok) onDone();
  }

  return (
    <FormDialog title="Add guardian" submitLabel="Add guardian" pending={action.pending} onSubmit={() => void submit()} onClose={onClose}>
      <PersonPicker
        organizationId={trust.id}
        schoolId={schoolId}
        canCreate={can(PERM.relationshipManage)}
        value={choice}
        onChange={setChoice}
        errors={errors}
      />
      <FormField label="Relationship">
        {(props) => (
          <Select {...props} value={type} onChange={(e) => setType(e.target.value as RelationshipType)}>
            {RELATIONSHIP_TYPES.map(([code, label]) => (
              <option key={code} value={code}>
                {label}
              </option>
            ))}
          </Select>
        )}
      </FormField>
      <FormField label="Since" optional hint="Defaults to today.">
        {(props) => <Input {...props} type="date" value={since} max={todayAtInstitution()} onChange={(e) => setSince(e.target.value)} />}
      </FormField>
      <Checkbox
        checked={primary}
        onChange={(e) => setPrimary(e.target.checked)}
        hint="If the student already has a primary guardian, add this guardian first and then use “Make primary”."
      >
        Primary guardian
      </Checkbox>
      <ActionError failure={action.failure} forbidden="Your permissions do not allow adding guardians." />
    </FormDialog>
  );
}

function EditDialog({
  student,
  row,
  onClose,
  onDone,
  onStale,
}: {
  student: SectionProps["student"];
  row: Guardian;
  onClose: () => void;
  onDone: () => void;
  onStale: () => void;
}) {
  const { trust, schoolId } = useStudentScope();
  const action = useAction();
  const [type, setType] = useState<RelationshipType>(row.relationship_type as RelationshipType);
  const [since, setSince] = useState(row.started_on);

  async function submit() {
    const body: { expected_row_version: number; relationship_type?: RelationshipType; started_on?: string | null } = {
      expected_row_version: row.row_version,
    };
    if (type !== row.relationship_type) body.relationship_type = type;
    if (since && since !== row.started_on) body.started_on = since;
    if (!body.relationship_type && !body.started_on) {
      onClose();
      return;
    }
    const result = await action.run(() => updateGuardian(trust.id, schoolId, student.id, row.id, body));
    if (result?.ok) onDone();
  }

  return (
    <FormDialog title={`Edit relationship — ${row.person.full_name}`} submitLabel="Save" pending={action.pending} onSubmit={() => void submit()} onClose={onClose}>
      <FormField label="Relationship">
        {(props) => (
          <Select {...props} value={type} onChange={(e) => setType(e.target.value as RelationshipType)}>
            {RELATIONSHIP_TYPES.map(([code, label]) => (
              <option key={code} value={code}>
                {label}
              </option>
            ))}
          </Select>
        )}
      </FormField>
      <FormField label="Since">
        {(props) => <Input {...props} type="date" value={since} max={todayAtInstitution()} onChange={(e) => setSince(e.target.value)} />}
      </FormField>
      <ActionError failure={action.failure} forbidden="Your permissions do not allow changing this relationship." onReload={onStale} />
    </FormDialog>
  );
}

function VerifyDialog({
  student,
  row,
  onClose,
  onDone,
  onStale,
}: {
  student: SectionProps["student"];
  row: Guardian;
  onClose: () => void;
  onDone: () => void;
  onStale: () => void;
}) {
  const { trust, schoolId, can } = useStudentScope();
  const action = useAction();
  const [outcome, setOutcome] = useState<GuardianVerification>(
    row.verification_status === "VERIFIED" || row.verification_status === "REJECTED" ? row.verification_status : "VERIFIED",
  );
  const [evidence, setEvidence] = useState(row.evidence_document_id ? String(row.evidence_document_id) : "");
  const canDocs = can(PERM.documentView);
  const docs = useResource(
    async () => (canDocs ? listDocuments(trust.id, schoolId, student.id) : { ok: true as const, data: { items: [] } }),
    `verify-docs-${trust.id}-${schoolId}-${student.id}-${canDocs}`,
  );
  const items = docs.resource.state === "ready" ? docs.resource.data.items.filter((d) => d.status === "ACTIVE") : [];

  async function submit() {
    const result = await action.run(() =>
      verifyGuardian(trust.id, schoolId, student.id, row.id, {
        expected_row_version: row.row_version,
        outcome,
        evidence_document_id: evidence ? Number(evidence) : null,
      }),
    );
    if (result?.ok) onDone();
  }

  return (
    <FormDialog title={`Verify relationship — ${row.person.full_name}`} submitLabel="Record" pending={action.pending} onSubmit={() => void submit()} onClose={onClose}>
      <FormField label="Outcome">
        {(props) => (
          <Select {...props} value={outcome} onChange={(e) => setOutcome(e.target.value as GuardianVerification)}>
            <option value="VERIFIED">Verified</option>
            <option value="REJECTED">Rejected</option>
            <option value="UNVERIFIED">Not verified</option>
          </Select>
        )}
      </FormField>
      {canDocs && (
        <FormField label="Evidence document" optional hint="One of this student’s documents that supports the outcome.">
          {(props) => (
            <Select {...props} value={evidence} onChange={(e) => setEvidence(e.target.value)}>
              <option value="">None</option>
              {items.map((d) => (
                <option key={d.id} value={d.id}>
                  {d.title}
                </option>
              ))}
            </Select>
          )}
        </FormField>
      )}
      <ActionError failure={action.failure} forbidden="Your permissions do not allow verifying relationships." onReload={onStale} />
    </FormDialog>
  );
}

function EndDialog({
  student,
  row,
  onClose,
  onDone,
  onStale,
}: {
  student: SectionProps["student"];
  row: Guardian;
  onClose: () => void;
  onDone: () => void;
  onStale: () => void;
}) {
  const { trust, schoolId } = useStudentScope();
  const action = useAction();
  const [endedOn, setEndedOn] = useState("");

  async function submit() {
    const result = await action.run(() =>
      endGuardian(trust.id, schoolId, student.id, row.id, { expected_row_version: row.row_version, ended_on: endedOn || null }),
    );
    if (result?.ok) onDone();
  }

  return (
    <FormDialog title={`End relationship — ${row.person.full_name}`} submitLabel="End relationship" danger pending={action.pending} onSubmit={() => void submit()} onClose={onClose}>
      <p className="text-sm text-secondary">
        The relationship is kept as history. It stops being a current guardian and cannot be the primary guardian.
      </p>
      <FormField label="Ended on" optional hint="Defaults to today.">
        {(props) => <Input {...props} type="date" value={endedOn} max={todayAtInstitution()} onChange={(e) => setEndedOn(e.target.value)} />}
      </FormField>
      <ActionError failure={action.failure} forbidden="Your permissions do not allow ending this relationship." onReload={onStale} />
    </FormDialog>
  );
}
