"use client";

import { FormField, Select } from "@/design-system";
import { listResponsibleOfficers } from "@/lib/api/school-documents";
import { useResource } from "@/lib/use-resource";

import { useSchoolCompliance } from "./compliance-common";

export const officerName = (name: string | null | undefined, membershipId: number) =>
  name || `Name not recorded (member ${membershipId})`;

/** Names come from the server, which also decides who may be assigned. No contact details. */
export function OfficerField({
  value,
  current,
  onChange,
}: {
  value: string;
  /** Name of the officer already on the record, who may no longer be assignable. */
  current?: string | null;
  onChange: (value: string) => void;
}) {
  const { orgId, schoolId } = useSchoolCompliance();
  const officers = useResource(() => listResponsibleOfficers(orgId, schoolId), `officers-${orgId}-${schoolId}`);
  const rows = officers.resource.state === "ready" ? officers.resource.data.items : [];
  const kept = value && !rows.some((m) => String(m.membership_id) === value);
  return (
    <FormField label="Responsible officer" optional hint="The person who looks after its renewal.">
      {(props) => (
        <Select {...props} value={value} onChange={(e) => onChange(e.target.value)}>
          <option value="">{officers.resource.state === "loading" ? "Loading…" : "Not assigned"}</option>
          {kept && <option value={value}>{officerName(current, Number(value))}</option>}
          {rows.map((m) => (
            <option key={m.membership_id} value={m.membership_id}>
              {officerName(m.display_name, m.membership_id)}
            </option>
          ))}
        </Select>
      )}
    </FormField>
  );
}
