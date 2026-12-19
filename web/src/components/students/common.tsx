"use client";

/**
 * Shared pieces of Student Management (STU-FE-001): the School scope, the permission codes the server
 * publishes (never invented here; they were read from the seeded catalogue) and the person form used
 * by guardians and emergency contacts. The server remains the authority on every action.
 */

import { useParams } from "next/navigation";
import { useState, type ReactNode } from "react";

import { useAction } from "@/components/api-states";
import { useTrust } from "@/components/trusts/trust-shell";
import { Button, EmptyState, FormField, Input, Notice, Select } from "@/design-system";
import type { ApiFailure } from "@/lib/api/client";
import { searchRelatedPersons, type PersonInput, type PersonSummary } from "@/lib/api/students";
import { useAccess } from "@/lib/session";

/** Seeded permission codes for Student Foundation. */
export const PERM = {
  view: "student.view",
  manage: "student.manage",
  sensitiveView: "student_sensitive.view",
  sensitiveManage: "student_sensitive.manage",
  identityCorrect: "student_identity.correct",
  duplicateReview: "student_duplicate.review",
  relationshipView: "student_relationship.view",
  relationshipManage: "student_relationship.manage",
  relationshipVerify: "student_relationship.verify",
  contactView: "student_relationship.contact_view",
  documentView: "student_document.view",
  documentManage: "student_document.manage",
  documentDownload: "student_document.download",
  documentVerify: "student_document.verify",
  academicSearch: "student_academic.search",
  identifierView: "student_identifier.view",
} as const;

export const studentsPath = (trustId: number, schoolId: number) => `/trusts/${trustId}/schools/${schoolId}/students`;

/** The Trust, the School in the address and what the signed-in person may do there. */
export function useStudentScope() {
  const params = useParams<{ schoolId?: string }>();
  const { trust } = useTrust();
  const access = useAccess(trust.id);
  const schoolId = Number(params.schoolId);
  const valid = Number.isSafeInteger(schoolId) && schoolId > 0;
  return {
    trust,
    schoolId,
    valid,
    base: studentsPath(trust.id, schoolId),
    can: (code: string) => valid && access.can(code, schoolId),
  };
}

export function NotPermitted({ children }: { children?: ReactNode }) {
  return (
    <EmptyState title="Not available to your account">
      {children ?? "Your permissions for this school do not include this. Ask a school administrator if you need it."}
    </EmptyState>
  );
}

/** A refusal or missing record, in words that do not reveal whether another record exists. */
export function failureText(failure: ApiFailure): string {
  if (failure.kind === "not_found") return "This student was not found in this school.";
  if (failure.kind === "forbidden") return "Your permissions for this school do not allow this.";
  return failure.message;
}

export const identityLine = (i: { full_name: string; given_name: string | null; family_name: string | null }) =>
  i.full_name || [i.given_name, i.family_name].filter(Boolean).join(" ");

export type PersonChoice =
  | { kind: "existing"; person: PersonSummary }
  | { kind: "new"; person: PersonInput };

const EMAIL = /^[^\s@]+@[^\s@]+\.[^\s@]+$/;

/**
 * Pick an existing related person (names only) or enter a new one. Linking an existing person avoids
 * a second record for the same person. Returns the choice once it is complete, else null.
 */
