"use client";

import Link from "next/link";
import { useParams } from "next/navigation";
import { useState } from "react";

import { ActionError, ResourceView, useAction } from "@/components/api-states";
import {
  Button,
  DetailList,
  FormDialog,
  FormField,
  Input,
  Notice,
  Section,
  StatusBadge,
  Textarea,
  linkClass,
} from "@/design-system";
import {
  getSchool,
  updateSchool,
  type School,
  type SchoolProfileChanges,
} from "@/lib/api/organizations";
import { formatDateTime } from "@/lib/format";
import { useAccess } from "@/lib/session";
import { useResource } from "@/lib/use-resource";

import { complianceLinks } from "@/components/school-compliance/compliance-links";

import { TimezoneNote } from "./common";
import { SchoolLifecycleDialog, takeLifecycleNotice, WorkingDayCheck } from "./school-lifecycle";
import { useTrust } from "./trust-shell";

export function SchoolProfile({ schoolId: propSchoolId }: { schoolId?: number } = {}) {
  const params = useParams<{ schoolId?: string }>();
  const schoolId = propSchoolId ?? Number(params.schoolId);
  const { trust, selectedSchool } = useTrust();
  const { can } = useAccess(trust.id);
  const [editing, setEditing] = useState(false);
  const [saved, setSaved] = useState(false);
  const [changing, setChanging] = useState(false);
  const [transitioned, setTransitioned] = useState<string | null>(() => {
    const done = takeLifecycleNotice();
    return done?.schoolId === schoolId ? (done.status === "ACTIVE" ? "School reactivated." : "School deactivated.") : null;
  });

  const { resource, reload, retry } = useResource(async () => {
    if (!Number.isSafeInteger(schoolId) || schoolId < 1) {
      return { ok: false as const, kind: "not_found" as const, message: "School address is not valid." };
    }
    return getSchool(trust.id, schoolId);
  }, `school-profile-${trust.id}-${schoolId}`);

  const canManageSchool = can("school.manage", schoolId);

  return (
    <div className="space-y-4">
      {saved && <Notice tone="success">School profile updated.</Notice>}
      {transitioned && <Notice tone="success">{transitioned}</Notice>}
      <ResourceView resource={resource} onRetry={retry} label="Loading school profile">
        {(school) => (
          <>
            <Section
              title={school.display_name}
              description={`School profile under ${trust.display_name}`}
              actions={
                <div className="flex flex-wrap gap-2">
                  {canManageSchool && (
                    <Button variant="primary" onClick={() => { setSaved(false); setEditing(true); }}>
                      Edit profile
                    </Button>
                  )}
                  {/* DEC-SCH-001: organization-level only, so no school is named. */}
                  {can("school.administer") && (
                    <Button
                      variant="secondary"
                      onClick={() => { setTransitioned(null); setChanging(true); }}
                    >
                      {school.status === "ACTIVE" ? "Deactivate school" : "Reactivate school"}
                    </Button>
                  )}
                </div>
              }
            >
              <DetailList
                items={[
                  ["Display name", school.display_name],
                  ["Legal name", school.legal_name],
                  ["School code", school.school_code],
                  ["Parent Trust", trust.display_name],
                  ["Status", <StatusBadge key="status" status={school.status} />],
                  ["Time zone", <TimezoneNote key="tz" bare zone={school.effective_timezone} />],
                  ["Contact email", school.contact_email ?? "Not provided"],
                  ["Contact phone", school.contact_phone ?? "Not provided"],
                  ["Contact address", school.contact_address ?? "Not provided"],
                ]}
              />
            </Section>

            {can("academic.view", schoolId) && (
              <Section title="Working day" description="The school’s own calendar answer for a date.">
                <WorkingDayCheck organizationId={trust.id} schoolId={school.id} zone={school.effective_timezone} />
              </Section>
            )}

            {can("academic.view", schoolId) && (
              <Section title="Academic setup" description="Academic boards, templates, academic years and calendars.">
                <Link className="font-medium text-heading underline underline-offset-2" href={`/trusts/${trust.id}/schools/${school.id}/academic-setup`}>
                  Open Academic Setup
                </Link>
              </Section>
            )}

            {(can("school_regulatory.view", schoolId) || can("document.view", schoolId)) && (
              <Section title="Regulatory and compliance" description="Statutory details, affiliations, recognition and compliance documents.">
                <ul className="space-y-1">
                  {complianceLinks(trust.id, school.id, (code) => can(code, schoolId)).map((link) => (
                    <li key={link.href}>
                      <Link className={linkClass} href={link.href}>
                        {link.label}
                      </Link>
                    </li>
                  ))}
                </ul>
              </Section>
            )}

            {can("student.view", schoolId) && (
              <Section title="Students" description="The School's student records, registers, imports, duplicate review and numbering.">
                <Link className={linkClass} href={`/trusts/${trust.id}/schools/${school.id}/students`}>
                  Open Student Management
                </Link>
              </Section>
            )}

            {(can("committee.view", schoolId) || can("branding.view", schoolId)) && (
              <Section title="Committees and presentation" description="School committees and their members, and how the School presents itself on documents.">
                <ul className="space-y-1">
                  {can("committee.view", schoolId) && (
                    <li>
                      <Link className={linkClass} href={`/trusts/${trust.id}/schools/${school.id}/committees`}>Committees and membership</Link>
                    </li>
                  )}
                  {can("branding.view", schoolId) && (
                    <li>
                      <Link className={linkClass} href={`/trusts/${trust.id}/schools/${school.id}/branding`}>School branding</Link>
                    </li>
                  )}
                </ul>
              </Section>
            )}

            <Section title="Governance & Record Metadata">
              <p className="text-sm text-secondary">
                School code is controlled at Trust level, and only Trust-level administrators can deactivate or reactivate a school.
                Last updated {formatDateTime(school.updated_at)} (School ID {school.id}, record version{" "}
                {school.row_version}).
              </p>
            </Section>

            {changing && (
              <SchoolLifecycleDialog
                organizationId={trust.id}
                school={school}
                onClose={() => setChanging(false)}
                onDone={async (updated) => {
                  setChanging(false);
                  await Promise.all([
                    reload(),
                    selectedSchool?.id === school.id ? selectedSchool.reload() : undefined,
                  ]);
                  setTransitioned(
                    updated.status === "ACTIVE" ? "School reactivated." : "School deactivated.",
                  );
                }}
              />
            )}

            {editing && (
              <EditSchoolProfileDialog
                organizationId={trust.id}
                school={school}
                onClose={() => setEditing(false)}
                onReload={async () => {
                  setEditing(false);
                  await reload();
                }}
                onSaved={async () => {
                  setEditing(false);
                  await Promise.all([
                    reload(),
                    selectedSchool?.id === school.id ? selectedSchool.reload() : undefined,
                  ]);
                  setSaved(true);
                }}
              />
            )}
          </>
        )}
      </ResourceView>
    </div>
  );
}

