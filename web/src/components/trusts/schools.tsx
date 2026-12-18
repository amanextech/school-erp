"use client";

import Link from "next/link";
import { useState } from "react";

import { ActionError, ResourceView, useAction } from "@/components/api-states";
import {
  Button,
  DataTable,
  DetailList,
  EmptyState,
  FormDialog,
  FormField,
  Input,
  Notice,
  Pagination,
  Section,
  StatusBadge,
} from "@/design-system";
import { createSchool, pageSchools, type School } from "@/lib/api/organizations";
import { useAccess } from "@/lib/session";
import { useResource } from "@/lib/use-resource";

import { TimezoneNote } from "./common";
import { SchoolLifecycleDialog, takeLifecycleNotice } from "./school-lifecycle";
import { useTrust } from "./trust-shell";

const LIMIT = 25;

/** The organization's schools: a list for a Trust, the one school of a standalone school. */
export function Schools() {
  const { trust } = useTrust();
  const { can } = useAccess(trust.id);
  const standalone = trust.organization_type === "STANDALONE_SCHOOL";
  const [offset, setOffset] = useState(0);
  const [adding, setAdding] = useState(false);
  const [added, setAdded] = useState<{ id: number; name: string } | null>(null);
  const [changing, setChanging] = useState<School | null>(null);
  const [changed, setChanged] = useState<string | null>(() => {
    const done = takeLifecycleNotice();
    return done ? `${done.name} ${done.status === "ACTIVE" ? "reactivated" : "deactivated"}.` : null;
  });
  const { resource, reload, retry } = useResource(
    () => pageSchools(trust.id, LIMIT, offset),
    `schools-${trust.id}-${offset}`,
  );

  return (
    <div className="space-y-4">
      {added && (
        <Notice tone="success">
          {added.name} was added.{" "}
          <Link href={`/trusts/${trust.id}/schools/${added.id}`} className="font-semibold underline">
            Open its profile
          </Link>{" "}
          to continue setting it up.
        </Notice>
      )}
      {changed && <Notice tone="success">{changed}</Notice>}
      <Section
        title={standalone ? "School" : "Schools"}
        description={
          standalone
            ? "A standalone school has exactly one school. It cannot have more."
            : "The schools this Trust runs."
        }
        actions={
          !standalone && can("school.manage") ? (
            <Button variant="primary" onClick={() => setAdding(true)}>
              Add a school
            </Button>
          ) : undefined
        }
      >
        <ResourceView resource={resource} onRetry={retry} label="Loading schools">
          {(page) =>
            page.items.length === 0 ? (
              <EmptyState title="No schools yet">
                {standalone
                  ? "This school has not been created. Onboarding may not have finished."
                  : "Add the first school of this Trust."}
              </EmptyState>
            ) : standalone ? (
              <SchoolCard school={page.items[0]} />
            ) : (
              <div className="space-y-3">
                <DataTable
                  label="Schools"
                  rows={page.items}
                  rowKey={(school) => school.id}
                  columns={[
                    {
                      header: "School",
                      cell: (school) => (
                        <>
                          <span className="font-semibold text-heading">{school.display_name}</span>
                          <span className="block text-xs text-secondary">{school.legal_name}</span>
                        </>
                      ),
                    },
                    { header: "Code", cell: (school) => school.school_code, nowrap: true },
                    { header: "Status", cell: (school) => <StatusBadge status={school.status} /> },
                    {
                      header: "Action",
                      nowrap: true,
                      cell: (school) => (
                        <div className="flex flex-wrap gap-2">
                          <Link
                            href={`/trusts/${trust.id}/schools/${school.id}`}
                            className="text-sm font-semibold text-heading underline"
                            aria-label={`Open profile of ${school.display_name}`}
                          >
                            Open
                          </Link>
                          {can("school.administer") && (
                            <Button
                              variant="secondary"
                              aria-label={`${school.status === "ACTIVE" ? "Deactivate" : "Reactivate"} ${school.display_name}`}
                              onClick={() => { setChanged(null); setChanging(school); }}
                            >
                              {school.status === "ACTIVE" ? "Deactivate" : "Reactivate"}
                            </Button>
                          )}
                        </div>
                      ),
                    },
                  ]}
                />
                <Pagination offset={offset} limit={LIMIT} total={page.total} onChange={setOffset} />
              </div>
            )
          }
        </ResourceView>
      </Section>
      {changing && (
        <SchoolLifecycleDialog
          organizationId={trust.id}
          school={changing}
          onClose={() => setChanging(null)}
          onDone={async (updated) => {
            setChanging(null);
            await reload();
            setChanged(`${updated.display_name} ${updated.status === "ACTIVE" ? "reactivated" : "deactivated"}.`);
          }}
        />
      )}
      {adding && (
        <AddSchool
          organizationId={trust.id}
          timezone={trust.timezone}
          onClose={() => setAdding(false)}
          onDone={(school) => {
            setAdding(false);
            setAdded({ id: school.id, name: school.display_name });
            void reload();
          }}
        />
      )}
    </div>
  );
}

