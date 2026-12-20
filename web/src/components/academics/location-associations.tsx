"use client";

import { useState } from "react";

import { ActionError, ConfirmDialog, ResourceView, useAction } from "@/components/api-states";
import { Badge, Button, Checkbox, DataTable, EmptyState, FormDialog, FormField, Input, Notice, Section, Select, type BadgeTone } from "@/design-system";
import type { ConfigDetail } from "@/lib/api/academics";
import type { ApiResult } from "@/lib/api/client";
import {
  createCampusAssociation,
  createFacilityAssociation,
  endCampusAssociation,
  endFacilityAssociation,
  listCampusAssociations,
  listFacilityAssociations,
  retireCampusAssociation,
  retireFacilityAssociation,
  updateCampusAssociation,
  updateFacilityAssociation,
  type AssociationTarget,
  type CampusAssociation,
  type FacilityAssociation,
} from "@/lib/api/academic-planning";
import { listFacilities, type CampusFacility } from "@/lib/api/campus-facilities";
import { listSchoolCampuses, type Campus } from "@/lib/api/organizations";
import { formatDate, todayAtInstitution } from "@/lib/format";
import { useResource } from "@/lib/use-resource";

import { ConfigPicker, ConfigScope, scopeName } from "./config-picker";

const FORBIDDEN = "You do not have permission to manage Campus and facility associations for this School.";
const KINDS: Record<AssociationTarget, string> = {
  CONFIG: "The whole configuration",
  LEVEL: "A level",
  CLASS: "A class",
  STREAM: "A stream",
  SECTION: "A section",
};

type Association = CampusAssociation | FacilityAssociation;

/** What an association means today, in the School's date: the server stores only a lifecycle state and dates. */
export function timing(a: { status: string; effective_from: string; effective_to: string | null }, today: string): [BadgeTone, string] {
  if (a.status === "RETIRED") return ["grey", "Retired"];
  if (a.effective_from > today) return ["blue", "Scheduled"];
  if (a.effective_to !== null && a.effective_to <= today) return ["grey", "Ended"];
  return ["green", "Current"];
}

interface Props {
  organizationId: number;
  schoolId: number;
  canManage: boolean;
  configId: number | null;
  onSelectConfig: (id: number) => void;
}

/** Where each class, stream or section is taught: effective-dated Campus and facility associations (SCH-035). */
export function LocationAssociations({ organizationId, schoolId, canManage, configId, onSelectConfig }: Props) {
  return (
    <div className="space-y-4">
      <Notice>
        Associations are optional. A School that works from one Campus needs none. An association records where a part of the academic structure is
        taught during a period; it does not enrol or move any student, and earlier associations are kept as history.
      </Notice>
      <ConfigPicker organizationId={organizationId} schoolId={schoolId} configId={configId} onSelectConfig={onSelectConfig}>
        {(id) => (
          <ConfigScope organizationId={organizationId} schoolId={schoolId} configId={id} canManage={canManage}>
            {(detail, editable) => <Associations organizationId={organizationId} schoolId={schoolId} detail={detail} editable={editable} />}
          </ConfigScope>
        )}
      </ConfigPicker>
    </div>
  );
}

type Dialog =
  | { kind: "create"; type: "campus" | "facility" }
  | { kind: "edit"; row: Association }
  | { kind: "end"; row: Association }
  | { kind: "retire"; row: Association }
  | null;

