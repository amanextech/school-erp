"use client";

/**
 * A student's institutional numbers (STU-004, STU-005, STU-018, STU-019): admission number and GR number as separate
 * registries, their history, the General Register entry and the readmission decision gate. Numbers come from the
 * server; nothing here chooses, increments or reserves one. The permanent Student ID is shown once, elsewhere.
 */

import { useState } from "react";

import { ActionError, ConfirmDialog, ResourceView, useAction } from "@/components/api-states";
import { Badge, Button, DataTable, EmptyState, FormDialog, FormField, Input, Notice, Section, Select, Textarea } from "@/design-system";
import {
  REGISTRY_LABELS,
  allocateIdentifier,
  correctIdentifier,
  decideReadmission,
  establishRegisterEntry,
  evaluateReadmission,
  finalizeRegisterEntry,
  issueManualIdentifier,
  listIdentifiers,
  listReadmissionDecisions,
  listRegisterEntries,
  type ReadmissionEvaluation,
  type Registry,
  type RegisterEntry,
  type StudentIdentifier,
} from "@/lib/api/student-registers";
import { formatDate } from "@/lib/format";
import { useResource, type Resource } from "@/lib/use-resource";

import { useStudentScope } from "./common";
import type { SectionProps } from "./student-profile";

export const NUMBER_PERM = {
  view: "student_identifier.view",
  allocate: "student_identifier.allocate",
  correct: "student_identifier.correct",
  registerManage: "student_register.manage",
  registerDecide: "student_register.decide",
} as const;

const REGISTRIES: Registry[] = ["ADMISSION_NO", "GR_NO"];

export function StudentNumbers({ student, reload: reloadStudent }: SectionProps) {
  const { trust, schoolId, can } = useStudentScope();
  const live = student.record_status === "ACTIVE";
  const canAllocate = can(NUMBER_PERM.allocate) && live;
  const canCorrect = can(NUMBER_PERM.correct) && live;
  const [notice, setNotice] = useState<string | null>(null);
  const [tick, setTick] = useState(0);
  const [dialog, setDialog] = useState<
    { kind: "allocate"; registry: Registry } | { kind: "manual"; registry: Registry } | { kind: "correct"; row: StudentIdentifier } | null
  >(null);
  const { resource, reload, retry } = useResource(
    () => listIdentifiers(trust.id, schoolId, student.id, true),
    `identifiers-${trust.id}-${schoolId}-${student.id}`,
  );

  async function done(message: string) {
    setDialog(null);
    setNotice(message);
    setTick((n) => n + 1);
    await Promise.all([reload(), reloadStudent()]);
  }

  return (
    <div className="space-y-5">
      <Section
        title="Admission and GR numbers"
        description="Two separate numbers, each issued from its own registry. An issued number is never overwritten: a correction keeps the earlier value in history."
      >
        {notice && <Notice tone="success">{notice}</Notice>}
        <ResourceView resource={resource} onRetry={retry} label="Loading numbers">
          {(data) => {
            const current = (registry: Registry) => data.items.find((i) => i.registry === registry && i.status === "CURRENT") ?? null;
            const history = data.items.filter((i) => i.status !== "ACTIVE");
            return (
              <div className="space-y-4">
                <div className="grid gap-3 md:grid-cols-2">
                  {REGISTRIES.map((registry) => {
                    const held = current(registry);
                    return (
                      <div key={registry} className="rounded-card border border-line bg-surface p-4" data-testid={`number-${registry}`}>
                        <h3 className="text-sm font-semibold text-heading">{REGISTRY_LABELS[registry]}</h3>
                        {held ? (
                          <>
                            <p className="mt-1 font-mono text-lg text-heading">{held.value}</p>
                            <p className="text-xs text-secondary">
                              {held.source === "ALLOCATED" ? "Issued by the registry" : held.source === "MANUAL" ? "Entered manually" : held.source.toLowerCase()} · from{" "}
                              {formatDate(held.effective_on)}
                            </p>
                            {canCorrect && (
                              <Button className="mt-2" onClick={() => setDialog({ kind: "correct", row: held })}>
                                Correct this number
                              </Button>
                            )}
                          </>
                        ) : (
                          <>
                            <p className="mt-1 text-sm text-secondary">Not issued yet.</p>
                            {registry === "GR_NO" && (
                              <p className="text-xs text-secondary">A GR number is issued once the General Register entry below has been established.</p>
                            )}
                            <p className="mt-2 flex flex-wrap gap-2">
                              {canAllocate && (
                                <Button onClick={() => setDialog({ kind: "allocate", registry })}>
                                  {registry === "GR_NO" ? "Issue GR number" : "Issue admission number"}
                                </Button>
                              )}
                              {canCorrect && (
                                <Button onClick={() => setDialog({ kind: "manual", registry })}>Enter an existing number</Button>
                              )}
                            </p>
                          </>
                        )}
                      </div>
                    );
                  })}
                </div>
                {history.length > 0 && (
                  <div className="space-y-2">
                    <h3 className="text-sm font-semibold text-heading">Number history</h3>
                    <DataTable
                      label="Number history"
                      rows={history}
                      rowKey={(i) => i.id}
                      columns={[
                        { header: "Registry", cell: (i) => REGISTRY_LABELS[i.registry] },
                        { header: "Number", cell: (i) => <span className="font-mono">{i.value}</span> },
                        { header: "Status", cell: (i) => <Badge tone="grey">{i.status === "SUPERSEDED" ? "Replaced" : i.status.toLowerCase()}</Badge> },
                        {
                          header: "Period",
                          nowrap: true,
                          cell: (i) => `${formatDate(i.effective_on)} – ${i.superseded_on ? formatDate(i.superseded_on) : "—"}`,
                        },
                        { header: "Reason", cell: (i) => i.reason ?? "" },
                      ]}
                    />
                  </div>
                )}
              </div>
            );
          }}
        </ResourceView>
      </Section>

      <GeneralRegister student={student} onChanged={reload} refreshKey={tick} />

      {dialog?.kind === "allocate" && (
        <ConfirmDialog
          title={`Issue ${REGISTRY_LABELS[dialog.registry].toLowerCase()}`}
          confirmLabel="Issue number"
          action={() => allocateIdentifier(trust.id, schoolId, student.id, dialog.registry)}
          forbidden="Your permissions do not allow issuing this number."
          onDone={(data) =>
            void done(data.allocated_now ? `Issued ${data.identifier.value}.` : `This student already holds ${data.identifier.value}; nothing new was issued.`)
          }
          onClose={() => setDialog(null)}
          onConflict={() => void reload()}
        >
          <p className="text-sm text-secondary">
            The next number comes from this school’s active scheme and is chosen by the server. If another person is issuing numbers at the same moment you
            will still get a distinct number, or be told clearly if it could not be issued.
          </p>
        </ConfirmDialog>
      )}
      {dialog?.kind === "manual" && (
        <ManualNumber registry={dialog.registry} student={student} onClose={() => setDialog(null)} onDone={() => void done("Number recorded.")} />
      )}
      {dialog?.kind === "correct" && (
        <CorrectNumber row={dialog.row} student={student} onClose={() => setDialog(null)} onDone={() => void done("Number corrected. The earlier value stays in history.")} onStale={() => void reload()} />
      )}
    </div>
  );
}

