"use client";

import Link from "next/link";
import { useRouter } from "next/navigation";
import { useState } from "react";

import { ActionError, useAction } from "@/components/api-states";
import { Button, FormField, Input, Notice, Section, Textarea, linkClass } from "@/design-system";
import { checkDuplicates, createStudent, type DuplicateCandidate } from "@/lib/api/students";
import { todayAtInstitution } from "@/lib/format";

import { NotPermitted, PERM, useStudentScope } from "./common";

type Errors = { full_name?: string; date_of_birth?: string; reason?: string };

export function StudentCreate() {
  const { trust, schoolId, valid, base, can } = useStudentScope();
  const router = useRouter();
  const action = useAction();
  const [full, setFull] = useState("");
  const [given, setGiven] = useState("");
  const [family, setFamily] = useState("");
  const [preferred, setPreferred] = useState("");
  const [dob, setDob] = useState("");
  const [errors, setErrors] = useState<Errors>({});
  const [candidates, setCandidates] = useState<DuplicateCandidate[] | null>(null);
  const [reason, setReason] = useState("");
  const [created, setCreated] = useState<number | null>(null);

  if (!valid || !can(PERM.manage)) {
    return <NotPermitted>Your permissions for this school do not include registering students.</NotPermitted>;
  }
  const canReview = can(PERM.duplicateReview);

  function body(withReason: boolean) {
    return {
      full_name: full.trim(),
      given_name: given.trim() || null,
      family_name: family.trim() || null,
      preferred_name: preferred.trim() || null,
      date_of_birth: dob || null,
      ...(withReason ? { duplicate_acknowledgement_reason: reason.trim() } : {}),
    };
  }

  function validate(withReason: boolean): boolean {
    const next: Errors = {};
    if (!full.trim()) next.full_name = "Enter the student’s full name.";
    if (dob && dob > todayAtInstitution()) next.date_of_birth = "The date of birth cannot be in the future.";
    if (withReason && !reason.trim()) next.reason = "Explain why this is a different student.";
    setErrors(next);
    return Object.keys(next).length === 0;
  }

  /** Create once. A refusal for a possible duplicate turns into the review step. */
  async function create(withReason: boolean) {
    const result = await action.run(() => createStudent(trust.id, schoolId, body(withReason)));
    if (!result) return;
    if (result.ok) {
      setCreated(result.data.id);
      router.push(`${base}/${result.data.id}?created=1`);
    } else if (result.kind === "conflict" && !withReason) {
      await review();
    }
  }

  async function review() {
    const found = await checkDuplicates(trust.id, schoolId, { full_name: full.trim(), date_of_birth: dob || null });
    if (found.ok) setCandidates(found.data.candidates);
  }

  async function submit(withReason = false) {
    if (!validate(withReason)) return;
    if (candidates === null) {
      // Screen first so the person sees the candidates before anything is saved.
      const found = await action.run(() =>
        checkDuplicates(trust.id, schoolId, { full_name: full.trim(), date_of_birth: dob || null }),
      );
      if (!found?.ok) return;
      if (found.data.candidates.length > 0) {
        setCandidates(found.data.candidates);
        return;
      }
    }
    await create(withReason);
  }

  const editing = (setter: (value: string) => void) => (value: string) => {
    setter(value);
    // Changing the details means the screening no longer describes this student.
    setCandidates(null);
    setReason("");
  };

  return (
    <div className="space-y-4">
      <Section
        title="Register a student"
        description="Creates the student’s permanent record at this school. Admission and GR numbers are issued separately."
      >
        <form
          noValidate
          className="space-y-4 rounded-card border border-line bg-surface p-4 sm:p-6"
          aria-label="Register a student"
          onSubmit={(event) => {
            event.preventDefault();
            void submit(false);
          }}
        >
          <div className="grid gap-3 sm:grid-cols-2">
            <FormField label="Full name" error={errors.full_name}>
              {(props) => <Input {...props} value={full} maxLength={160} onChange={(e) => editing(setFull)(e.target.value)} />}
            </FormField>
            <FormField label="Date of birth" optional error={errors.date_of_birth} hint="Leave blank if it is not known yet.">
              {(props) => <Input {...props} type="date" value={dob} max={todayAtInstitution()} onChange={(e) => editing(setDob)(e.target.value)} />}
            </FormField>
            <FormField label="Given name" optional>
              {(props) => <Input {...props} value={given} maxLength={100} onChange={(e) => setGiven(e.target.value)} />}
            </FormField>
            <FormField label="Family name" optional>
              {(props) => <Input {...props} value={family} maxLength={100} onChange={(e) => setFamily(e.target.value)} />}
            </FormField>
            <FormField label="Preferred name" optional>
              {(props) => <Input {...props} value={preferred} maxLength={100} onChange={(e) => setPreferred(e.target.value)} />}
            </FormField>
          </div>

          {candidates && candidates.length > 0 && (
            <div className="space-y-3" aria-live="polite">
              <Notice tone="warning">
                Possible duplicates were found at this school. Nothing has been saved. Check them before continuing; a
                duplicate is never merged automatically.
              </Notice>
              <ul className="space-y-2" aria-label="Possible duplicate students">
                {candidates.map((c) => (
                  <li key={c.student_id} className="rounded-control border border-line bg-surface-muted p-3 text-sm">
                    <span className="font-semibold text-heading">{c.name}</span>
                    <span className="ml-2 text-secondary">
                      Student ID {c.student_id} ·{" "}
                      {c.basis === "DOB_AND_NAME" ? "same name and date of birth" : "same name"} ·{" "}
                      {c.masked ? "details masked" : c.date_of_birth ? `born ${c.date_of_birth}` : "no date of birth"}
                      {c.masked && c.birth_year ? ` (${c.birth_year})` : ""}
                    </span>
                    {!c.masked && (
                      <Link className={`${linkClass} ml-2`} href={`${base}/${c.student_id}`}>
                        Open profile
                      </Link>
                    )}
                  </li>
                ))}
              </ul>
              {canReview ? (
                <>
                  <FormField label="Why is this a different student?" error={errors.reason}>
                    {(props) => <Textarea {...props} rows={3} maxLength={500} value={reason} onChange={(e) => setReason(e.target.value)} />}
                  </FormField>
                  <Button variant="primary" disabled={action.pending} onClick={() => void submit(true)}>
                    {action.pending ? "Working…" : "Register as a different student"}
                  </Button>
                </>
              ) : (
                <Notice tone="info">
                  Registering a student who may already exist needs duplicate-review permission. Ask a colleague who holds
                  it, or open the existing record above.
                </Notice>
              )}
            </div>
          )}
          {candidates && candidates.length === 0 && (
            <Notice tone="info">No duplicates were found now. Submit again to register the student.</Notice>
          )}

          <ActionError failure={action.failure} forbidden="Your permissions for this school do not include registering students." />
          {created !== null && <Notice tone="success">Student created. Student ID {created}. Opening the profile…</Notice>}

          <div className="flex flex-wrap gap-2">
            {!(candidates && candidates.length > 0) && (
              <Button type="submit" variant="primary" disabled={action.pending || created !== null}>
                {action.pending ? "Working…" : "Register student"}
              </Button>
            )}
            <Link className={`${linkClass} inline-flex min-h-10 items-center`} href={base}>
              Back to students
            </Link>
          </div>
        </form>
      </Section>
    </div>
  );
}