function Associations({ organizationId, schoolId, detail, editable }: { organizationId: number; schoolId: number; detail: ConfigDetail; editable: boolean }) {
  const config = detail.config;
  const [showRetired, setShowRetired] = useState(false);
  const [dialog, setDialog] = useState<Dialog>(null);
  const [notice, setNotice] = useState<string | null>(null);
  const [version, setVersion] = useState(0);
  const today = todayAtInstitution();
  const key = `${organizationId}-${schoolId}-${config.id}-${version}`;
  const campusRows = useResource(() => listCampusAssociations(organizationId, schoolId, config.id, true), `assoc-campus-${key}`);
  const facilityRows = useResource(() => listFacilityAssociations(organizationId, schoolId, config.id, true), `assoc-facility-${key}`);

  function done(message: string) {
    setDialog(null);
    setNotice(message);
    setVersion((v) => v + 1);
  }
  const isCampus = (row: Association): row is CampusAssociation => "campus_name_snapshot" in row;

  const table = <T extends Association>(rows: T[], label: string, what: (r: T) => string, empty: string) => {
    const shown = showRetired ? rows : rows.filter((r) => r.status === "ACTIVE");
    if (shown.length === 0) return <EmptyState title={empty}>{showRetired ? "Nothing has been recorded." : "Nothing is recorded as active."}</EmptyState>;
    return (
      <DataTable
        label={label}
        rows={shown}
        rowKey={(r) => r.id}
        columns={[
          { header: "Applies to", cell: (r) => <span className="font-semibold text-heading">{scopeName(detail, r)}</span> },
          { header: label.startsWith("Campus") ? "Campus" : "Facility", cell: what },
          { header: "Main", cell: (r) => (r.is_primary ? "Primary" : "Additional"), nowrap: true },
          { header: "From", cell: (r) => formatDate(r.effective_from), nowrap: true },
          { header: "Until", cell: (r) => (r.effective_to ? formatDate(r.effective_to) : "No end date"), nowrap: true },
          {
            header: "State",
            cell: (r) => {
              const [tone, text] = timing(r, today);
              return <Badge tone={tone}>{text}</Badge>;
            },
          },
          {
            header: "Action",
            cell: (r) =>
              editable && r.status === "ACTIVE" ? (
                <div className="flex flex-wrap gap-2">
                  <Button onClick={() => setDialog({ kind: "edit", row: r })} aria-label={`Edit association for ${scopeName(detail, r)}`}>Edit</Button>
                  {(r.effective_to === null || r.effective_to > today) && (
                    <Button onClick={() => setDialog({ kind: "end", row: r })} aria-label={`End association for ${scopeName(detail, r)}`}>End</Button>
                  )}
                  <Button variant="danger" onClick={() => setDialog({ kind: "retire", row: r })} aria-label={`Retire association for ${scopeName(detail, r)}`}>Retire</Button>
                </div>
              ) : (
                <span className="text-sm text-secondary">History</span>
              ),
          },
        ]}
      />
    );
  };

  return (
    <div className="space-y-4">
      {!editable && (
        <Notice tone="warning">
          This configuration cannot be changed here: it is archived, already used by an academic year, or you only have viewing access. Associations on
          it are kept as history.
        </Notice>
      )}
      {notice && <Notice tone="success">{notice}</Notice>}
      <Checkbox checked={showRetired} onChange={(e) => setShowRetired(e.target.checked)}>Show retired associations</Checkbox>
      <Section
        title="Campus associations"
        description="The Campus where each part of the academic structure is taught."
        actions={editable ? <Button variant="primary" onClick={() => setDialog({ kind: "create", type: "campus" })}>Add Campus association</Button> : undefined}
      >
        <ResourceView resource={campusRows.resource} onRetry={campusRows.retry} label="Loading Campus associations">
          {(data) => table(data.items, "Campus associations", (r) => r.campus_name_snapshot + (r.campus_code_snapshot ? ` (${r.campus_code_snapshot})` : ""), "No Campus associations")}
        </ResourceView>
      </Section>
      <Section
        title="Facility associations"
        description="The room or facility used by each part of the academic structure."
        actions={editable ? <Button variant="primary" onClick={() => setDialog({ kind: "create", type: "facility" })}>Add facility association</Button> : undefined}
      >
        <ResourceView resource={facilityRows.resource} onRetry={facilityRows.retry} label="Loading facility associations">
          {(data) =>
            table(
              data.items,
              "Facility associations",
              (r) => `${r.facility_name_snapshot} (${r.facility_code_snapshot})`,
              "No facility associations",
            )
          }
        </ResourceView>
      </Section>
      <p className="text-xs text-secondary">The end date is the first day an association no longer applies.</p>

      {dialog?.kind === "create" && (
        <CreateDialog organizationId={organizationId} schoolId={schoolId} detail={detail} type={dialog.type} onClose={() => setDialog(null)} onDone={done} />
      )}
      {dialog?.kind === "edit" && (
        <EditDialog organizationId={organizationId} schoolId={schoolId} configId={config.id} row={dialog.row} isCampus={isCampus(dialog.row)} onClose={() => setDialog(null)} onDone={done} />
      )}
      {dialog?.kind === "end" && (
        <EndDialog organizationId={organizationId} schoolId={schoolId} configId={config.id} row={dialog.row} isCampus={isCampus(dialog.row)} today={today} onClose={() => setDialog(null)} onDone={done} />
      )}
      {dialog?.kind === "retire" && (
        <ConfirmDialog
          title="Retire association"
          confirmLabel="Retire association"
          danger
          forbidden={FORBIDDEN}
          action={(): Promise<ApiResult<Association>> =>
            isCampus(dialog.row)
              ? retireCampusAssociation(organizationId, schoolId, config.id, dialog.row.id, dialog.row.row_version)
              : retireFacilityAssociation(organizationId, schoolId, config.id, dialog.row.id, dialog.row.row_version)
          }
          onDone={() => done("Association retired. It stays visible as history.")}
          onClose={() => setDialog(null)}
          onConflict={() => setVersion((v) => v + 1)}
        >
          Retiring removes this association from use without deleting it. To stop it from a date, end it instead.
        </ConfirmDialog>
      )}
    </div>
  );
}

