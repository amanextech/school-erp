"use client";

import { useState } from "react";

import { ActionError, ResourceView, useAction } from "@/components/api-states";
import { Badge, Button, Checkbox, DataTable, EmptyState, FormDialog, FormField, Input, Notice, PanelTabs, Section, Select, TabPanel, Textarea, type BadgeTone } from "@/design-system";
import {
  FACILITY_STATUSES,
  createBuilding,
  createFacility,
  createFloor,
  listBuildings,
  listFacilities,
  listFloors,
  updateBuilding,
  updateFacility,
  updateFloor,
  type CampusBuilding,
  type CampusFacility,
  type CampusFloor,
  type FacilityStatus,
} from "@/lib/api/campus-facilities";
import type { Campus } from "@/lib/api/organizations";
import { useResource } from "@/lib/use-resource";

const STATE: Record<FacilityStatus, [BadgeTone, string]> = {
  ACTIVE: ["green", "Active"],
  INACTIVE: ["amber", "Inactive"],
  RETIRED: ["grey", "Retired"],
};
const TYPE_EXAMPLES = "CLASSROOM, LABORATORY, LIBRARY, ADMINISTRATIVE_ROOM, HALL, SPORTS_AREA";
const FORBIDDEN = "You don’t have permission to change this Campus’s buildings and facilities. A Campus shared with other Schools needs shared-Campus authority.";

function State({ status }: { status: FacilityStatus }) {
  const [tone, label] = STATE[status];
  return <Badge tone={tone}>{label}</Badge>;
}

const typeLabel = (t: string) => t.toLowerCase().replace(/_/g, " ").replace(/^./, (c) => c.toUpperCase());

type Dialog =
  | { kind: "building"; row?: CampusBuilding }
  | { kind: "floor"; building: CampusBuilding; row?: CampusFloor }
  | { kind: "facility"; row?: CampusFacility }
  | null;

/**
 * The buildings, floors and facilities of one Campus (SCH-025). Reads follow the server's Campus access rule; the
 * controls are offered to people who hold the Campus management permission and the server decides each change,
 * including for a Campus shared with other Schools. Retired records stay visible as history and cannot be edited.
 */
