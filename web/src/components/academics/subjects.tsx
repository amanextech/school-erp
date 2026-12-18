"use client";

import { useState } from "react";

import { ActionError, ResourceView, useAction } from "@/components/api-states";
import { Button, DataTable, EmptyState, FormDialog, FormField, Input, Notice, Section, Select } from "@/design-system";
import { listDepartments, type Department } from "@/lib/api/academics";
import { createSubject, listSubjects, updateSubject, type Subject, type SubjectCategory } from "@/lib/api/curriculum";
import { useResource } from "@/lib/use-resource";

import { LifecycleButtons, StatusBadge } from "./master-actions";

export const CATEGORIES: Record<SubjectCategory, string> = {
  CORE: "Core",
  LANGUAGE: "Language",
  ELECTIVE: "Elective",
  CO_CURRICULAR: "Co-curricular",
  VOCATIONAL: "Vocational",
  SKILL: "Skill",
  OTHER: "Other",
};
const FORBIDDEN = "You do not have permission to manage subjects for this School.";

export function SubjectMaster({ organizationId, schoolId, canManage }: { organizationId: number; schoolId: number; canManage: boolean }) {
  const subjects = useResource(() => listSubjects(organizationId, schoolId), `subjects-${organizationId}-${schoolId}`);
  const departments = useResource(() => listDepartments(organizationId, schoolId), `subject-departments-${organizationId}-${schoolId}`);
  const [filter, setFilter] = useState({ text: "", category: "", status: "" });
  const [editing, setEditing] = useState<Subject | "new" | null>(null);
  const [notice, setNotice] = useState<string | null>(null);
  const refresh = () => void subjects.reload();
  const saved = (text: string) => {
    setNotice(text);
    refresh();
  };
  const units = departments.resource.state === "ready" ? departments.resource.data.items : [];
  const departmentName = (id: number | null) => (id === null ? "" : (units.find((d) => d.id === id)?.name ?? `Department #${id}`));

  return (
    <div className="space-y-4">
      {!canManage && <Notice>You can view subjects. Changing them needs the academic management permission.</Notice>}
      {notice && <Notice tone="success">{notice}</Notice>}
      <Section
        title="Subject master"
        description="The School's subjects. What a class is actually taught is set under Curriculum. A language subject does not change the medium of instruction."
        actions={canManage ? <Button variant="primary" onClick={() => setEditing("new")}>Add subject</Button> : undefined}
      >
        <ResourceView resource={subjects.resource} onRetry={subjects.retry} label="Loading subjects">
          {(data) => {
            if (data.items.length === 0) return <EmptyState title="No subject">None is recorded for this School.</EmptyState>;
            const text = filter.text.trim().toLowerCase();
            const rows = data.items.filter(
              (s) =>
                (!text || `${s.subject_code} ${s.name}`.toLowerCase().includes(text)) &&
                (!filter.category || s.category === filter.category) &&
                (!filter.status || s.status === filter.status),
            );
            return (
              <div className="space-y-3">
                <div className="flex flex-wrap items-end gap-2">
                  <FormField label="Search subjects">{(p) => <Input {...p} value={filter.text} onChange={(e) => setFilter({ ...filter, text: e.target.value })} />}</FormField>
                  <FormField label="Category filter">
                    {(p) => (
                      <Select {...p} value={filter.category} onChange={(e) => setFilter({ ...filter, category: e.target.value })}>
                        <option value="">All</option>
                        {Object.entries(CATEGORIES).map(([v, l]) => <option key={v} value={v}>{l}</option>)}
                      </Select>
                    )}
                  </FormField>
                  <FormField label="Status filter">
                    {(p) => (
                      <Select {...p} value={filter.status} onChange={(e) => setFilter({ ...filter, status: e.target.value })}>
                        <option value="">All</option>
                        <option value="ACTIVE">Active</option>
                        <option value="INACTIVE">Inactive</option>
                        <option value="RETIRED">Retired</option>
                      </Select>
                    )}
                  </FormField>
                </div>
                {rows.length === 0 ? (
                  <EmptyState title="No matching subject">Change the search or filters.</EmptyState>
                ) : (
                  <DataTable
                    label="Subjects"
                    rows={rows}
                    rowKey={(s) => s.id}
                    columns={[
                      {
                        header: "Subject",
                        cell: (s) => (
                          <span>
                            <span className="font-medium text-heading">{s.name}</span>
                            <span className="block text-xs text-secondary">{[s.subject_code, s.description].filter(Boolean).join(" · ")}</span>
                          </span>
                        ),
                      },
                      { header: "Category", cell: (s) => CATEGORIES[s.category] },
                      { header: "Department", cell: (s) => departmentName(s.department_id) || "None" },
                      { header: "Status", cell: (s) => <StatusBadge status={s.status} /> },
                      {
                        header: "Actions",
                        align: "right",
                        cell: (s) =>
                          canManage ? (
                            <span className="flex flex-wrap justify-end gap-2">
                              <Button onClick={() => setEditing(s)} aria-label={`Edit ${s.name}`}>Edit</Button>
                              <LifecycleButtons
                                record={s}
                                kind="subject"
                                forbidden={FORBIDDEN}
                                action={(status) => updateSubject(organizationId, schoolId, s.id, { expected_row_version: s.row_version, status })}
                                onDone={(row) => saved(`${row.name}: ${row.status.toLowerCase()}.`)}
                                onConflict={refresh}
                              />
                            </span>
                          ) : (
                            <span className="text-xs text-secondary">View only</span>
                          ),
                      },
                    ]}
                  />
                )}
              </div>
            );
          }}
        </ResourceView>
      </Section>
      {editing && (
        <SubjectDialog
          organizationId={organizationId}
          schoolId={schoolId}
          subject={editing === "new" ? null : editing}
          departments={units}
          onClose={() => setEditing(null)}
          onSaved={(s) => {
            setEditing(null);
            saved(`Subject ${s.name} saved.`);
          }}
        />
      )}
    </div>
  );
}