function units(detail: ConfigDetail, kind: AssociationTarget): { id: number; label: string }[] {
  switch (kind) {
    case "LEVEL": return detail.levels.filter((x) => x.status === "ACTIVE").map((x) => ({ id: x.id, label: x.name }));
    case "CLASS": return detail.classes.filter((x) => x.status === "ACTIVE").map((x) => ({ id: x.id, label: x.name }));
    case "STREAM": return detail.streams.filter((x) => x.status === "ACTIVE").map((x) => ({ id: x.id, label: x.name }));
    case "SECTION": return detail.sections.filter((x) => x.status === "ACTIVE").map((x) => ({ id: x.id, label: scopeName(detail, { section_id: x.id }) }));
    default: return [];
  }
}

function CreateDialog({
  organizationId,
  schoolId,
  detail,
  type,
  onClose,
  onDone,
}: {
  organizationId: number;
  schoolId: number;
  detail: ConfigDetail;
  type: "campus" | "facility";
  onClose: () => void;
  onDone: (message: string) => void;
}) {
  const config = detail.config;
  const today = todayAtInstitution();
  const [kind, setKind] = useState<AssociationTarget>("CLASS");
  const [unit, setUnit] = useState("");
  const [campusId, setCampusId] = useState("");
  const [facilityId, setFacilityId] = useState("");
  const [primary, setPrimary] = useState(true);
  const [from, setFrom] = useState(today > config.effective_from ? today : config.effective_from);
  const [to, setTo] = useState("");
  const [errors, setErrors] = useState<Record<string, string>>({});
  const { pending, failure, run } = useAction();
  const campuses = useResource(() => listSchoolCampuses(organizationId, schoolId, 100, 0), `assoc-campuses-${organizationId}-${schoolId}`);
  const campusList: Campus[] = campuses.resource.state === "ready" ? campuses.resource.data.items.filter((c) => c.status === "ACTIVE") : [];
  const facilities = useResource(
    async () => (type === "facility" && campusId ? listFacilities(organizationId, Number(campusId)) : { ok: true as const, data: { items: [] as CampusFacility[] } }),
    `assoc-facilities-${organizationId}-${campusId}-${type}`,
  );
  const facilityList = facilities.resource.state === "ready" ? facilities.resource.data.items.filter((f) => f.status === "ACTIVE") : [];
  const options = units(detail, kind);

  async function submit() {
    const p: Record<string, string> = {};
    if (kind !== "CONFIG" && !unit) p.unit = "Choose what this applies to.";
    if (!campusId) p.campus = "Choose a Campus.";
    if (type === "facility" && !facilityId) p.facility = "Choose a facility.";
    if (!from) p.from = "Enter the first day.";
    if (to && from && to <= from) p.to = "The end date must be after the first day.";
    setErrors(p);
    if (Object.keys(p).length) return;
    const target = {
      target_kind: kind,
      level_id: kind === "LEVEL" ? Number(unit) : null,
      class_id: kind === "CLASS" ? Number(unit) : null,
      stream_id: kind === "STREAM" ? Number(unit) : null,
      section_id: kind === "SECTION" ? Number(unit) : null,
    };
    const common = { ...target, campus_id: Number(campusId), is_primary: primary, effective_from: from, effective_to: to || null };
    const result = await run((): Promise<ApiResult<Association>> =>
      type === "campus"
        ? createCampusAssociation(organizationId, schoolId, config.id, common)
        : createFacilityAssociation(organizationId, schoolId, config.id, { ...common, facility_id: Number(facilityId) }),
    );
    if (result?.ok) onDone(type === "campus" ? "Campus association recorded." : "Facility association recorded.");
  }

  return (
    <FormDialog
      title={type === "campus" ? "Add Campus association" : "Add facility association"}
      submitLabel="Record association"
      pending={pending}
      onSubmit={() => void submit()}
      onClose={onClose}
    >
      <p className="text-sm text-secondary">
        The Campus must be assigned to this School for the whole period, and the dates must sit inside the configuration’s own dates (from{" "}
        {formatDate(config.effective_from)}{config.effective_to ? ` until ${formatDate(config.effective_to)}` : ""}).
      </p>
      <div className="grid gap-4 sm:grid-cols-2">
        <FormField label="Applies to">
          {(p) => (
            <Select {...p} value={kind} onChange={(e) => { setKind(e.target.value as AssociationTarget); setUnit(""); }}>
              {(Object.keys(KINDS) as AssociationTarget[]).map((k) => (
                <option key={k} value={k}>{KINDS[k]}</option>
              ))}
            </Select>
          )}
        </FormField>
        {kind !== "CONFIG" && (
          <FormField label={KINDS[kind].replace("A ", "").replace(/^./, (c) => c.toUpperCase())} error={errors.unit}>
            {(p) => (
              <Select {...p} value={unit} onChange={(e) => setUnit(e.target.value)}>
                <option value="">Choose…</option>
                {options.map((o) => (
                  <option key={o.id} value={o.id}>{o.label}</option>
                ))}
              </Select>
            )}
          </FormField>
        )}
      </div>
      <FormField label="Campus" error={errors.campus}>
        {(p) => (
          <Select {...p} value={campusId} onChange={(e) => { setCampusId(e.target.value); setFacilityId(""); }}>
            <option value="">Choose…</option>
            {campusList.map((c) => (
              <option key={c.id} value={c.id}>{c.name}</option>
            ))}
          </Select>
        )}
      </FormField>
      {type === "facility" && (
        <FormField label="Facility" error={errors.facility} hint="Only active facilities of the chosen Campus are offered.">
          {(p) => (
            <Select {...p} value={facilityId} disabled={!campusId} onChange={(e) => setFacilityId(e.target.value)}>
              <option value="">Choose…</option>
              {facilityList.map((f) => (
                <option key={f.id} value={f.id}>{`${f.name} (${f.facility_code})`}</option>
              ))}
            </Select>
          )}
        </FormField>
      )}
      <div className="grid gap-4 sm:grid-cols-2">
        <FormField label="From" error={errors.from}>
          {(p) => <Input {...p} type="date" value={from} onChange={(e) => setFrom(e.target.value)} />}
        </FormField>
        <FormField label="Until" optional error={errors.to} hint="The first day it no longer applies.">
          {(p) => <Input {...p} type="date" value={to} onChange={(e) => setTo(e.target.value)} />}
        </FormField>
      </div>
      <Checkbox checked={primary} onChange={(e) => setPrimary(e.target.checked)}>Primary location for this part of the structure</Checkbox>
      <ActionError failure={failure} forbidden={FORBIDDEN} />
    </FormDialog>
  );
}

