"use client";

/**
 * The school's General Register (STU-005): one row per student record, current and ended, with the register
 * entry state and, for people who may see them, the admission and GR numbers. It reads the server's REGISTER
 * report and its CSV export; there is no second register. Number changes and register entries are made on the
 * student's own "Numbers and register" tab, where the permissions for each action are checked.
 */

import Link from "next/link";
import { useState } from "react";

import { ActionError, ResourceView, useAction } from "@/components/api-states";
import { saveFile } from "@/components/trusts/document-common";
import { Badge, Button, DataTable, EmptyState, FormField, Notice, Pagination, Section, Select, linkClass } from "@/design-system";
import { exportRegisterReport, runRegisterReport, type RegisterReportRow } from "@/lib/api/student-registers";
import { formatDate } from "@/lib/format";
import { useResource } from "@/lib/use-resource";

import { NotPermitted, useStudentScope } from "./common";

export const REGISTER_PERM = { report: "student_report.view", export: "student_report.export", view: "student.view" } as const;
const LIMIT = 50;

export function GeneralRegister() {
  const { trust, schoolId, valid, base, can } = useStudentScope();
  const allowed = can(REGISTER_PERM.report) && can(REGISTER_PERM.view);
  const canExport = can(REGISTER_PERM.export);
  const [status, setStatus] = useState("");
  const [offset, setOffset] = useState(0);
  const exporting = useAction();
  const [exported, setExported] = useState(false);

  const { resource, retry } = useResource(async () => {
    if (!valid || !allowed) {
      return { ok: false as const, kind: "forbidden" as const, message: "Your permissions for this school do not include the General Register." };
    }
    return runRegisterReport(trust.id, schoolId, { status: status || undefined, limit: LIMIT, offset });
  }, `register-${trust.id}-${schoolId}-${allowed}-${status}-${offset}`);

  if (!valid) return <NotPermitted>This address is not valid.</NotPermitted>;
  if (!allowed) return <NotPermitted>Your permissions for this school do not include the General Register.</NotPermitted>;

  async function download() {
    setExported(false);
    const result = await exporting.run(() => exportRegisterReport(trust.id, schoolId, { status: status || undefined }));
    if (result?.ok) {
      saveFile(result.data.blob, result.data.filename);
      setExported(true);
    }
  }

  const hasNumbers = (rows: RegisterReportRow[]) => rows.some((r) => "admission_number" in r || "gr_number" in r);

  return (
    <div className="space-y-4">
      <nav aria-label="Breadcrumb">
        <Link className={linkClass} href={base}>
          ← Back to students
        </Link>
      </nav>
      <Section
        title="General Register"
        description="Every student record this school holds, with its register entry. Open a student to issue or correct numbers and to manage the register entry."
        actions={
          canExport ? (
            <Button onClick={() => void download()} disabled={exporting.pending}>
              Export as CSV
            </Button>
          ) : undefined
        }
      >
        {exported && <Notice tone="success">The register was exported using the filter shown. The file is bounded by the server and protects spreadsheet formulas.</Notice>}
        <ActionError failure={exporting.failure} forbidden="Your permissions do not allow exporting the register." />
        <div className="max-w-xs">
          <FormField label="Record status">
            {(props) => (
              <Select
                {...props}
                value={status}
                onChange={(e) => {
                  setStatus(e.target.value);
                  setOffset(0);
                }}
              >
                <option value="">All records</option>
                <option value="ACTIVE">Active at this school</option>
                <option value="ENDED">Ended at this school</option>
              </Select>
            )}
          </FormField>
        </div>
        <ResourceView resource={resource} onRetry={retry} label="Loading the General Register">
          {(page) =>
            page.rows.length === 0 ? (
              <EmptyState title="No records">No student record matches this filter.</EmptyState>
            ) : (
              <div className="space-y-3">
                <DataTable
                  label="General Register"
                  rows={page.rows}
                  rowKey={(r) => r.record_id}
                  columns={[
                    {
                      header: "Student",
                      cell: (r) => (
                        <Link className={linkClass} href={`${base}/${r.student_id}`}>
                          {r.full_name ?? `Student ${r.student_id}`}
                        </Link>
                      ),
                    },
                    ...(hasNumbers(page.rows)
                      ? [
                          { header: "Admission number", cell: (r: RegisterReportRow) => <span className="font-mono">{r.admission_number ?? "—"}</span> },
                          { header: "GR number", cell: (r: RegisterReportRow) => <span className="font-mono">{r.gr_number ?? "—"}</span> },
                        ]
                      : []),
                    { header: "Record", cell: (r) => <Badge tone={r.record_status === "ACTIVE" ? "green" : "grey"}>{r.record_status === "ACTIVE" ? "Active" : "Ended"}</Badge> },
                    { header: "Register entry", cell: (r) => (r.register_status ? r.register_status.toLowerCase() : "Not established") },
                    {
                      header: "Period",
                      nowrap: true,
                      cell: (r) => `${r.started_on ? formatDate(r.started_on) : "—"} – ${r.ended_on ? formatDate(r.ended_on) : "—"}`,
                    },
                    { header: "Origin", cell: (r) => r.record_origin.toLowerCase() },
                  ]}
                />
                {!hasNumbers(page.rows) && (
                  <Notice tone="info">Admission and GR numbers are not shown because your permissions do not include viewing them.</Notice>
                )}
                <Pagination offset={offset} limit={LIMIT} total={page.total} onChange={setOffset} />
              </div>
            )
          }
        </ResourceView>
      </Section>
    </div>
  );
}