function SubjectDialog({
  organizationId,
  schoolId,
  subject,
  departments,
  onClose,
  onSaved,
}: {
  organizationId: number;
  schoolId: number;
  subject: Subject | null;
  departments: Department[];
  onClose: () => void;
  onSaved: (subject: Subject) => void;
}) {
  const [f, setF] = useState({
    code: subject?.subject_code ?? "",
    name: subject?.name ?? "",
    category: subject?.category ?? ("CORE" as SubjectCategory),
    description: subject?.description ?? "",
    department: subject?.department_id ? String(subject.department_id) : "",
  });
  const [errors, setErrors] = useState<Record<string, string>>({});
  const { pending, failure, run } = useAction();

  async function submit() {
    const p: Record<string, string> = {};
    if (!subject && !f.code.trim()) p.code = "Enter a code.";
    if (!f.name.trim()) p.name = "Enter a name.";
    setErrors(p);
    if (Object.keys(p).length) return;
    const department = f.department ? Number(f.department) : null;
    const result = await run(() =>
      subject
        ? updateSubject(organizationId, schoolId, subject.id, {
            expected_row_version: subject.row_version,
            name: f.name.trim(),
            category: f.category,
            description: f.description.trim(),
            ...(department !== null && department !== subject.department_id ? { department_id: department } : {}),
          })
        : createSubject(organizationId, schoolId, {
            subject_code: f.code.trim(),
            name: f.name.trim(),
            category: f.category,
            description: f.description.trim() || null,
            department_id: department,
          }),
    );
    if (result?.ok) onSaved(result.data);
  }

  return (
    <FormDialog title={subject ? `Edit ${subject.name}` : "Add subject"} submitLabel={subject ? "Save changes" : "Add subject"} pending={pending} onSubmit={() => void submit()} onClose={onClose}>
      <ActionError failure={failure} forbidden={FORBIDDEN} />
      {subject && <p className="text-sm text-secondary">Curriculum already recorded keeps the code and name it was saved with.</p>}
      {!subject && (
        <FormField label="Subject code" hint="Letters, digits, hyphen or underscore" error={errors.code}>
          {(p) => <Input {...p} maxLength={40} value={f.code} onChange={(e) => setF({ ...f, code: e.target.value })} />}
        </FormField>
      )}
      <FormField label="Subject name" error={errors.name}>{(p) => <Input {...p} maxLength={160} value={f.name} onChange={(e) => setF({ ...f, name: e.target.value })} />}</FormField>
      <FormField label="Category">
        {(p) => (
          <Select {...p} value={f.category} onChange={(e) => setF({ ...f, category: e.target.value as SubjectCategory })}>
            {Object.entries(CATEGORIES).map(([v, l]) => <option key={v} value={v}>{l}</option>)}
          </Select>
        )}
      </FormField>
      <FormField label="Department" optional hint={subject?.department_id ? "A department can be changed, not removed." : undefined}>
        {(p) => (
          <Select {...p} value={f.department} onChange={(e) => setF({ ...f, department: e.target.value })}>
            {!subject?.department_id && <option value="">None</option>}
            {departments.filter((d) => d.status === "ACTIVE" || d.id === subject?.department_id).map((d) => <option key={d.id} value={d.id}>{d.name}</option>)}
          </Select>
        )}
      </FormField>
      <FormField label="Description" optional>{(p) => <Input {...p} maxLength={500} value={f.description} onChange={(e) => setF({ ...f, description: e.target.value })} />}</FormField>
    </FormDialog>
  );
}
