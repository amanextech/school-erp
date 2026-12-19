"use client";

import Link from "next/link";
import { useState } from "react";

import { ActionError, ResourceView, useAction } from "@/components/api-states";
import { Badge, Button, DataTable, FormDialog, FormField, Input, Notice, Section, Textarea, linkClass } from "@/design-system";
import {
  correctIdentity,
  listIdentityVersions,
  scanForDuplicates,
  type DuplicateCase,
  type IdentityCorrection,
} from "@/lib/api/students";
import { formatDate, formatDateTime, todayAtInstitution } from "@/lib/format";
import { useResource } from "@/lib/use-resource";

import { PERM, failureText, useStudentScope } from "./common";
import type { SectionProps } from "./student-profile";

const KIND: Record<string, string> = { INITIAL: "First record", CORRECTION: "Correction" };

export function IdentitySection({ student, reload }: SectionProps) {
  const { trust, schoolId, base, can } = useStudentScope();
  const [dialog, setDialog] = useState(false);
  const [notice, setNotice] = useState<string | null>(null);
  const [version, setVersion] = useState(0);
  const { resource, retry } = useResource(
    () => listIdentityVersions(trust.id, schoolId, student.id),
    `identity-${trust.id}-${schoolId}-${student.id}-${student.identity.version_number}-${version}`,
  );
  const canCorrect = can(PERM.identityCorrect) && student.record_status === "ACTIVE";
  const scan = useAction();
  const [found, setFound] = useState<DuplicateCase[] | null>(null);
  const canReview = can(PERM.duplicateReview);

  async function runScan() {
    const result = await scan.run(() => scanForDuplicates(trust.id, schoolId, student.id));
    if (result?.ok) setFound(result.data.items);
  }

  return (
    <div className="space-y-6">
      <Section
        title="Identity history"
        description={`Student ID ${student.id} never changes. A correction adds a new version and keeps the old ones.`}
        actions={canCorrect ? <Button onClick={() => setDialog(true)}>Correct identity</Button> : undefined}
      >
        {notice && <Notice tone="success">{notice}</Notice>}
        <ResourceView resource={resource} onRetry={retry} label="Loading identity history">
          {(data) => (
            <DataTable
              label="Identity versions"
              rows={[...data.items].sort((a, b) => b.version_number - a.version_number)}
              rowKey={(v) => v.version_number}
              columns={[
                {
                  header: "Version",
                  nowrap: true,
                  cell: (v) => (
                    <span className="flex flex-wrap gap-1">
                      v{v.version_number}
                      {v.superseded_at === null && <Badge tone="green">Current</Badge>}
                    </span>
                  ),
                },
                { header: "Name", cell: (v) => v.full_name },
                { header: "Date of birth", nowrap: true, cell: (v) => (v.date_of_birth ? formatDate(v.date_of_birth) : "—") },
                { header: "Change", cell: (v) => KIND[v.change_kind] ?? v.change_kind },
                { header: "Reason", cell: (v) => v.correction_reason ?? "—" },
                { header: "From", nowrap: true, cell: (v) => formatDateTime(v.valid_from) },
              ]}
            />
          )}
        </ResourceView>
      </Section>

      {canReview && (
        <Section
          title="Duplicate check"
          description="Looks for other students at this school with the same name and, where known, date of birth. It only opens cases for review; students are never merged or deleted."
          actions={
            <Button onClick={() => void runScan()} disabled={scan.pending}>
              {scan.pending ? "Checking…" : "Check for duplicates"}
            </Button>
          }
        >
          {scan.failure && <Notice tone="error">{failureText(scan.failure)}</Notice>}
          {found && found.length === 0 && <Notice tone="success">No new duplicate cases were opened for this student.</Notice>}
          {found && found.length > 0 && (
            <Notice tone="warning">
              {found.length} possible duplicate case{found.length === 1 ? "" : "s"} opened.{" "}
              <Link className={linkClass} href={`${base}/duplicates`}>
                Review duplicate cases
              </Link>
            </Notice>
          )}
        </Section>
      )}
      {dialog && (
        <CorrectionDialog
          student={student}
          onClose={() => setDialog(false)}
          onDone={async () => {
            setDialog(false);
            setNotice("Identity corrected. The earlier version is kept in the history.");
            setVersion((v) => v + 1);
            await reload();
          }}
          onStale={() => void reload()}
        />
      )}
    </div>
  );
}

