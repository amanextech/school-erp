"use client";

import { useState } from "react";

import { ConfirmDialog, ResourceView } from "@/components/api-states";
import { Button, DataTable, EmptyState, Notice, Section } from "@/design-system";
import { createDepartment, listDepartments, updateDepartment, type Department } from "@/lib/api/academics";
import { useResource } from "@/lib/use-resource";

import { RecordBadge } from "./common";
import { UnitForm, type Field } from "./unit-form";

const FIELDS: Field[] = [
  { key: "department_code", label: "Department code", required: true, maxLength: 40, createOnly: true },
  { key: "name", label: "Department name", required: true, maxLength: 160 },
  { key: "description", label: "Description", maxLength: 500 },
  { key: "display_order", label: "Display order", type: "number", required: true },
];
const FORBIDDEN = "You do not have permission to manage departments for this School.";

/** The School's academic departments. They are not tied to one configuration. */
export function AcademicDepartments({ organizationId, schoolId, canManage }: { organizationId: number; schoolId: number; canManage: boolean }) {
  const [version, setVersion] = useState(0);
  const [editing, setEditing] = useState<Department | "new" | null>(null);
  const [toggling, setToggling] = useState<Department | null>(null);
  const [notice, setNotice] = useState<string | null>(null);
  const departments = useResource(() => listDepartments(organizationId, schoolId), `departments-${organizationId}-${schoolId}-${version}`);
  const refresh = () => setVersion((v) => v + 1);
  const done = (message: string) => {
    setEditing(null);
    setToggling(null);
    setNotice(message);
    refresh();
  };
  const next = toggling?.status === "ACTIVE" ? "INACTIVE" : "ACTIVE";

  return (
    <div className="space-y-4">
      {!canManage && <Notice>You can view departments. Changing them needs the academic management permission.</Notice>}
      {notice && <Notice tone="success">{notice}</Notice>}
      <Section
        title="Departments"
        description="Departments belong to this School and are shared by all its configurations. Classes and streams may name one. They are deactivated, never deleted."
        actions={canManage ? <Button variant="primary" onClick={() => setEditing("new")}>Add department</Button> : undefined}
      >
        <ResourceView resource={departments.resource} onRetry={departments.retry} label="Loading departments">
          {(data) =>
            data.items.length === 0 ? (
              <EmptyState title="No departments yet">No academic department is recorded for this School.</EmptyState>
            ) : (
              <DataTable
                label="Academic departments"
                rows={data.items}
                rowKey={(d) => d.id}
                columns={[
                  { header: "Department", cell: (d) => <span className="text-left"><span className="font-medium text-heading">{d.name}</span>{d.description && <span className="block max-w-md text-xs text-secondary">{d.description}</span>}</span> },
                  { header: "Code", nowrap: true, cell: (d) => d.department_code },
                  { header: "Order", cell: (d) => d.display_order },
                  { header: "Status", cell: (d) => <RecordBadge status={d.status} /> },
                  {
                    header: "Actions",
                    align: "right",
                    cell: (d) =>
                      canManage ? (
                        <span className="flex flex-wrap justify-end gap-2">
                          <Button onClick={() => setEditing(d)} aria-label={`Edit ${d.name}`}>Edit</Button>
                          <Button onClick={() => setToggling(d)} aria-label={`${d.status === "ACTIVE" ? "Deactivate" : "Reactivate"} ${d.name}`}>
                            {d.status === "ACTIVE" ? "Deactivate" : "Reactivate"}
                          </Button>
                        </span>
                      ) : (
                        <span className="text-xs text-secondary">View only</span>
                      ),
                  },
                ]}
              />
            )
          }
        </ResourceView>
      </Section>

      {editing && (
        <UnitForm
          title={editing === "new" ? "Add department" : `Edit ${editing.name}`}
          submitLabel={editing === "new" ? "Add department" : "Save changes"}
          fields={FIELDS}
          record={editing === "new" ? null : editing}
          defaults={{ display_order: 1 }}
          forbidden={FORBIDDEN}
          save={(values) =>
            editing === "new"
              ? createDepartment(organizationId, schoolId, values)
              : updateDepartment(organizationId, schoolId, editing.id, editing.row_version, values)
          }
          onSaved={(d) => done(`Department ${d.name} saved.`)}
          onReload={() => {
            setEditing(null);
            refresh();
          }}
          onClose={() => setEditing(null)}
        />
      )}
      {toggling && (
        <ConfirmDialog
          title={`${next === "INACTIVE" ? "Deactivate" : "Reactivate"} department`}
          confirmLabel={next === "INACTIVE" ? "Deactivate department" : "Reactivate department"}
          danger={next === "INACTIVE"}
          action={() => updateDepartment(organizationId, schoolId, toggling.id, toggling.row_version, { status: next })}
          forbidden={FORBIDDEN}
          onDone={(d) => done(`Department ${d.name} ${d.status === "ACTIVE" ? "reactivated" : "deactivated"}.`)}
          onClose={() => setToggling(null)}
          onConflict={refresh}
        >
          <strong>{toggling.name}</strong>:{" "}
          {next === "INACTIVE"
            ? "Classes and streams that already name it keep it. It cannot be chosen for new ones until it is reactivated."
            : "It can be chosen for classes and streams again."}
        </ConfirmDialog>
      )}
    </div>
  );
}