function SchoolCard({ school }: { school: School }) {
  return (
    <DetailList
      items={[
        ["Name", school.display_name],
        ["Legal name", school.legal_name],
        ["School code", school.school_code],
        ["Status", <StatusBadge key="s" status={school.status} />],
        ["Time zone", <TimezoneNote key="tz" bare zone={school.effective_timezone} />],
        ["Contact email", school.contact_email ?? "—"],
        ["Contact phone", school.contact_phone ?? "—"],
      ]}
    />
  );
}

function AddSchool({
  organizationId,
  timezone,
  onClose,
  onDone,
}: {
  organizationId: number;
  timezone: string;
  onClose: () => void;
  onDone: (school: School) => void;
}) {
  const [values, setValues] = useState({ school_code: "", legal_name: "", display_name: "" });
  const [errors, setErrors] = useState<Partial<typeof values>>({});
  const { pending, failure, run } = useAction();
  const set = (name: keyof typeof values) => (value: string) =>
    setValues((current) => ({ ...current, [name]: value }));

  async function submit() {
    const body = {
      school_code: values.school_code.trim(),
      legal_name: values.legal_name.trim(),
      display_name: values.display_name.trim(),
    };
    const problems: Partial<typeof values> = {};
    if (!body.school_code) problems.school_code = "Enter a school code.";
    if (!body.legal_name) problems.legal_name = "Enter the legal name.";
    if (!body.display_name) problems.display_name = "Enter the display name.";
    setErrors(problems);
    if (Object.keys(problems).length) return;
    const result = await run(() => createSchool(organizationId, body));
    if (result?.ok) onDone(result.data);
  }

  return (
    <FormDialog title="Add a school" submitLabel="Add school" pending={pending} onSubmit={() => void submit()} onClose={onClose}>
      <FormField label="School code" error={errors.school_code} hint="A short code that is unique in this Trust, such as MAIN01.">
        {(props) => <Input {...props} maxLength={40} value={values.school_code} onChange={(e) => set("school_code")(e.target.value)} />}
      </FormField>
      <FormField label="Legal name" error={errors.legal_name}>
        {(props) => <Input {...props} maxLength={200} value={values.legal_name} onChange={(e) => set("legal_name")(e.target.value)} />}
      </FormField>
      <FormField label="Display name" error={errors.display_name} hint="Shown on screens.">
        {(props) => <Input {...props} maxLength={200} value={values.display_name} onChange={(e) => set("display_name")(e.target.value)} />}
      </FormField>
      {/* A School inherits its Trust's zone; the note says what it will actually be. */}
      <TimezoneNote zone={timezone} />
      <ActionError failure={failure} forbidden="You do not have permission to add schools." />
    </FormDialog>
  );
}

