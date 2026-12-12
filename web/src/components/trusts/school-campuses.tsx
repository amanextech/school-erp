"use client";

import { useParams } from "next/navigation";
import { useState } from "react";

import { ResourceView } from "@/components/api-states";
import {
  Button,
  DataTable,
  DetailList,
  EmptyState,
  Notice,
  Pagination,
  Section,
  StatusBadge,
} from "@/design-system";
import {
  getSchoolCampus,
  listSchoolCampuses,
  type Campus,
} from "@/lib/api/organizations";
import { formatDateTime } from "@/lib/format";
import { useAccess } from "@/lib/session";
import { useResource } from "@/lib/use-resource";

import { useTrust } from "./trust-shell";

const LIMIT = 25;

function formatAddress(address: Record<string, unknown> | null): string {
  if (!address) return "Not provided";
  const parts = Object.values(address)
    .filter((v): v is string => typeof v === "string" && v.trim().length > 0)
    .map((v) => v.trim());
  return parts.length > 0 ? parts.join(", ") : "Not provided";
}

export function SchoolCampuses({ schoolId: propSchoolId }: { schoolId?: number } = {}) {
  const params = useParams<{ schoolId?: string }>();
  const schoolId = propSchoolId ?? Number(params.schoolId);
  const { trust } = useTrust();
  const { can } = useAccess(trust.id);
  const [offset, setOffset] = useState(0);
  const [selected, setSelected] = useState<Campus | null>(null);
  const [detailError, setDetailError] = useState<string | null>(null);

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
  }, `school-campuses-${trust.id}-${schoolId}-${offset}-${canView}`);

  async function openDetail(campusId: number) {
    setDetailError(null);
    const res = await getSchoolCampus(trust.id, schoolId, campusId);
    if (res.ok) setSelected(res.data);
    else setDetailError(res.message);
  }

  return (
    <div className="space-y-4">
      <Notice tone="info">
        Campuses are shared Trust-level physical sites. Campus creation, school-campus
        assignments, and shared campus edits are managed at Trust level.
      </Notice>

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

      {detailError && <Notice tone="error">{detailError}</Notice>}

      {selected && (
        <Section
          title={`Campus Details — ${selected.name}`}
          actions={
            <Button variant="secondary" onClick={() => setSelected(null)}>
              Close
            </Button>
          }
        >
          <DetailList
            items={[
              ["Campus name", selected.name],
              ["Campus code", selected.campus_code ?? "Not assigned"],
              ["Address", formatAddress(selected.address_json)],
              ["Status", <StatusBadge key="status" status={selected.status} />],
              ["Last updated", formatDateTime(selected.updated_at)],
            ]}
          />
        </Section>
      )}
    </div>
  );
}