function EditDialog({
  organizationId,
  schoolId,
  configId,
  row,
  isCampus,
  onClose,
  onDone,
}: {
  organizationId: number;
  schoolId: number;
  configId: number;
  row: Association;
  isCampus: boolean;
  onClose: () => void;
  onDone: (message: string) => void;
}) {
  const [primary, setPrimary] = useState(row.is_primary);
  const [from, setFrom] = useState(row.effective_from);
  const [to, setTo] = useState(row.effective_to ?? "");
  const [errors, setErrors] = useState<Record<string, string>>({});
  const { pending, failure, run } = useAction();

  async function submit() {
    const p: Record<string, string> = {};
    if (!from) p.from = "Enter the first day.";
    if (to && from && to <= from) p.to = "The end date must be after the first day.";
    setErrors(p);
    if (Object.keys(p).length) return;
    const changes = {
      ...(primary !== row.is_primary ? { is_primary: primary } : {}),
      ...(from !== row.effective_from ? { effective_from: from } : {}),
      ...(to !== (row.effective_to ?? "") ? (to ? { effective_to: to } : { clear_effective_to: true }) : {}),
    };
    if (Object.keys(changes).length === 0) return onClose();
    const result = await run((): Promise<ApiResult<Association>> =>
      isCampus
        ? updateCampusAssociation(organizationId, schoolId, configId, row.id, row.row_version, changes)
        : updateFacilityAssociation(organizationId, schoolId, configId, row.id, row.row_version, changes),
    );
    if (result?.ok) onDone("Association updated.");
  }

  return (
    <FormDialog title="Edit association" submitLabel="Save changes" pending={pending} onSubmit={() => void submit()} onClose={onClose}>
      <p className="text-sm text-secondary">What it applies to, the Campus and the facility are fixed. To place a part of the structure elsewhere, end this association and add a new one.</p>
      <div className="grid gap-4 sm:grid-cols-2">
        <FormField label="From" error={errors.from}>
          {(p) => <Input {...p} type="date" value={from} onChange={(e) => setFrom(e.target.value)} />}
        </FormField>
        <FormField label="Until" optional error={errors.to} hint="Leave blank for no end date.">
          {(p) => <Input {...p} type="date" value={to} onChange={(e) => setTo(e.target.value)} />}
        </FormField>
      </div>
      <Checkbox checked={primary} onChange={(e) => setPrimary(e.target.checked)}>Primary location for this part of the structure</Checkbox>
      <ActionError failure={failure} forbidden={FORBIDDEN} />
    </FormDialog>
  );
}