export function CampusFacilities({ organizationId, campus, canManage }: { organizationId: number; campus: Campus; canManage: boolean }) {
  const [tab, setTab] = useState<"buildings" | "floors" | "facilities">("facilities");
  const [showAll, setShowAll] = useState(false);
  const [dialog, setDialog] = useState<Dialog>(null);
  const [notice, setNotice] = useState<string | null>(null);
  const [version, setVersion] = useState(0);
  const [floorBuilding, setFloorBuilding] = useState<number | null>(null);
  const editable = canManage && campus.status === "ACTIVE";
  const key = `${organizationId}-${campus.id}-${showAll}-${version}`;

  const buildings = useResource(() => listBuildings(organizationId, campus.id, true), `fac-buildings-${organizationId}-${campus.id}-${version}`);
  const facilities = useResource(() => listFacilities(organizationId, campus.id, { includeInactive: showAll }), `fac-list-${key}`);
  const allBuildings = buildings.resource.state === "ready" ? buildings.resource.data.items : [];
  const shownBuildings = showAll ? allBuildings : allBuildings.filter((b) => b.status === "ACTIVE");
  const chosenBuilding = allBuildings.find((b) => b.id === floorBuilding) ?? shownBuildings[0] ?? null;
  const floors = useResource(
    async () => (chosenBuilding ? listFloors(organizationId, campus.id, chosenBuilding.id, true) : { ok: true as const, data: { items: [] as CampusFloor[] } }),
    `fac-floors-${organizationId}-${campus.id}-${chosenBuilding?.id ?? 0}-${version}`,
  );
  // Every floor of the Campus, so a facility's location can be named.
  const floorNames = useResource(
    async () => {
      const all: CampusFloor[] = [];
      for (const b of allBuildings) {
        const r = await listFloors(organizationId, campus.id, b.id, true);
        if (!r.ok) return r;
        all.push(...r.data.items);
      }
      return { ok: true as const, data: all };
    },
    `fac-floor-names-${organizationId}-${campus.id}-${allBuildings.length}-${version}`,
  );
  const floorLabel = new Map((floorNames.resource.state === "ready" ? floorNames.resource.data : []).map((f) => [f.id, f.label]));
  const buildingName = new Map(allBuildings.map((b) => [b.id, b.name]));

  function done(message: string) {
    setDialog(null);
    setNotice(message);
    setVersion((v) => v + 1);
  }

  return (
    <Section
      title="Buildings, floors and facilities"
      description="The physical spaces of this Campus. Asset maintenance, depreciation and inventory are not recorded here."
      actions={
        editable ? (
          <div className="flex flex-wrap gap-2">
            <Button onClick={() => setDialog({ kind: "building" })}>Add building</Button>
            <Button variant="primary" onClick={() => setDialog({ kind: "facility" })}>Add facility</Button>
          </div>
        ) : undefined
      }
    >
      <div className="space-y-4">
        {campus.status !== "ACTIVE" && <Notice tone="warning">This Campus is inactive. Its facilities are kept as history and cannot be changed.</Notice>}
        {!canManage && <Notice>You can view buildings and facilities. Changing them needs the Campus management permission.</Notice>}
        {notice && <Notice tone="success">{notice}</Notice>}
        <Checkbox checked={showAll} onChange={(e) => setShowAll(e.target.checked)}>Show inactive and retired records</Checkbox>
        <PanelTabs
          label="Campus facility sections"
          idPrefix="facility"
          tabs={[
            { id: "facilities" as const, label: "Facilities" },
            { id: "buildings" as const, label: "Buildings" },
            { id: "floors" as const, label: "Floors" },
          ]}
          value={tab}
          onChange={setTab}
        />
        <TabPanel idPrefix="facility" id={tab}>
          {tab === "facilities" && (
            <ResourceView resource={facilities.resource} onRetry={facilities.retry} label="Loading facilities">
              {(data) =>
                data.items.length === 0 ? (
                  <EmptyState title="No facilities recorded">{showAll ? "This Campus has no facilities." : "This Campus has no active facilities."}</EmptyState>
                ) : (
                  <DataTable
                    label="Campus facilities"
                    rows={data.items}
                    rowKey={(f) => f.id}
                    columns={[
                      { header: "Code", cell: (f) => f.facility_code, nowrap: true },
                      { header: "Facility", cell: (f) => <span className="font-semibold text-heading">{f.name}</span> },
                      { header: "Type", cell: (f) => typeLabel(f.facility_type) },
                      {
                        header: "Location",
                        cell: (f) =>
                          f.building_id
                            ? `${buildingName.get(f.building_id) ?? `Building ${f.building_id}`}${f.floor_id ? ` · ${floorLabel.get(f.floor_id) ?? `Floor ${f.floor_id}`}` : ""}`
                            : "Campus level",
                      },
                      { header: "Capacity", cell: (f) => (f.physical_capacity ? `${f.physical_capacity} seats` : "Not recorded"), nowrap: true },
                      { header: "Status", cell: (f) => <State status={f.status} /> },
                      {
                        header: "Action",
                        cell: (f) =>
                          editable && f.status !== "RETIRED" ? (
                            <Button onClick={() => setDialog({ kind: "facility", row: f })} aria-label={`Edit facility ${f.name}`}>Edit</Button>
                          ) : (
                            <span className="text-sm text-secondary">{f.status === "RETIRED" ? "History" : "—"}</span>
                          ),
                      },
                    ]}
                  />
                )
              }
            </ResourceView>
          )}
          {tab === "buildings" && (
            <ResourceView resource={buildings.resource} onRetry={buildings.retry} label="Loading buildings">
              {() =>
                shownBuildings.length === 0 ? (
                  <EmptyState title="No buildings recorded">{showAll ? "This Campus has no buildings." : "This Campus has no active buildings."}</EmptyState>
                ) : (
                  <DataTable
                    label="Campus buildings"
                    rows={shownBuildings}
                    rowKey={(b) => b.id}
                    columns={[
                      { header: "Code", cell: (b) => b.building_code, nowrap: true },
                      { header: "Building", cell: (b) => <span className="font-semibold text-heading">{b.name}</span> },
                      { header: "Description", cell: (b) => b.description ?? "—" },
                      { header: "Status", cell: (b) => <State status={b.status} /> },
                      {
                        header: "Action",
                        cell: (b) => (
                          <div className="flex flex-wrap gap-2">
                            <Button onClick={() => { setFloorBuilding(b.id); setTab("floors"); }} aria-label={`View floors of ${b.name}`}>Floors</Button>
                            {editable && b.status !== "RETIRED" && (
                              <Button onClick={() => setDialog({ kind: "building", row: b })} aria-label={`Edit building ${b.name}`}>Edit</Button>
                            )}
                          </div>
                        ),
                      },
                    ]}
                  />
                )
              }
            </ResourceView>
          )}
          {tab === "floors" && (
            <div className="space-y-3">
              {shownBuildings.length === 0 ? (
                <EmptyState title="No buildings recorded">Add a building before adding its floors.</EmptyState>
              ) : (
                <>
                  <div className="flex flex-wrap items-end gap-2">
                    <FormField label="Building">
                      {(p) => (
                        <Select {...p} value={String(chosenBuilding?.id ?? "")} onChange={(e) => setFloorBuilding(Number(e.target.value))}>
                          {shownBuildings.map((b) => (
                            <option key={b.id} value={b.id}>{`${b.name} (${b.building_code})`}</option>
                          ))}
                        </Select>
                      )}
                    </FormField>
                    {editable && chosenBuilding && chosenBuilding.status === "ACTIVE" && (
                      <Button onClick={() => setDialog({ kind: "floor", building: chosenBuilding })}>Add floor</Button>
                    )}
                  </div>
                  <ResourceView resource={floors.resource} onRetry={floors.retry} label="Loading floors">
                    {(data) => {
                      const rows = showAll ? data.items : data.items.filter((f) => f.status === "ACTIVE");
                      return rows.length === 0 ? (
                        <EmptyState title="No floors recorded">{`${chosenBuilding?.name ?? "This building"} has no ${showAll ? "" : "active "}floors.`}</EmptyState>
                      ) : (
                        <DataTable
                          label="Building floors"
                          rows={rows}
                          rowKey={(f) => f.id}
                          columns={[
                            { header: "Code", cell: (f) => f.floor_code, nowrap: true },
                            { header: "Floor", cell: (f) => <span className="font-semibold text-heading">{f.label}</span> },
                            { header: "Order", cell: (f) => f.display_order, nowrap: true },
                            { header: "Status", cell: (f) => <State status={f.status} /> },
                            {
                              header: "Action",
                              cell: (f) =>
                                editable && chosenBuilding && f.status !== "RETIRED" ? (
                                  <Button onClick={() => setDialog({ kind: "floor", building: chosenBuilding, row: f })} aria-label={`Edit floor ${f.label}`}>Edit</Button>
                                ) : (
                                  <span className="text-sm text-secondary">{f.status === "RETIRED" ? "History" : "—"}</span>
                                ),
                            },
                          ]}
                        />
                      );
                    }}
                  </ResourceView>
                </>
              )}
            </div>
          )}
        </TabPanel>
      </div>

      {dialog?.kind === "building" && (
        <BuildingDialog organizationId={organizationId} campusId={campus.id} row={dialog.row} onClose={() => setDialog(null)} onDone={done} />
      )}
      {dialog?.kind === "floor" && (
        <FloorDialog organizationId={organizationId} campusId={campus.id} building={dialog.building} row={dialog.row} onClose={() => setDialog(null)} onDone={done} />
      )}
      {dialog?.kind === "facility" && (
        <FacilityDialog
          organizationId={organizationId}
          campusId={campus.id}
          row={dialog.row}
          buildings={allBuildings.filter((b) => b.status === "ACTIVE")}
          onClose={() => setDialog(null)}
          onDone={done}
        />
      )}
    </Section>
  );
}

