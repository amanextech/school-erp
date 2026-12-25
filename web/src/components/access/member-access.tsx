"use client";

/** One person's individual access in one place (RBAC-028). */

import Link from "next/link";
import { useState } from "react";

import { FormField, Notice, PanelTabs, Section, Select, TabPanel, linkClass } from "@/design-system";
import type { Role, RoleAssignment } from "@/lib/api/organizations";
import { pageSchools } from "@/lib/api/organizations";
import { useAccess } from "@/lib/session";
import { useResource } from "@/lib/use-resource";

import { TeachingAssignments } from "../teaching/assignments";
import { RecordAccessPanel } from "../teaching/record-access";
import { EffectiveAccessView } from "./effective-access";
import { PersonalOverrides } from "./overrides";

type Tab = "effective" | "personal" | "teaching";

export function MemberAccess({
  organizationId,
  membershipId,
  personName,
  schoolId,
  assignments,
  roles,
  version,
  onChanged,
}: {
  organizationId: number;
  membershipId: number;
  personName: string;
  /** Set in a School workspace. */
  schoolId?: number;
  assignments: RoleAssignment[];
  roles: Role[];
  version: number;
  onChanged: () => void;
}) {
  const { can, canSomewhere } = useAccess(organizationId);
  const [tab, setTab] = useState<Tab>("effective");
  const [chosen, setChosen] = useState("");
  const listSchools = schoolId === undefined && canSomewhere("school.view");
  const list = useResource(
    () =>
      listSchools
        ? pageSchools(organizationId, 100, 0)
        : Promise.resolve({ ok: true as const, data: { items: [], total: 0, limit: 0, offset: 0 } }),
    `access-schools-${organizationId}-${listSchools}`,
  );
  const items = list.resource.state === "ready" ? list.resource.data.items : [];
  const schools = new Map<number, string>(
    schoolId !== undefined ? [[schoolId, "This School"]] : items.map((s) => [s.id, s.display_name]),
  );
  const school = schoolId ?? (chosen ? Number(chosen) : undefined);

  return (
    <Section title="Individual access" description="What this person can do, and changes that apply to them alone.">
      {schoolId === undefined && schools.size > 0 && (
        <div className="max-w-sm">
          <FormField label="School context" hint="Teaching and record access belong to one School.">
            {(props) => (
              <Select {...props} value={chosen} onChange={(e) => setChosen(e.target.value)}>
                <option value="">Whole Trust</option>
                {[...schools].map(([id, name]) => (
                  <option key={id} value={id}>
                    {name}
                  </option>
                ))}
              </Select>
            )}
          </FormField>
        </div>
      )}
      <PanelTabs
        label="Individual access sections"
        idPrefix="member-access"
        tabs={[
          { id: "effective", label: "Effective access" },
          { id: "personal", label: "Additions and restrictions" },
          { id: "teaching", label: "Teaching and records" },
        ]}
        value={tab}
        onChange={setTab}
      />
      <TabPanel idPrefix="member-access" id={tab}>
        {tab === "effective" && (
          <EffectiveAccessView
            organizationId={organizationId}
            membershipId={membershipId}
            schoolId={school}
            schools={schools}
            assignments={assignments}
            roles={roles}
            version={version}
          />
        )}
        {tab === "personal" && (
          <PersonalOverrides
            organizationId={organizationId}
            membershipId={membershipId}
            personName={personName}
            schoolId={schoolId}
            schools={schools}
            onChanged={onChanged}
          />
        )}
        {tab === "teaching" &&
          (school === undefined ? (
            <Notice>Choose a School above to see teaching assignments and record access.</Notice>
          ) : (
            <div className="space-y-6">
              <TeachingAssignments organizationId={organizationId} schoolId={school} membershipId={membershipId} onChanged={onChanged} />
              <RecordAccessPanel organizationId={organizationId} schoolId={school} membershipId={membershipId} onChanged={onChanged} />
              {can("teaching_assignment.manage", school) && (
                <p className="text-sm">
                  <Link className={linkClass} href={`/trusts/${organizationId}/schools/${school}/teaching`}>
                    Open this School’s teaching administration
                  </Link>
                </p>
              )}
            </div>
          ))}
      </TabPanel>
    </Section>
  );
}
