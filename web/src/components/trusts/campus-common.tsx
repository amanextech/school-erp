"use client";

import { useState } from "react";

import { ActionError, useAction } from "@/components/api-states";
import {
  Button,
  DetailList,
  FormDialog,
  FormField,
  Input,
  Notice,
  Section,
  StatusBadge,
} from "@/design-system";
import { createSchoolCampus } from "@/lib/api/campus-assignments";
import { createCampus, updateCampus } from "@/lib/api/campuses";
import type { Campus } from "@/lib/api/organizations";
import { formatDateTime } from "@/lib/format";

import { AssignmentSections } from "./campus-assignments";
import { CampusFacilities } from "./campus-facilities";

const ADDRESS_FIELDS = [
  ["line1", "Address line 1"],
  ["line2", "Address line 2"],
  ["city", "City"],
  ["state", "State"],
  ["postal_code", "Postal code"],
  ["country", "Country"],
] as const;

export function formatAddress(address: Record<string, unknown> | null): string {
  if (!address) return "Not provided";
  const parts = Object.values(address)
    .filter((v): v is string => typeof v === "string" && v.trim().length > 0)
    .map((v) => v.trim());
  return parts.length > 0 ? parts.join(", ") : "Not provided";
}

/** Keeps address keys this screen does not edit; blank known fields are removed. */
function buildAddress(
  existing: Record<string, unknown> | null,
  values: Record<string, string>,
): Record<string, unknown> | null {
  const next: Record<string, unknown> = { ...(existing ?? {}) };
  for (const [key] of ADDRESS_FIELDS) {
    const value = values[key]?.trim();
    if (value) next[key] = value;
    else delete next[key];
  }
  return Object.keys(next).length > 0 ? next : null;
}

type Saved = (campus: Campus, message: string) => void;

/** Create (no `campus`) or amend a Campus. Status changes are separate: see `CampusStatusDialog`. */
export function CampusFormDialog({
  organizationId,
  campus,
  schoolId,
  onClose,
  onSaved,
}: {
  organizationId: number;
  campus?: Campus;
  /** Create the Campus and its first assignment to this School in one request. */
  schoolId?: number;
  onClose: () => void;
  onSaved: Saved;
}) {
  const { pending, failure, run } = useAction();
  const existing = campus?.address_json ?? null;
  const [name, setName] = useState(campus?.name ?? "");
  const [code, setCode] = useState(campus?.campus_code ?? "");
  const [address, setAddress] = useState<Record<string, string>>(() =>
    Object.fromEntries(
      ADDRESS_FIELDS.map(([key]) => [key, typeof existing?.[key] === "string" ? (existing[key] as string) : ""]),
    ),
  );
  const [nameError, setNameError] = useState<string | undefined>();
  const [starts, setStarts] = useState("");
  const [ends, setEnds] = useState("");

  async function submit() {
    if (!name.trim()) {
      setNameError("Enter the campus name.");
      return;
    }
    setNameError(undefined);
    const nextAddress = buildAddress(existing, address);
    const result = campus
      ? await run(() =>
          updateCampus(organizationId, campus.id, campus.row_version, {
            name: name.trim(),
            campus_code: code.trim() || null,
            address: nextAddress,
          }),
        )
      : schoolId !== undefined
        ? await run(() =>
            createSchoolCampus(organizationId, schoolId, {
              name: name.trim(),
              campus_code: code.trim() || null,
              address: nextAddress,
              starts_on: starts || null,
              ends_on: ends || null,
            }),
          )
        : await run(() =>
            createCampus(organizationId, {
              name: name.trim(),
              campus_code: code.trim() || null,
              address: nextAddress,
            }),
          );
    if (result?.ok)
      onSaved(
        result.data,
        campus ? "Campus updated." : schoolId !== undefined ? "Campus created and assigned." : "Campus created.",
      );
  }

  return (
    <FormDialog
      title={campus ? "Edit campus" : schoolId !== undefined ? "Add campus for this school" : "Add campus"}
      submitLabel={campus ? "Save changes" : schoolId !== undefined ? "Create and assign" : "Create campus"}
      pending={pending}
      onSubmit={() => void submit()}
      onClose={onClose}
    >
      <ActionError failure={failure} forbidden="You do not have permission to change this campus." />
      <FormField label="Campus name" error={nameError}>
        {(props) => <Input {...props} maxLength={180} value={name} onChange={(e) => setName(e.target.value)} />}
      </FormField>
      <FormField label="Campus code" optional hint="Unique within the Trust, for example MAIN.">
        {(props) => <Input {...props} maxLength={40} value={code} onChange={(e) => setCode(e.target.value)} />}
      </FormField>
      <div className="grid gap-4 sm:grid-cols-2">
        {ADDRESS_FIELDS.map(([key, label]) => (
          <FormField key={key} label={label} optional>
            {(props) => (
              <Input
                {...props}
                maxLength={200}
                value={address[key]}
                onChange={(e) => setAddress((a) => ({ ...a, [key]: e.target.value }))}
              />
            )}
          </FormField>
        ))}
      </div>
      {schoolId !== undefined && !campus && (
        <div className="grid gap-4 sm:grid-cols-2">
          <FormField label="Assignment starts on" optional hint="Today, if left blank.">
            {(props) => <Input {...props} type="date" value={starts} onChange={(e) => setStarts(e.target.value)} />}
          </FormField>
          <FormField label="Assignment ends on" optional hint="Leave blank if open-ended.">
            {(props) => <Input {...props} type="date" value={ends} onChange={(e) => setEnds(e.target.value)} />}
          </FormField>
        </div>
      )}
    </FormDialog>
  );
}