function StatusField({ value, onChange }: { value: FacilityStatus; onChange: (s: FacilityStatus) => void }) {
  return (
    <FormField label="Status" hint="Retired is permanent: the record stays as history and can no longer be edited.">
      {(p) => (
        <Select {...p} value={value} onChange={(e) => onChange(e.target.value as FacilityStatus)}>
          {FACILITY_STATUSES.map((s) => (
            <option key={s} value={s}>{STATE[s][1]}</option>
          ))}
        </Select>
      )}
    </FormField>
  );
}

interface DialogProps { organizationId: number; campusId: number; onClose: () => void; onDone: (message: string) => void }

function BuildingDialog({ organizationId, campusId, row, onClose, onDone }: DialogProps & { row?: CampusBuilding }) {
  const [code, setCode] = useState("");
  const [name, setName] = useState(row?.name ?? "");
  const [description, setDescription] = useState(row?.description ?? "");
  const [status, setStatus] = useState<FacilityStatus>(row?.status ?? "ACTIVE");
  const [errors, setErrors] = useState<Record<string, string>>({});
  const { pending, failure, run } = useAction();

  async function submit() {
    const p: Record<string, string> = {};
    if (!name.trim()) p.name = "Enter the building name.";
    if (!row && !code.trim()) p.code = "Enter a building code, for example MAIN.";
    setErrors(p);
    if (Object.keys(p).length) return;
    const result = await run(() =>
      row
        ? updateBuilding(organizationId, campusId, row.id, row.row_version, {
            ...(name.trim() !== row.name ? { name: name.trim() } : {}),
            ...(description.trim() !== (row.description ?? "") ? { description: description.trim() } : {}),
            ...(status !== row.status ? { status } : {}),
          })
        : createBuilding(organizationId, campusId, { building_code: code.trim().toUpperCase(), name: name.trim(), description: description.trim() || null }),
    );
    if (result?.ok) onDone(row ? "Building updated." : "Building recorded.");
  }

  return (
    <FormDialog title={row ? "Edit building" : "Add building"} submitLabel={row ? "Save changes" : "Record building"} pending={pending} onSubmit={() => void submit()} onClose={onClose}>
      {row ? (
        <p className="text-sm text-secondary">The code is fixed once recorded. A building with active floors or facilities cannot be made inactive or retired.</p>
      ) : (
        <FormField label="Building code" error={errors.code} hint="Capital letters, digits, underscore or hyphen; unique on this Campus.">
          {(p) => <Input {...p} maxLength={40} value={code} onChange={(e) => setCode(e.target.value)} />}
        </FormField>
      )}
      <FormField label="Building name" error={errors.name}>
        {(p) => <Input {...p} maxLength={160} value={name} onChange={(e) => setName(e.target.value)} />}
      </FormField>
      <FormField label="Description" optional>
        {(p) => <Textarea {...p} rows={2} maxLength={500} value={description} onChange={(e) => setDescription(e.target.value)} />}
      </FormField>
      {row && <StatusField value={status} onChange={setStatus} />}
      <ActionError failure={failure} forbidden={FORBIDDEN} />
    </FormDialog>
  );
}