function ManualNumber({ registry, student, onClose, onDone }: { registry: Registry; student: SectionProps["student"]; onClose: () => void; onDone: () => void }) {
  const { trust, schoolId } = useStudentScope();
  const action = useAction();
  const [value, setValue] = useState("");
  const [reason, setReason] = useState("");
  const [errors, setErrors] = useState<{ value?: string; reason?: string }>({});

  async function submit() {
    const next: typeof errors = {};
    if (!value.trim()) next.value = "Enter the number exactly as it was issued.";
    if (!reason.trim()) next.reason = "Give the reason, for example the old register it comes from.";
    setErrors(next);
    if (Object.keys(next).length) return;
    const result = await action.run(() => issueManualIdentifier(trust.id, schoolId, student.id, { registry, value: value.trim(), reason: reason.trim() }));
    if (result?.ok) onDone();
  }

  return (
    <FormDialog title={`Enter an existing ${REGISTRY_LABELS[registry].toLowerCase()}`} submitLabel="Record number" pending={action.pending} onSubmit={() => void submit()} onClose={onClose}>
      <p className="text-sm text-secondary">
        Use this only for a number issued outside this system. The server refuses a number that is already held by another student, or that falls in the
        range the active scheme still issues. Needs the number-correction permission.
      </p>
      <FormField label="Number" error={errors.value}>
        {(props) => <Input {...props} value={value} maxLength={120} onChange={(e) => setValue(e.target.value)} />}
      </FormField>
      <FormField label="Reason" error={errors.reason}>
        {(props) => <Textarea {...props} rows={2} maxLength={240} value={reason} onChange={(e) => setReason(e.target.value)} />}
      </FormField>
      <ActionError failure={action.failure} forbidden="Your permissions do not allow recording a number manually." />
    </FormDialog>
  );
}