/** Confirms activation or deactivation. The server refuses what the Campus’s relationships do not allow. */
export function CampusStatusDialog({
  organizationId,
  campus,
  onClose,
  onSaved,
}: {
  organizationId: number;
  campus: Campus;
  onClose: () => void;
  onSaved: Saved;
}) {
  const { pending, failure, run } = useAction();
  const target = campus.status === "ACTIVE" ? "INACTIVE" : "ACTIVE";
  async function submit() {
    const result = await run(() => updateCampus(organizationId, campus.id, campus.row_version, { status: target }));
    if (result?.ok) onSaved(result.data, target === "ACTIVE" ? "Campus activated." : "Campus deactivated.");
  }
  return (
    <FormDialog
      title={target === "ACTIVE" ? "Activate campus" : "Deactivate campus"}
      submitLabel={target === "ACTIVE" ? "Activate campus" : "Deactivate campus"}
      danger={target === "INACTIVE"}
      pending={pending}
      onSubmit={() => void submit()}
      onClose={onClose}
    >
      <p className="text-sm text-secondary">
        {target === "INACTIVE"
          ? `Deactivating ${campus.name} stops it being used for new school assignments. Existing assignments and history are kept and are not changed here.`
          : `${campus.name} will be available again for school assignments.`}
      </p>
      <ActionError failure={failure} forbidden="You do not have permission to change this campus’s status." />
    </FormDialog>
  );
}

/** One Campus, with the actions the caller may take. */
export function CampusDetail({
  organizationId,
  campus,
  canEdit,
  canChangeStatus,
  onEdit,
  onStatus,
  onClose,
  schoolNames = new Map(),
  notice,
  canAssign = false,
  canManageAssignment = () => false,
  refreshKey = 0,
  onAssignmentChanged = () => {},
}: {
  organizationId: number;
  campus: Campus;
  canEdit: boolean;
  canChangeStatus: boolean;
  onEdit: () => void;
  onStatus: () => void;
  onClose: () => void;
  schoolNames?: Map<number, string>;
  notice?: string | null;
  canAssign?: boolean;
  canManageAssignment?: (schoolId: number) => boolean;
  refreshKey?: number;
  onAssignmentChanged?: (message: string) => void;
}) {
  return (
    <Section
      title={`Campus Details — ${campus.name}`}
      actions={
        <div className="flex flex-wrap gap-2">
          {canEdit && (
            <Button variant="secondary" onClick={onEdit}>
              Edit campus
            </Button>
          )}
          {canChangeStatus && (
            <Button variant="secondary" onClick={onStatus}>
              {campus.status === "ACTIVE" ? "Deactivate" : "Activate"}
            </Button>
          )}
          <Button variant="secondary" onClick={onClose}>
            Close
          </Button>
        </div>
      }
    >
      <div className="space-y-4">
        {notice && <Notice tone="success">{notice}</Notice>}
        <DetailList
          items={[
            ["Campus name", campus.name],
            ["Campus code", campus.campus_code ?? "Not assigned"],
            ["Address", formatAddress(campus.address_json)],
            ["Status", <StatusBadge key="status" status={campus.status} />],
            ["Last updated", formatDateTime(campus.updated_at)],
          ]}
        />
        <CampusFacilities organizationId={organizationId} campus={campus} canManage={canEdit} />
        <div>
          <h3 className="mb-2 text-sm font-semibold text-heading">School assignments</h3>
          <AssignmentSections
            organizationId={organizationId}
            scope={{ campusId: campus.id }}
            lockedCampus={campus.id}
            schoolNames={schoolNames}
            campusNames={new Map([[campus.id, campus.name]])}
            canAssign={canAssign}
            canManage={canManageAssignment}
            refreshKey={refreshKey}
            onChanged={onAssignmentChanged}
          />
        </div>
      </div>
    </Section>
  );
}
