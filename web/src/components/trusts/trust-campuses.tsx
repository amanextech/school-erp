"use client";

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
  Select,
  FormField,
  StatusBadge,
} from "@/design-system";
import { getCampus, listCampuses, type CampusStatus } from "@/lib/api/campuses";
import { pageSchools, type Campus } from "@/lib/api/organizations";
import { useAccess } from "@/lib/session";
import { useResource } from "@/lib/use-resource";

import { AssignmentSections } from "./campus-assignments";
import { CampusDetail, CampusFormDialog, CampusStatusDialog, formatAddress } from "./campus-common";
import { useTrust } from "./trust-shell";

const PAGE = 20;

/** The institution-level Campus register of one Trust. */
export function TrustCampuses() {
  const { trust } = useTrust();
  const { can } = useAccess(trust.id);
  const canManage = can("campus.manage");
  const [status, setStatus] = useState<CampusStatus | "">("");
  const [offset, setOffset] = useState(0);
  const [version, setVersion] = useState(0);
  const [selected, setSelected] = useState<Campus | null>(null);
  const [detailError, setDetailError] = useState<string | null>(null);
  const [mode, setMode] = useState<"create" | "edit" | "status" | null>(null);
  const [notice, setNotice] = useState<string | null>(null);
  const [tab, setTab] = useState<"campuses" | "assignments">("campuses");
  const [fSchool, setFSchool] = useState("");
  const [fCampus, setFCampus] = useState("");

  const { resource, retry } = useResource(
    () => listCampuses(trust.id, { status, limit: PAGE, offset }),
    `trust-campuses-${trust.id}-${status}-${offset}-${version}`,
  );
  const schools = useResource(() => pageSchools(trust.id, 100, 0), `campus-school-names-${trust.id}`);
  const allCampuses = useResource(
    () => listCampuses(trust.id, { limit: 100, offset: 0 }),
    `campus-names-${trust.id}-${version}`,
  );
  const campusNames = new Map<number, string>(
    allCampuses.resource.state === "ready" ? allCampuses.resource.data.items.map((c) => [c.id, c.name]) : [],
  );
  const canAssign = can("campus_assignment.manage");
  const schoolNames = new Map<number, string>(
    schools.resource.state === "ready" ? schools.resource.data.items.map((s) => [s.id, s.display_name]) : [],
  );

  async function open(id: number) {
    setDetailError(null);
    setNotice(null);
    const res = await getCampus(trust.id, id);
    if (res.ok) setSelected(res.data);
    else setDetailError(res.message);
  }

  function saved(campus: Campus, message: string) {
    setMode(null);
    setSelected(campus);
    setNotice(message);
    setVersion((v) => v + 1);
  }

  return (
    <div className="space-y-4">
      <Notice tone="info">
        Campuses are physical sites owned by the Trust and shared by its Schools. Which School uses a Campus is
        recorded separately as a School–Campus assignment.
      </Notice>

      {notice && !selected && <Notice tone="success">{notice}</Notice>}

      <PanelTabs
        label="Campus sections"
        idPrefix="campus"
        tabs={[
          { id: "campuses" as const, label: "Campuses" },
          { id: "assignments" as const, label: "School assignments" },
        ]}
        value={tab}
        onChange={setTab}
      />

      {tab === "assignments" && (
        <TabPanel idPrefix="campus" id="assignments">
          <Section title="School–Campus assignments" description="Which schools use which campuses, and for what period.">
            <div className="mb-3 grid gap-3 sm:grid-cols-2">
              <FormField label="School">
                {(props) => (
                  <Select {...props} value={fSchool} onChange={(e) => setFSchool(e.target.value)}>
                    <option value="">All schools</option>
                    {[...schoolNames].map(([id, name]) => (
                      <option key={id} value={id}>{name}</option>
                    ))}
                  </Select>
                )}
              </FormField>
              <FormField label="Campus">
                {(props) => (
                  <Select {...props} value={fCampus} onChange={(e) => setFCampus(e.target.value)}>
                    <option value="">All campuses</option>
                    {[...campusNames].map(([id, name]) => (
                      <option key={id} value={id}>{name}</option>
                    ))}
                  </Select>
                )}
              </FormField>
            </div>
            {notice && <Notice tone="success">{notice}</Notice>}
            <AssignmentSections
              organizationId={trust.id}
              scope={{ schoolId: fSchool ? Number(fSchool) : undefined, campusId: fCampus ? Number(fCampus) : undefined }}
              lockedSchool={fSchool ? Number(fSchool) : undefined}
              lockedCampus={fCampus ? Number(fCampus) : undefined}
              schoolNames={schoolNames}
              campusNames={campusNames}
              canAssign={canAssign}
              canManage={(schoolId) => can("campus_assignment.manage", schoolId)}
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
        title="Campuses"
        description="Every Campus of this Trust."
        actions={
          canManage ? (
            <Button onClick={() => setMode("create")}>Add campus</Button>
          ) : undefined
        }
      >
        <div className="mb-3 max-w-xs">
          <FormField label="Status">
            {(props) => (
              <Select
                {...props}
                value={status}
                onChange={(e) => {
                  setStatus(e.target.value as CampusStatus | "");
                  setOffset(0);
                }}
              >
                <option value="">All</option>
                <option value="ACTIVE">Active</option>
                <option value="INACTIVE">Inactive</option>
              </Select>
            )}
          </FormField>
        </div>
        <ResourceView resource={resource} onRetry={retry} label="Loading campuses">
          {(page) =>
            page.items.length === 0 ? (
              <div className="space-y-3">
                <EmptyState title="No campuses yet">
                  {status ? "No campuses match this status." : "No campus has been recorded for this Trust."}
                </EmptyState>
                {canManage && !status && (
                  <div className="text-center">
                    <Button onClick={() => setMode("create")}>Add campus</Button>
                  </div>
                )}
              </div>
            ) : (
              <div className="space-y-3">
                <DataTable
                  label="Campuses"
                  rows={page.items}
                  rowKey={(c) => c.id}
                  columns={[
                    { header: "Campus", cell: (c) => <span className="font-semibold text-heading">{c.name}</span> },
                    { header: "Code", cell: (c) => c.campus_code ?? "—", nowrap: true },
                    { header: "Address", cell: (c) => formatAddress(c.address_json) },
                    { header: "Status", cell: (c) => <StatusBadge status={c.status} /> },
                    {
                      header: "Action",
                      cell: (c) => (
                        <Button variant="secondary" aria-label={`View ${c.name}`} onClick={() => void open(c.id)}>
                          View
                        </Button>
                      ),
                    },
                  ]}
                />
                <Pagination offset={offset} limit={PAGE} total={page.total} onChange={setOffset} />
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
          canEdit={canManage}
          canChangeStatus={canManage}
          schoolNames={schoolNames}
          notice={notice}
          canAssign={canAssign}
          canManageAssignment={(schoolId) => can("campus_assignment.manage", schoolId)}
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

      {mode === "create" && (
        <CampusFormDialog organizationId={trust.id} onClose={() => setMode(null)} onSaved={saved} />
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