function CorrectNumber({
  row,
  student,
  onClose,
  onDone,
  onStale,
}: {
  row: StudentIdentifier;
  student: SectionProps["student"];
  onClose: () => void;
  onDone: () => void;
  onStale: () => void;
}) {
  const { trust, schoolId } = useStudentScope();
  const action = useAction();
  const [value, setValue] = useState(row.value);
  const [reason, setReason] = useState("");
  const [errors, setErrors] = useState<{ value?: string; reason?: string }>({});

  async function submit() {
    const next: typeof errors = {};
    if (!value.trim()) next.value = "Enter the corrected number.";
    else if (value.trim() === row.value) next.value = "The number is unchanged.";
    if (!reason.trim()) next.reason = "A correction needs a reason.";
    setErrors(next);
    if (Object.keys(next).length) return;
    const result = await action.run(() =>
      correctIdentifier(trust.id, schoolId, student.id, row.id, { expected_row_version: row.row_version, new_value: value.trim(), reason: reason.trim() }),
    );
    if (result?.ok) onDone();
  }

  return (
    <FormDialog title={`Correct ${REGISTRY_LABELS[row.registry].toLowerCase()}`} submitLabel="Correct number" pending={action.pending} onSubmit={() => void submit()} onClose={onClose}>
      <p className="text-sm text-secondary">
        The current number <span className="font-mono">{row.value}</span> is kept in history, not overwritten. The new number must not be held by another student.
      </p>
      <FormField label="Corrected number" error={errors.value}>
        {(props) => <Input {...props} value={value} maxLength={120} onChange={(e) => setValue(e.target.value)} />}
      </FormField>
      <FormField label="Reason" error={errors.reason}>
        {(props) => <Textarea {...props} rows={2} maxLength={240} value={reason} onChange={(e) => setReason(e.target.value)} />}
      </FormField>
      <ActionError failure={action.failure} forbidden="Your permissions do not allow correcting numbers." onReload={onStale} />
    </FormDialog>
  );
}

// --- General Register entry and the readmission gate ---------------------------------------------

function GeneralRegister({ student, onChanged, refreshKey }: { student: SectionProps["student"]; onChanged: () => Promise<void>; refreshKey: number }) {
  const { trust, schoolId, can } = useStudentScope();
  const live = student.record_status === "ACTIVE";
  const canManage = can(NUMBER_PERM.registerManage) && live;
  const [notice, setNotice] = useState<string | null>(null);
  const [finalize, setFinalize] = useState<RegisterEntry | null>(null);
  const action = useAction();
  const { resource, reload, retry } = useResource(
    () => listRegisterEntries(trust.id, schoolId, student.id),
    `register-${trust.id}-${schoolId}-${student.id}-${refreshKey}`,
  );
  const gate = useResource(() => evaluateReadmission(trust.id, schoolId, student.id), `gate-${trust.id}-${schoolId}-${student.id}`);

  async function refresh() {
    await Promise.all([reload(), gate.reload(), onChanged()]);
  }

  async function establish() {
    setNotice(null);
    const result = await action.run(() => establishRegisterEntry(trust.id, schoolId, student.id));
    if (result?.ok) {
      setNotice("Register entry established.");
      await refresh();
    } else if (result) {
      await gate.reload(); // a refused entry usually means the decision is missing: show the gate
    }
  }

  return (
    <Section
      title="General Register"
      description="The school’s register entry for this student’s record. Establishing an entry links the admission and GR numbers held at that time."
      actions={
        canManage ? (
          <Button onClick={() => void establish()} disabled={action.pending}>
            Establish register entry
          </Button>
        ) : undefined
      }
    >
      {notice && <Notice tone="success">{notice}</Notice>}
      <ActionError failure={action.failure} forbidden="Your permissions do not allow establishing register entries." />
      <ReadmissionGate student={student} resource={gate.resource} retry={gate.retry} onDecided={refresh} />
      <ResourceView resource={resource} onRetry={retry} label="Loading register entries">
        {(data) =>
          data.items.length === 0 ? (
            <EmptyState title="No register entry">
              {canManage ? "Establish the register entry when the student is admitted to the register." : "This student has no General Register entry yet."}
            </EmptyState>
          ) : (
            <DataTable
              label="General Register entries"
              rows={data.items}
              rowKey={(e) => e.id}
              columns={[
                { header: "Registered on", nowrap: true, cell: (e) => formatDate(e.registered_on) },
                { header: "Admission number", cell: (e) => <span className="font-mono">{e.admission_number ?? "—"}</span> },
                { header: "GR number", cell: (e) => <span className="font-mono">{e.gr_number ?? "—"}</span> },
                {
                  header: "Status",
                  cell: (e) => (
                    <span className="flex flex-wrap gap-1">
                      <Badge tone={e.status === "ACTIVE" ? "green" : "grey"}>{e.status === "ACTIVE" ? "Active" : e.status === "WITHDRAWN" ? "Withdrawn" : "Transferred"}</Badge>
                      {e.finalized && <Badge tone="blue">Finalized</Badge>}
                      {e.readmission_rule && <Badge tone="amber">Readmission: {e.readmission_rule === "REUSE_PREVIOUS" ? "earlier GR reused" : "new GR issued"}</Badge>}
                    </span>
                  ),
                },
                {
                  header: "Actions",
                  cell: (e) =>
                    canManage && !e.finalized && e.status !== "ACTIVE" ? <Button onClick={() => setFinalize(e)}>Finalize</Button> : null,
                },
              ]}
            />
          )
        }
      </ResourceView>
      {finalize && (
        <ConfirmDialog
          title="Finalize register entry"
          confirmLabel="Finalize entry"
          action={() => finalizeRegisterEntry(trust.id, schoolId, student.id, finalize.id, finalize.row_version)}
          forbidden="Your permissions do not allow finalizing register entries."
          onDone={() => {
            setFinalize(null);
            setNotice("Register entry finalized.");
            void refresh();
          }}
          onClose={() => setFinalize(null)}
          onConflict={() => void refresh()}
        >
          <p className="text-sm text-secondary">Only an entry that has a recorded exit can be finalized. A finalized entry is the school’s settled record: the server refuses any later change to the numbers it holds.</p>
        </ConfirmDialog>
      )}
    </Section>
  );
}