function EndDialog({
  organizationId,
  schoolId,
  configId,
  row,
  isCampus,
  today,
  onClose,
  onDone,
}: {
  organizationId: number;
  schoolId: number;
  configId: number;
  row: Association;
  isCampus: boolean;
  today: string;
  onClose: () => void;
  onDone: (message: string) => void;
}) {
  const earliest = today > row.effective_from ? today : row.effective_from;
  const [to, setTo] = useState("");
  const [error, setError] = useState<string>();
  const { pending, failure, run } = useAction();

  async function submit() {
    if (!to) return setError("Enter the first day it no longer applies.");
    if (to <= row.effective_from) return setError("The end date must be after the first day.");
    setError(undefined);
    const result = await run((): Promise<ApiResult<Association>> =>
      isCampus
        ? endCampusAssociation(organizationId, schoolId, configId, row.id, row.row_version, to)
        : endFacilityAssociation(organizationId, schoolId, configId, row.id, row.row_version, to),
    );
    if (result?.ok) onDone("Association ended. It stays visible as history.");
  }

  return (
    <FormDialog title="End association" submitLabel="End association" danger pending={pending} onSubmit={() => void submit()} onClose={onClose}>
      <p className="text-sm text-secondary">
        Choose the first day this association no longer applies. Days before it keep the association as history. The server refuses a date that is earlier than{" "}
        {formatDate(earliest)}.
      </p>
      <FormField label="No longer applies from" error={error}>
        {(p) => <Input {...p} type="date" value={to} onChange={(e) => setTo(e.target.value)} />}
      </FormField>
      <ActionError failure={failure} forbidden={FORBIDDEN} />
    </FormDialog>
  );
}