function CorrectionDialog({
  student,
  onClose,
  onDone,
  onStale,
}: {
  student: SectionProps["student"];
  onClose: () => void;
  onDone: () => void;
  onStale: () => void;
}) {
  const { trust, schoolId } = useStudentScope();
  const identity = student.identity;
  const action = useAction();
  const [full, setFull] = useState(identity.full_name);
  const [given, setGiven] = useState(identity.given_name ?? "");
  const [family, setFamily] = useState(identity.family_name ?? "");
  const [preferred, setPreferred] = useState(identity.preferred_name ?? "");
  const [dob, setDob] = useState(identity.date_of_birth ?? "");
  const [reason, setReason] = useState("");
  const [errors, setErrors] = useState<{ full?: string; dob?: string; reason?: string; none?: string }>({});

  async function submit() {
    const body: IdentityCorrection = { expected_version_number: identity.version_number, reason: reason.trim() };
    if (full.trim() !== identity.full_name) body.full_name = full.trim();
    if (given.trim() !== (identity.given_name ?? "")) body.given_name = given.trim() || null;
    if (family.trim() !== (identity.family_name ?? "")) body.family_name = family.trim() || null;
    if (preferred.trim() !== (identity.preferred_name ?? "")) body.preferred_name = preferred.trim() || null;
    if (dob !== (identity.date_of_birth ?? "")) body.date_of_birth = dob || null;
    const changed = Object.keys(body).length > 2;
    const next: typeof errors = {};
    if (!full.trim()) next.full = "The full name cannot be empty.";
    if (dob && dob > todayAtInstitution()) next.dob = "The date of birth cannot be in the future.";
    if (!reason.trim()) next.reason = "A reason is required for every correction.";
    if (!changed) next.none = "Change at least one detail to record a correction.";
    setErrors(next);
    if (Object.keys(next).length > 0) return;
    const result = await action.run(() => correctIdentity(trust.id, schoolId, student.id, body));
    if (result?.ok) onDone();
  }

  return (
    <FormDialog title="Correct identity" submitLabel="Record correction" pending={action.pending} onSubmit={() => void submit()} onClose={onClose}>
      <Notice tone="info">The permanent Student ID {student.id} stays the same. The current identity becomes history.</Notice>
      <FormField label="Full name" error={errors.full}>
        {(props) => <Input {...props} value={full} maxLength={160} onChange={(e) => setFull(e.target.value)} />}
      </FormField>
      <div className="grid gap-3 sm:grid-cols-2">
        <FormField label="Given name" optional>
          {(props) => <Input {...props} value={given} maxLength={100} onChange={(e) => setGiven(e.target.value)} />}
        </FormField>
        <FormField label="Family name" optional>
          {(props) => <Input {...props} value={family} maxLength={100} onChange={(e) => setFamily(e.target.value)} />}
        </FormField>
        <FormField label="Preferred name" optional>
          {(props) => <Input {...props} value={preferred} maxLength={100} onChange={(e) => setPreferred(e.target.value)} />}
        </FormField>
        <FormField label="Date of birth" optional error={errors.dob}>
          {(props) => <Input {...props} type="date" value={dob} max={todayAtInstitution()} onChange={(e) => setDob(e.target.value)} />}
        </FormField>
      </div>
      <FormField label="Reason for the correction" error={errors.reason}>
        {(props) => <Textarea {...props} rows={3} maxLength={500} value={reason} onChange={(e) => setReason(e.target.value)} />}
      </FormField>
      {errors.none && <Notice tone="info">{errors.none}</Notice>}
      <ActionError failure={action.failure} forbidden="Your permissions do not allow correcting identities." onReload={onStale} />
    </FormDialog>
  );
}
