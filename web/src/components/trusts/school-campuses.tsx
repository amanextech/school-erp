"use client";

import { useParams } from "next/navigation";
import { useState } from "react";

import { ResourceView } from "@/components/api-states";
import {
  Button,
  DataTable,
  EmptyState,
  Notice,
  PanelTabs,
  Pagination,
  Section,
  TabPanel,
  StatusBadge,
} from "@/design-system";
import {
  getSchoolCampus,
  pageSchools,
  listSchoolCampuses,
  type Campus,
} from "@/lib/api/organizations";
import { useAccess } from "@/lib/session";
import { listCampuses } from "@/lib/api/campuses";
import { useResource } from "@/lib/use-resource";

import { AssignmentSections } from "./campus-assignments";
import { CampusDetail, CampusFormDialog, CampusStatusDialog, formatAddress } from "./campus-common";
import { useTrust } from "./trust-shell";

const LIMIT = 25;

export function SchoolCampuses({ schoolId: propSchoolId }: { schoolId?: number } = {}) {
  const params = useParams<{ schoolId?: string }>();
  const schoolId = propSchoolId ?? Number(params.schoolId);
  const { trust } = useTrust();
  const { can } = useAccess(trust.id);
  const [offset, setOffset] = useState(0);
  const [selected, setSelected] = useState<Campus | null>(null);
  const [detailError, setDetailError] = useState<string | null>(null);
  const [mode, setMode] = useState<"edit" | "status" | null>(null);
  const [notice, setNotice] = useState<string | null>(null);
  const [version, setVersion] = useState(0);
  const [tab, setTab] = useState<"campuses" | "assignments">("campuses");
  const [adding, setAdding] = useState(false);

  const canView = can("campus.view", schoolId);
  const { resource, retry } = useResource(async () => {
    if (!canView) {
      return {
        ok: false as const,
        kind: "forbidden" as const,
        message: "Your role does not include campus viewing permission for this school.",
      };
    }
    return listSchoolCampuses(trust.id, schoolId, LIMIT, offset);
  }, `school-campuses-${trust.id}-${schoolId}-${offset}-${canView}-${version}`);

  // The server decides what this role may change, including a Campus shared with other Schools.
  const canEdit = can("campus.manage", schoolId);
  // Activation and deactivation are Trust-level lifecycle decisions.
  const canChangeStatus = can("campus.manage");
  const canAssign = can("campus_assignment.manage", schoolId);
  const canAddCampus = can("campus.manage", schoolId) && canAssign;
  const names = useResource(
    () => listCampuses(trust.id, { limit: 100, offset: 0 }),
    `school-campus-names-${trust.id}-${schoolId}-${version}`,
  );
  const campusNames = new Map<number, string>(
    names.resource.state === "ready" ? names.resource.data.items.map((c) => [c.id, c.name]) : [],
  );
  const schools = useResource(() => pageSchools(trust.id, 100, 0), `school-names-${trust.id}`);
  const schoolNames = new Map<number, string>(
    schools.resource.state === "ready" ? schools.resource.data.items.map((x) => [x.id, x.display_name]) : [[schoolId, "This school"]],
  );
  if (!schoolNames.has(schoolId)) schoolNames.set(schoolId, "This school");

  function saved(campus: Campus, message: string) {
    setMode(null);
    setSelected(campus);
    setNotice(message);
    setVersion((v) => v + 1);
  }

  async function openDetail(campusId: number) {
    setDetailError(null);
    setNotice(null);
    const res = await getSchoolCampus(trust.id, schoolId, campusId);
    if (res.ok) setSelected(res.data);
    else setDetailError(res.message);
  }

  return (
    <div className="space-y-4">
      <Notice tone="info">
        Campuses are physical sites owned by the Trust. This list shows the Campuses assigned to this school.
        Assigning a Campus to a school is managed separately, and a Campus shared with other schools can only be
        changed by those who manage shared Campuses.
      </Notice>

      <PanelTabs
        label="School campus sections"
        idPrefix="schoolcampus"
        tabs={[
          { id: "campuses" as const, label: "Assigned campuses" },
          { id: "assignments" as const, label: "Assignments and history" },
        ]}
        value={tab}
        onChange={setTab}
      />

      {tab === "assignments" && (
        <TabPanel idPrefix="schoolcampus" id="assignments">
          <Section
            title="Campus assignments"
            description="Which campuses this school uses now, will use, or has used."
            actions={canAddCampus ? <Button onClick={() => setAdding(true)}>Add new campus</Button> : undefined}
          >
            {notice && <Notice tone="success">{notice}</Notice>}
            <AssignmentSections
              organizationId={trust.id}
              scope={{ schoolId }}
              lockedSchool={schoolId}
              schoolNames={schoolNames}
              campusNames={campusNames}
              canAssign={canAssign}
              canManage={(sid) => can("campus_assignment.manage", sid)}
              refreshKey={version}
              onChanged={(message) => {
                setNotice(message);
                setVersion((v) => v + 1);
              }}
            />
          </Section>
        </TabPanel>
      )}

      {tab === "campuses" && (
      <Section
        title="Assigned Campuses"
        description="Physical campuses currently assigned to this school."
      >
        <ResourceView resource={resource} onRetry={retry} label="Loading campuses">
          {(page) =>
            page.items.length === 0 ? (
              <EmptyState title="No campuses assigned">
                No physical campuses are currently assigned to this school.
              </EmptyState>
            ) : (
              <div className="space-y-3">
                <DataTable
                  label="Assigned campuses"
                  rows={page.items}
                  rowKey={(c) => c.id}
                  columns={[
                    {
                      header: "Campus",
                      cell: (c) => <span className="font-semibold text-heading">{c.name}</span>,
                    },
                    { header: "Code", cell: (c) => c.campus_code ?? "—", nowrap: true },
                    { header: "Address", cell: (c) => formatAddress(c.address_json) },
                    { header: "Status", cell: (c) => <StatusBadge status={c.status} /> },
                    {
                      header: "Action",
                      cell: (c) => (
                        <Button variant="secondary" onClick={() => void openDetail(c.id)}>
                          View details
                        </Button>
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
      )}

      {detailError && <Notice tone="error">{detailError}</Notice>}

      {selected && tab === "campuses" && (
        <CampusDetail
          organizationId={trust.id}
          campus={selected}
          canEdit={canEdit}
          canChangeStatus={canChangeStatus}
          notice={notice}
          schoolNames={schoolNames}
          canAssign={canAssign}
          canManageAssignment={(sid) => can("campus_assignment.manage", sid)}
          refreshKey={version}
          onAssignmentChanged={(message) => {
            setNotice(message);
            setVersion((v) => v + 1);
          }}
          onEdit={() => setMode("edit")}
          onStatus={() => setMode("status")}
          onClose={() => {
            setSelected(null);
            setNotice(null);
          }}
        />
      )}

      {adding && (
        <CampusFormDialog
          organizationId={trust.id}
          schoolId={schoolId}
          onClose={() => setAdding(false)}
          onSaved={(_campus, message) => {
            setAdding(false);
            setNotice(message);
            setVersion((v) => v + 1);
          }}
        />
      )}
      {mode === "edit" && selected && (
        <CampusFormDialog organizationId={trust.id} campus={selected} onClose={() => setMode(null)} onSaved={saved} />
      )}
      {mode === "status" && selected && (
        <CampusStatusDialog organizationId={trust.id} campus={selected} onClose={() => setMode(null)} onSaved={saved} />
      )}
    </div>
  );
}