const STATE_COPY: Record<string, string> = {
  NOT_A_READMISSION: "This is not a returning student, so no readmission decision applies.",
  NOT_APPLICABLE: "The earlier register entry held no GR number, so no readmission decision applies.",
};

/**
 * The readmission gate (STU-019). The school's rule for a returning student's GR number is set by the school, never
 * assumed here. With no rule, an authorized person decides each case with a reason and the basis for it; the entry
 * cannot be established until then. Reusable wherever a lifecycle step needs the same decision.
 */
export function ReadmissionGate({
  student,
  resource,
  retry,
  onDecided,
}: {
  student: SectionProps["student"];
  resource: Resource<ReadmissionEvaluation>;
  retry: () => void;
  onDecided: () => Promise<void>;
}) {
  const { can } = useStudentScope();
  const canDecide = can(NUMBER_PERM.registerDecide) && student.record_status === "ACTIVE";
  const [open, setOpen] = useState(false);

  return (
    <ResourceView resource={resource} onRetry={retry} label="Checking readmission rules">
      {(evaluation) => {
        if (evaluation.state in STATE_COPY) return null;
        return (
          <div className="mb-4 space-y-2" data-testid="readmission-gate">
            {evaluation.state === "DECISION_REQUIRED" && (
              <Notice tone="warning">
                <strong>A decision is required.</strong> This student held GR number {evaluation.previous_gr_number ?? "—"} before and this school has no standing rule for a
                returning student. The register entry cannot be established until an authorized person decides whether that GR number is reused or a new one is
                issued.
                {canDecide ? (
                  <Button className="mt-2 block" onClick={() => setOpen(true)}>
                    Record decision
                  </Button>
                ) : (
                  <span className="mt-1 block text-sm">Your permissions do not include deciding this. Ask a person who may record register decisions.</span>
                )}
              </Notice>
            )}
            {evaluation.state === "RESOLVED_BY_POLICY" && (
              <Notice tone="info">
                Returning student: the school’s rule applies —{" "}
                <strong>{evaluation.resolved_rule === "REUSE_PREVIOUS" ? "the earlier GR number is reused" : "a new GR number is issued"}</strong>
                {evaluation.policy ? ` (basis: ${evaluation.policy.basis_reference})` : ""}.
              </Notice>
            )}
            {evaluation.state === "RESOLVED_BY_DECISION" && evaluation.decision && (
              <Notice tone="info">
                Returning student: a recorded decision applies —{" "}
                <strong>{evaluation.decision.decision === "REUSE_PREVIOUS" ? "the earlier GR number is reused" : "a new GR number is issued"}</strong>. Reason:{" "}
                {evaluation.decision.reason}. Basis: {evaluation.decision.basis_reference}.
              </Notice>
            )}
            <DecisionHistory student={student} refreshKey={evaluation.state} />
            {open && evaluation.previous_entry_id !== null && (
              <DecisionDialog
                student={student}
                evaluation={evaluation}
                previousEntryId={evaluation.previous_entry_id}
                onClose={() => setOpen(false)}
                onDone={() => {
                  setOpen(false);
                  void onDecided();
                }}
              />
            )}
          </div>
        );
      }}
    </ResourceView>
  );
}