export function PersonPicker({
  organizationId,
  schoolId,
  canCreate,
  value,
  onChange,
  errors,
}: {
  organizationId: number;
  schoolId: number;
  canCreate: boolean;
  value: PersonChoice | null;
  onChange: (value: PersonChoice | null) => void;
  errors?: { name?: string; email?: string; choice?: string };
}) {
  const [mode, setMode] = useState<"existing" | "new">("existing");
  const [query, setQuery] = useState("");
  const [results, setResults] = useState<PersonSummary[] | null>(null);
  const [searchError, setSearchError] = useState<string | null>(null);
  const search = useAction();
  const [draft, setDraft] = useState<PersonInput>({ full_name: "", mobile_number: "", email: "", alternate_number: "" });

  function patch(next: Partial<PersonInput>) {
    const merged = { ...draft, ...next };
    setDraft(merged);
    onChange({ kind: "new", person: merged });
  }

  async function find() {
    setSearchError(null);
    const result = await search.run(() => searchRelatedPersons(organizationId, schoolId, query.trim(), 10, 0));
    if (result?.ok) setResults(result.data.items);
    else if (result) setSearchError(failureText(result));
  }

  return (
    <div className="space-y-3">
      {canCreate && (
        <FormField label="Person">
          {(props) => (
            <Select
              {...props}
              value={mode}
              onChange={(event) => {
                const next = event.target.value as "existing" | "new";
                setMode(next);
                onChange(next === "new" ? { kind: "new", person: draft } : null);
              }}
            >
              <option value="existing">Link an existing person</option>
              <option value="new">Add a new person</option>
            </Select>
          )}
        </FormField>
      )}
      {mode === "existing" ? (
        <div className="space-y-2">
          <FormField label="Find a person by name" error={errors?.choice}>
            {(props) => (
              <div className="flex flex-wrap gap-2">
                <Input
                  {...props}
                  className="min-w-0 flex-1"
                  value={query}
                  maxLength={100}
                  onChange={(event) => setQuery(event.target.value)}
                  onKeyDown={(event) => {
                    if (event.key === "Enter") {
                      event.preventDefault();
                      void find();
                    }
                  }}
                />
                <Button onClick={() => void find()} disabled={search.pending}>
                  Search
                </Button>
              </div>
            )}
          </FormField>
          {searchError && <Notice tone="error">{searchError}</Notice>}
          {results && results.length === 0 && (
            <Notice tone="info">
              No person matches that name.{canCreate ? " Choose “Add a new person” to record one." : ""}
            </Notice>
          )}
          {results && results.length > 0 && (
            <FormField label="Matching people" hint="Contact details are not shown in this list.">
              {(props) => (
                <Select
                  {...props}
                  value={value?.kind === "existing" ? String(value.person.id) : ""}
                  onChange={(event) => {
                    const found = results.find((item) => String(item.id) === event.target.value);
                    onChange(found ? { kind: "existing", person: found } : null);
                  }}
                >
                  <option value="">Choose a person</option>
                  {results.map((item) => (
                    <option key={item.id} value={item.id}>
                      {item.full_name}
                      {item.status === "ACTIVE" ? "" : ` (${item.status.toLowerCase()})`}
                    </option>
                  ))}
                </Select>
              )}
            </FormField>
          )}
        </div>
      ) : (
        <div className="grid gap-3 sm:grid-cols-2">
          <FormField label="Full name" error={errors?.name}>
            {(props) => (
              <Input {...props} value={draft.full_name} maxLength={160} onChange={(e) => patch({ full_name: e.target.value })} />
            )}
          </FormField>
          <FormField label="Mobile number" optional>
            {(props) => (
              <Input {...props} inputMode="tel" value={draft.mobile_number ?? ""} maxLength={32} onChange={(e) => patch({ mobile_number: e.target.value })} />
            )}
          </FormField>
          <FormField label="Email" optional error={errors?.email}>
            {(props) => (
              <Input {...props} type="email" value={draft.email ?? ""} maxLength={254} onChange={(e) => patch({ email: e.target.value })} />
            )}
          </FormField>
          <FormField label="Alternate number" optional>
            {(props) => (
              <Input {...props} inputMode="tel" value={draft.alternate_number ?? ""} maxLength={32} onChange={(e) => patch({ alternate_number: e.target.value })} />
            )}
          </FormField>
        </div>
      )}
    </div>
  );
}

/** Check a chosen person and turn it into the request's person fields. */
export function personRequest(choice: PersonChoice | null):
  | { ok: true; person_id: number | null; new_person: PersonInput | null }
  | { ok: false; errors: { name?: string; email?: string; choice?: string } } {
  if (!choice) return { ok: false, errors: { choice: "Search for a person and choose one, or add a new person." } };
  if (choice.kind === "existing") return { ok: true, person_id: choice.person.id, new_person: null };
  const name = choice.person.full_name.trim();
  const email = (choice.person.email ?? "").trim();
  const errors: { name?: string; email?: string } = {};
  if (!name) errors.name = "Enter the person’s full name.";
  if (email && !EMAIL.test(email)) errors.email = "Enter a valid email address.";
  if (errors.name || errors.email) return { ok: false, errors };
  const clean = (value: string | null | undefined) => (value?.trim() ? value.trim() : null);
  return {
    ok: true,
    person_id: null,
    new_person: {
      full_name: name,
      mobile_number: clean(choice.person.mobile_number),
      email: clean(choice.person.email),
      alternate_number: clean(choice.person.alternate_number),
      address: null,
    },
  };
}

/** Wording shared by the sections that show contact details. */
export function MaskingNotice({ visible }: { visible: boolean }) {
  if (visible) return null;
  return (
    <Notice tone="info">
      Contact details are masked for your role. Only people with contact-detail permission see full numbers and email addresses.
    </Notice>
  );
}

