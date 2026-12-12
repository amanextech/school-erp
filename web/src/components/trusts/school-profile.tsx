"use client";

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

import { useTrust } from "./trust-shell";

export function SchoolProfile({ schoolId: propSchoolId }: { schoolId?: number } = {}) {
  const params = useParams<{ schoolId?: string }>();
  const schoolId = propSchoolId ?? Number(params.schoolId);
  const { trust, selectedSchool } = useTrust();
  const { can } = useAccess(trust.id);
  const [editing, setEditing] = useState(false);
  const [saved, setSaved] = useState(false);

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
      <ResourceView resource={resource} onRetry={retry} label="Loading school profile">
        {(school) => (
          <>
            <Section
              title={school.display_name}
              description={`School profile under ${trust.display_name}`}
              actions={
                canManageSchool ? (
                  <Button variant="primary" onClick={() => { setSaved(false); setEditing(true); }}>
                    Edit profile
                  </Button>
                ) : undefined
              }
            >
              <DetailList
                items={[
                  ["Display name", school.display_name],
                  ["Legal name", school.legal_name],
                  ["School code", school.school_code],
                  ["Parent Trust", trust.display_name],
                  ["Status", <StatusBadge key="status" status={school.status} />],
                  ["Contact email", school.contact_email ?? "Not provided"],
                  ["Contact phone", school.contact_phone ?? "Not provided"],
                  ["Contact address", school.contact_address ?? "Not provided"],
                ]}
              />
            </Section>

            <Section title="Governance & Record Metadata">
              <p className="text-sm text-secondary">
                School code and active/inactive lifecycle status are controlled at Trust level.
                Last updated {formatDateTime(school.updated_at)} (School ID {school.id}, record version{" "}
                {school.row_version}).
              </p>
            </Section>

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