function DecisionHistory({ student, refreshKey }: { student: SectionProps["student"]; refreshKey: string }) {
  const { trust, schoolId } = useStudentScope();
  const { resource } = useResource(() => listReadmissionDecisions(trust.id, schoolId, student.id), `decisions-${trust.id}-${schoolId}-${student.id}-${refreshKey}`);
  if (resource.state !== "ready" || resource.data.items.length === 0) return null;
  return (
    <DataTable
      label="Readmission decisions"
      rows={resource.data.items}
      rowKey={(d) => d.id}
      columns={[
        { header: "Decided", nowrap: true, cell: (d) => formatDate(d.created_at) },
        { header: "Outcome", cell: (d) => (d.decision === "REUSE_PREVIOUS" ? "Earlier GR reused" : "New GR issued") },
        { header: "Reason", cell: (d) => d.reason },
        { header: "Basis", cell: (d) => d.basis_reference },
        { header: "Status", cell: (d) => <Badge tone={d.consumed_by_entry_id ? "grey" : "green"}>{d.consumed_by_entry_id ? "Applied" : "Waiting to apply"}</Badge> },
      ]}
    />
  );
}

function DecisionDialog({
  student,
  evaluation,
  previousEntryId,
  onClose,
  onDone,
}: {
  student: SectionProps["student"];
  evaluation: ReadmissionEvaluation;
  previousEntryId: number;
  onClose: () => void;
  onDone: () => void;
}) {
  const { trust, schoolId } = useStudentScope();
  const action = useAction();
  const [decision, setDecision] = useState<"" | "REUSE_PREVIOUS" | "ALLOCATE_NEW">("");
  const [reason, setReason] = useState("");
  const [basis, setBasis] = useState("");
  const [errors, setErrors] = useState<{ decision?: string; reason?: string; basis?: string }>({});

  async function submit() {
    const next: typeof errors = {};
    if (!decision) next.decision = "Choose the outcome.";
    if (!reason.trim()) next.reason = "Give the reason for this decision.";
    if (!basis.trim()) next.basis = "Name the circular, board rule or resolution this rests on.";
    setErrors(next);
    if (Object.keys(next).length || !decision) return;
    const result = await action.run(() =>
      decideReadmission(trust.id, schoolId, student.id, { previous_entry_id: previousEntryId, decision, reason: reason.trim(), basis_reference: basis.trim() }),
    );
    if (result?.ok) onDone();
  }

  return (
    <FormDialog title="Readmission decision" submitLabel="Record decision" pending={action.pending} onSubmit={() => void submit()} onClose={onClose}>
      <p className="text-sm text-secondary">
        Earlier GR number: <span className="font-mono">{evaluation.previous_gr_number ?? "—"}</span>
        {evaluation.previous_admission_number ? <> · earlier admission number: <span className="font-mono">{evaluation.previous_admission_number}</span></> : null}. The decision
        is recorded with your name, the reason and the basis, and is used once, for this readmission.
      </p>
      <FormField label="Outcome" error={errors.decision}>
        {(props) => (
          <Select {...props} value={decision} onChange={(e) => setDecision(e.target.value as typeof decision)}>
            <option value="">Choose…</option>
            <option value="REUSE_PREVIOUS">Reuse the earlier GR number</option>
            <option value="ALLOCATE_NEW">Issue a new GR number</option>
          </Select>
        )}
      </FormField>
      <FormField label="Reason" error={errors.reason}>
        {(props) => <Textarea {...props} rows={2} maxLength={500} value={reason} onChange={(e) => setReason(e.target.value)} />}
      </FormField>
      <FormField label="Basis (circular, rule or resolution)" error={errors.basis}>
        {(props) => <Input {...props} value={basis} maxLength={240} onChange={(e) => setBasis(e.target.value)} />}
      </FormField>
      <ActionError failure={action.failure} forbidden="Your permissions do not allow recording register decisions." />
    </FormDialog>
  );
}