function FloorDialog({ organizationId, campusId, building, row, onClose, onDone }: DialogProps & { building: CampusBuilding; row?: CampusFloor }) {
  const [code, setCode] = useState("");
  const [label, setLabel] = useState(row?.label ?? "");
  const [order, setOrder] = useState(String(row?.display_order ?? 0));
  const [status, setStatus] = useState<FacilityStatus>(row?.status ?? "ACTIVE");
  const [errors, setErrors] = useState<Record<string, string>>({});
  const { pending, failure, run } = useAction();

  async function submit() {
    const p: Record<string, string> = {};
    if (!label.trim()) p.label = "Enter the floor name.";
    if (!row && !code.trim()) p.code = "Enter a floor code, for example GF.";
    if (!/^-?\d+$/.test(order.trim())) p.order = "Enter a whole number.";
    setErrors(p);
    if (Object.keys(p).length) return;
    const result = await run(() =>
      row
        ? updateFloor(organizationId, campusId, building.id, row.id, row.row_version, {
            ...(label.trim() !== row.label ? { label: label.trim() } : {}),
            ...(Number(order) !== row.display_order ? { display_order: Number(order) } : {}),
            ...(status !== row.status ? { status } : {}),
          })
        : createFloor(organizationId, campusId, building.id, { floor_code: code.trim().toUpperCase(), label: label.trim(), display_order: Number(order) }),
    );
    if (result?.ok) onDone(row ? "Floor updated." : "Floor recorded.");
  }

  return (
    <FormDialog title={row ? `Edit floor — ${building.name}` : `Add floor — ${building.name}`} submitLabel={row ? "Save changes" : "Record floor"} pending={pending} onSubmit={() => void submit()} onClose={onClose}>
      {!row && (
        <FormField label="Floor code" error={errors.code} hint="Unique within this building.">
          {(p) => <Input {...p} maxLength={40} value={code} onChange={(e) => setCode(e.target.value)} />}
        </FormField>
      )}
      <FormField label="Floor name" error={errors.label}>
        {(p) => <Input {...p} maxLength={120} value={label} onChange={(e) => setLabel(e.target.value)} />}
      </FormField>
      <FormField label="Display order" error={errors.order}>
        {(p) => <Input {...p} inputMode="numeric" value={order} onChange={(e) => setOrder(e.target.value)} />}
      </FormField>
      {row && <StatusField value={status} onChange={setStatus} />}
      <ActionError failure={failure} forbidden={FORBIDDEN} />
    </FormDialog>
  );
}