function EditSchoolProfileDialog({
  organizationId,
  school,
  onClose,
  onReload,
  onSaved,
}: {
  organizationId: number;
  school: School;
  onClose: () => void;
  onReload: () => Promise<void>;
  onSaved: () => Promise<void>;
}) {
  const [legalName, setLegalName] = useState(school.legal_name);
  const [displayName, setDisplayName] = useState(school.display_name);
  const [contactEmail, setContactEmail] = useState(school.contact_email ?? "");
  const [contactPhone, setContactPhone] = useState(school.contact_phone ?? "");
  const [contactAddress, setContactAddress] = useState(school.contact_address ?? "");
  const [validation, setValidation] = useState("");
  const { pending, failure, run } = useAction();

  async function submit() {
    if (!legalName.trim() || !displayName.trim()) {
      setValidation("Enter a display name and legal name.");
      return;
    }
    setValidation("");
    const changes: SchoolProfileChanges = {
      legal_name: legalName.trim(),
      display_name: displayName.trim(),
      contact_email: contactEmail.trim() || null,
      contact_phone: contactPhone.trim() || null,
      contact_address: contactAddress.trim() || null,
    };
    const res = await run(() =>
      updateSchool(organizationId, school.id, school.row_version, changes),
    );
    if (res?.ok) await onSaved();
  }

  return (
    <FormDialog
      title="Edit School Profile"
      onClose={onClose}
      onSubmit={submit}
      submitLabel={pending ? "Saving…" : "Save changes"}
      pending={pending}
    >
      <p className="text-sm text-secondary">
        Update permitted operational profile and contact details. School code and status are Trust-controlled.
      </p>
      {validation && <Notice tone="error">{validation}</Notice>}
      <ActionError failure={failure} onReload={() => void onReload()} />
      <FormField label="Display name">
        {(props) => (
          <Input
            {...props}
            required
            maxLength={200}
            value={displayName}
            onChange={(e) => setDisplayName(e.target.value)}
          />
        )}
      </FormField>
      <FormField label="Legal name">
        {(props) => (
          <Input
            {...props}
            required
            maxLength={200}
            value={legalName}
            onChange={(e) => setLegalName(e.target.value)}
          />
        )}
      </FormField>
      <FormField label="Contact email">
        {(props) => (
          <Input
            {...props}
            type="email"
            maxLength={254}
            value={contactEmail}
            onChange={(e) => setContactEmail(e.target.value)}
          />
        )}
      </FormField>
      <FormField label="Contact phone">
        {(props) => (
          <Input
            {...props}
            maxLength={32}
            value={contactPhone}
            onChange={(e) => setContactPhone(e.target.value)}
          />
        )}
      </FormField>
      <FormField label="Contact address">
        {(props) => (
          <Textarea
            {...props}
            rows={3}
            maxLength={500}
            value={contactAddress}
            onChange={(e) => setContactAddress(e.target.value)}
          />
        )}
      </FormField>
    </FormDialog>
  );
}