function FacilityDialog({
  organizationId,
  campusId,
  row,
  buildings,
  onClose,
  onDone,
}: DialogProps & { row?: CampusFacility; buildings: CampusBuilding[] }) {
  const [code, setCode] = useState("");
  const [name, setName] = useState(row?.name ?? "");
  const [type, setType] = useState(row?.facility_type ?? "CLASSROOM");
  const [buildingId, setBuildingId] = useState(row?.building_id ? String(row.building_id) : "");
  const [floorId, setFloorId] = useState(row?.floor_id ? String(row.floor_id) : "");
  const [capacity, setCapacity] = useState(row?.physical_capacity ? String(row.physical_capacity) : "");
  const [description, setDescription] = useState(row?.description ?? "");
  const [status, setStatus] = useState<FacilityStatus>(row?.status ?? "ACTIVE");
  const [errors, setErrors] = useState<Record<string, string>>({});
  const { pending, failure, run } = useAction();
  const floors = useResource(
    async () => (buildingId ? listFloors(organizationId, campusId, Number(buildingId)) : { ok: true as const, data: { items: [] as CampusFloor[] } }),
    `fac-dialog-floors-${organizationId}-${campusId}-${buildingId}`,
  );
  const floorOptions = floors.resource.state === "ready" ? floors.resource.data.items.filter((f) => f.status === "ACTIVE") : [];

  async function submit() {
    const p: Record<string, string> = {};
    if (!name.trim()) p.name = "Enter the facility name.";
    if (!row && !code.trim()) p.code = "Enter a facility code, for example ROOM-101.";
    const kind = type.trim().toUpperCase().replace(/\s+/g, "_");
    if (!/^[A-Z0-9_]{2,40}$/.test(kind)) p.type = "Use 2 to 40 capital letters, digits or underscores.";
    if (capacity.trim() && !/^[1-9]\d*$/.test(capacity.trim())) p.capacity = "Enter a whole number of seats above zero, or leave it blank.";
    setErrors(p);
    if (Object.keys(p).length) return;
    const result = await run(() =>
      row
        ? updateFacility(organizationId, campusId, row.id, row.row_version, {
            ...(name.trim() !== row.name ? { name: name.trim() } : {}),
            ...(kind !== row.facility_type ? { facility_type: kind } : {}),
            ...(description.trim() !== (row.description ?? "") ? { description: description.trim() } : {}),
            ...(capacity.trim()
              ? Number(capacity) !== row.physical_capacity ? { physical_capacity: Number(capacity) } : {}
              : row.physical_capacity ? { clear_physical_capacity: true } : {}),
            ...(status !== row.status ? { status } : {}),
          })
        : createFacility(organizationId, campusId, {
            facility_code: code.trim().toUpperCase(),
            name: name.trim(),
            facility_type: kind,
            building_id: buildingId ? Number(buildingId) : null,
            floor_id: floorId ? Number(floorId) : null,
            description: description.trim() || null,
            physical_capacity: capacity.trim() ? Number(capacity) : null,
          }),
    );
    if (result?.ok) onDone(row ? "Facility updated." : "Facility recorded.");
  }

  return (
    <FormDialog title={row ? "Edit facility" : "Add facility"} submitLabel={row ? "Save changes" : "Record facility"} pending={pending} onSubmit={() => void submit()} onClose={onClose}>
      {row ? (
        <p className="text-sm text-secondary">The code, building and floor are fixed once recorded. A facility with current or future academic associations cannot be made inactive or retired.</p>
      ) : (
        <FormField label="Facility code" error={errors.code} hint="Capital letters, digits, underscore or hyphen; unique on this Campus.">
          {(p) => <Input {...p} maxLength={40} value={code} onChange={(e) => setCode(e.target.value)} />}
        </FormField>
      )}
      <FormField label="Facility name" error={errors.name}>
        {(p) => <Input {...p} maxLength={160} value={name} onChange={(e) => setName(e.target.value)} />}
      </FormField>
      <div className="grid gap-4 sm:grid-cols-2">
        <FormField label="Facility type" error={errors.type} hint={`For example ${TYPE_EXAMPLES}.`}>
          {(p) => <Input {...p} maxLength={40} value={type} onChange={(e) => setType(e.target.value)} />}
        </FormField>
        <FormField label="Physical capacity (seats)" optional error={errors.capacity}>
          {(p) => <Input {...p} inputMode="numeric" value={capacity} onChange={(e) => setCapacity(e.target.value)} />}
        </FormField>
      </div>
      {!row && (
        <div className="grid gap-4 sm:grid-cols-2">
          <FormField label="Building" optional hint="Leave blank for a Campus-level facility.">
            {(p) => (
              <Select {...p} value={buildingId} onChange={(e) => { setBuildingId(e.target.value); setFloorId(""); }}>
                <option value="">Campus level</option>
                {buildings.map((b) => (
                  <option key={b.id} value={b.id}>{`${b.name} (${b.building_code})`}</option>
                ))}
              </Select>
            )}
          </FormField>
          <FormField label="Floor" optional>
            {(p) => (
              <Select {...p} value={floorId} disabled={!buildingId} onChange={(e) => setFloorId(e.target.value)}>
                <option value="">No floor</option>
                {floorOptions.map((f) => (
                  <option key={f.id} value={f.id}>{f.label}</option>
                ))}
              </Select>
            )}
          </FormField>
        </div>
      )}
      <FormField label="Description" optional>
        {(p) => <Textarea {...p} rows={2} maxLength={500} value={description} onChange={(e) => setDescription(e.target.value)} />}
      </FormField>
      {row && <StatusField value={status} onChange={setStatus} />}
      <ActionError failure={failure} forbidden={FORBIDDEN} />
    </FormDialog>
  );
}
