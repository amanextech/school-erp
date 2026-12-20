"use client";

/**
 * Existing-student imports (STU-008). An upload only prepares a preview: nothing is created until an authorized
 * person confirms. Row numbers are the file's own (the line of the CSV or the row of the worksheet). Look-alikes are
 * never merged; they wait for a recorded decision. Numbers from the old system are shown with the server's verdict
 * and are never replaced here. Row values are not returned by the server after preview, so the table shows outcomes
 * and reasons, not names.
 */

import Link from "next/link";
import { useParams, useRouter, useSearchParams } from "next/navigation";
import { useState } from "react";

import { ActionError, ConfirmDialog, ResourceView, useAction } from "@/components/api-states";
import {
  Badge,
  Button,
  DataTable,
  EmptyState,
  FormDialog,
  FormField,
  Input,
  Notice,
  Pagination,
  Section,
  Select,
  StatCard,
  Textarea,
  linkClass,
  type BadgeTone,
} from "@/design-system";
import {
  IMPORT_FIELDS,
  cancelImport,
  decideImportRow,
  executeImport,
  getImport,
  listImportRows,
  listImports,
  uploadImport,
  type ImportJob,
  type ImportRow,
} from "@/lib/api/student-registers";
import { formatDateTime } from "@/lib/format";
import { useResource } from "@/lib/use-resource";

import { NotPermitted, useStudentScope } from "./common";

export const IMPORT_PERM = {
  view: "student_import.view",
  upload: "student_import.upload",
  execute: "student_import.execute",
  legacy: "student_identifier.correct",
  duplicateReview: "student_duplicate.review",
} as const;

const MAX_BYTES = 2 * 1024 * 1024;
const ACCEPT = ".csv,.xlsx,text/csv,application/vnd.openxmlformats-officedocument.spreadsheetml.sheet";
const ROWS_PER_PAGE = 100;

const OUTCOMES: Record<string, [BadgeTone, string]> = {
  VALID: ["green", "Ready"],
  INVALID: ["red", "Rejected"],
  POSSIBLE_DUPLICATE: ["amber", "Possible duplicate"],
  NUMBER_CONFLICT: ["red", "Number conflict"],
  REQUIRES_REVIEW: ["amber", "Needs review"],
};

const CODE_TEXT: Record<string, string> = {
  NAME_REQUIRED: "The name is missing.",
  ROW_TOO_WIDE: "The row has a value beyond the last named column; it would have been lost.",
  INVALID_SPREADSHEET_DATE: "A spreadsheet date cell could not be read.",
  INVALID_DATE_OF_BIRTH: "The date of birth is not a valid date.",
  DATE_OF_BIRTH_DATE_FORMAT_NOT_SELECTED: "The date of birth is written day/month/year but that date format was not chosen.",
  DATE_OF_BIRTH_NUMERIC_DATE_NOT_ACCEPTED: "The date of birth is a bare number, not a date.",
  INVALID_JOINED_ON: "The joining date is not valid.",
  ADMISSION_NO_TAKEN: "This admission number is already issued to another student.",
  GR_NO_TAKEN: "This GR number is already issued to another student.",
  ADMISSION_NO_SCHEME_OVERLAP: "This admission number lies in the range the school’s numbering scheme still issues, so it could collide with a future number.",
  ADMISSION_NO_REPEATED_IN_FILE: "This admission number appears more than once in the file.",
  GR_NO_REPEATED_IN_FILE: "This GR number appears more than once in the file.",
  LEGACY_ADMISSION_NO: "An admission number from outside the scheme. It is recorded only by a person with the number-correction permission.",
  GR_NUMBER_NOT_ISSUED: "The GR number is reported only. A register entry is created through its own workflow.",
  POSSIBLE_DUPLICATE_OF_EXISTING: "Looks like a student this school already holds. Nothing is merged; a reviewer decides.",
  POSSIBLE_DUPLICATE_IN_FILE: "Looks like another row in this file. Nothing is merged; a reviewer decides.",
  ACADEMIC_CONFIG_MISSING: "A class or year is given but the school has no academic year set up.",
  PLACEMENT_NOT_IMPORTED: "A class or year is given. This import does not create enrollments, so a reviewer must decide.",
};
const EXEC_CODE_TEXT: Record<string, string> = {
  REVIEW_PENDING: "Skipped: no decision was recorded.",
  SKIPPED_BY_REVIEWER: "Skipped by the reviewer.",
  INVALID: "Skipped: the row was rejected in the preview.",
  NUMBER_CONFLICT: "Skipped: a number conflict.",
  ADMISSION_NO_TAKEN: "Not imported: the admission number was issued after the preview.",
  ADMISSION_NO_SCHEME_OVERLAP: "Not imported: the admission number overlaps the scheme’s range.",
};
const codeText = (code: string) => CODE_TEXT[code] ?? EXEC_CODE_TEXT[code] ?? code.replaceAll("_", " ").toLowerCase();

const STATUS_TEXT: Record<string, [BadgeTone, string]> = {
  PREVIEWED: ["blue", "Preview — nothing imported yet"],
  COMPLETED: ["green", "Completed"],
  COMPLETED_WITH_ERRORS: ["amber", "Completed with some rows not imported"],
  CANCELLED: ["grey", "Cancelled"],
};

// --- list and upload ---------------------------------------------------------------------------

export function StudentImports() {
  const { trust, schoolId, valid, base, can } = useStudentScope();
  const canView = can(IMPORT_PERM.view);
  const canUpload = can(IMPORT_PERM.upload);
  const [offset, setOffset] = useState(0);
  const { resource, retry } = useResource(async () => {
    if (!valid || !canView) return { ok: false as const, kind: "forbidden" as const, message: "Your permissions for this school do not include viewing imports." };
    return listImports(trust.id, schoolId, 50, offset);
  }, `imports-${trust.id}-${schoolId}-${canView}-${offset}`);

  if (!valid) return <NotPermitted>This address is not valid.</NotPermitted>;
  if (!canView && !canUpload) return <NotPermitted>Your permissions for this school do not include student imports.</NotPermitted>;

  return (
    <div className="space-y-4">
      <nav aria-label="Breadcrumb">
        <Link className={linkClass} href={base}>
          ← Back to students
        </Link>
      </nav>
      {canUpload && <UploadPanel />}
      <Section title="Import history" description="Each upload is kept as a job with its counts. Open one to see its rows or to finish it.">
        {canView ? (
          <ResourceView resource={resource} onRetry={retry} label="Loading imports">
            {(data) =>
              data.items.length === 0 ? (
                <EmptyState title="No imports yet">Uploaded files appear here.</EmptyState>
              ) : (
                <div className="space-y-3">
                  <DataTable
                    label="Imports"
                    rows={data.items}
                    rowKey={(j) => j.id}
                    columns={[
                      {
                        header: "Import",
                        cell: (j) => (
                          <Link className={linkClass} href={`${base}/imports/${j.id}`}>
                            Import {j.id}
                          </Link>
                        ),
                      },
                      { header: "Uploaded", nowrap: true, cell: (j) => formatDateTime(j.created_at) },
                      { header: "Rows", cell: (j) => String(j.total_rows) },
                      { header: "Status", cell: (j) => <Badge tone={STATUS_TEXT[j.status]?.[0] ?? "grey"}>{STATUS_TEXT[j.status]?.[1] ?? j.status}</Badge> },
                      { header: "Imported / not imported", cell: (j) => (j.status === "PREVIEWED" || j.status === "CANCELLED" ? "—" : `${j.imported_count} / ${j.failed_count + j.skipped_count}`) },
                    ]}
                  />
                  {(offset > 0 || data.items.length === 50) && (
                    <nav aria-label="Pages" className="flex gap-2">
                      <Button disabled={offset <= 0} onClick={() => setOffset(Math.max(0, offset - 50))}>
                        Previous
                      </Button>
                      <Button disabled={data.items.length < 50} onClick={() => setOffset(offset + 50)}>
                        Next
                      </Button>
                    </nav>
                  )}
                </div>
              )
            }
          </ResourceView>
        ) : (
          <Notice tone="info">Your permissions do not include viewing earlier imports.</Notice>
        )}
      </Section>
    </div>
  );
}

function UploadPanel() {
  const { trust, schoolId, base, can } = useStudentScope();
  const router = useRouter();
  const action = useAction();
  const [file, setFile] = useState<File | null>(null);
  const [dateFormat, setDateFormat] = useState<"ISO" | "DMY">("ISO");
  const [excluded, setExcluded] = useState("");
  const [error, setError] = useState<string | undefined>();

  async function submit() {
    if (!file) return setError("Choose a CSV or XLSX file.");
    if (!/\.(csv|xlsx)$/i.test(file.name)) return setError("Choose a .csv or .xlsx file.");
    if (file.size === 0) return setError("The file is empty.");
    if (file.size > MAX_BYTES) return setError("The file is larger than 2 MB.");
    setError(undefined);
    const names = excluded.split(",").map((n) => n.trim()).filter(Boolean);
    const result = await action.run(() => uploadImport(trust.id, schoolId, { file, dateFormat, excludedColumns: names }));
    if (result?.ok) router.push(`${base}/imports/${result.data.id}${result.data.replayed ? "?replayed=1" : ""}`);
  }

  return (
    <Section
      title="Import existing students"
      description="Upload a CSV or Excel (.xlsx) file to prepare a preview. Nothing is created until you review the preview and confirm."
    >
      <div className="grid gap-4 lg:grid-cols-2">
        <form
          noValidate
          className="space-y-3"
          aria-label="Upload a student file"
          onSubmit={(event) => {
            event.preventDefault();
            void submit();
          }}
        >
          <FormField label="File" error={error} hint="CSV (UTF-8) or XLSX, up to 2 MB, 2,000 rows and 40 columns. The first row holds the column names. Only the first worksheet is read.">
            {(props) => <Input {...props} type="file" accept={ACCEPT} onChange={(e) => setFile(e.target.files?.[0] ?? null)} />}
          </FormField>
          <FormField label="Date format" hint="Dates written YYYY-MM-DD are always accepted. Choose day/month/year only if the file uses it.">
            {(props) => (
              <Select {...props} value={dateFormat} onChange={(e) => setDateFormat(e.target.value as "ISO" | "DMY")}>
                <option value="ISO">YYYY-MM-DD</option>
                <option value="DMY">DD/MM/YYYY</option>
              </Select>
            )}
          </FormField>
          <FormField label="Columns to leave out" optional hint="Names of columns in the file that are not student fields, separated by commas. A column that is neither a field below nor listed here is refused, so nothing is ignored silently.">
            {(props) => <Input {...props} value={excluded} maxLength={400} onChange={(e) => setExcluded(e.target.value)} />}
          </FormField>
          {!can(IMPORT_PERM.legacy) && (
            <Notice tone="info">
              Your permissions do not include recording admission numbers from an old system. A file with an <em>admission_number</em> column will be refused.
            </Notice>
          )}
          <ActionError failure={action.failure} forbidden="Your permissions do not allow uploading student files." />
          <Button type="submit" disabled={action.pending}>
            {action.pending ? "Preparing preview…" : "Prepare preview"}
          </Button>
        </form>
        <div>
          <h3 className="text-sm font-semibold text-heading">Columns the server reads</h3>
          <p className="mb-2 text-xs text-secondary">Name the first-row headings exactly as below (not case-sensitive).</p>
          <DataTable
            label="Supported import columns"
            rows={IMPORT_FIELDS}
            rowKey={(f) => f.key}
            columns={[
              { header: "Heading", cell: (f) => <span className="font-mono">{f.key}</span> },
              { header: "Notes", cell: (f) => f.note },
            ]}
          />
        </div>
      </div>
    </Section>
  );
}

// --- one import ---------------------------------------------------------------------------------

export function StudentImportJob() {
  const { trust, schoolId, valid, base, can } = useStudentScope();
  const params = useParams<{ jobId?: string }>();
  const jobId = Number(params.jobId);
  const idValid = Number.isSafeInteger(jobId) && jobId > 0;
  const canView = can(IMPORT_PERM.view);
  const replayed = useSearchParams().get("replayed") === "1";
  const { resource, reload, retry } = useResource(async () => {
    if (!valid || !idValid || !canView) return { ok: false as const, kind: "forbidden" as const, message: "Your permissions for this school do not include viewing imports." };
    return getImport(trust.id, schoolId, jobId);
  }, `import-${trust.id}-${schoolId}-${jobId}-${canView}`);

  if (!valid || !idValid) return <NotPermitted>This address is not valid.</NotPermitted>;
  if (!canView) return <NotPermitted>Your permissions for this school do not include viewing imports.</NotPermitted>;

  return (
    <div className="space-y-4">
      <nav aria-label="Breadcrumb">
        <Link className={linkClass} href={`${base}/imports`}>
          ← Back to imports
        </Link>
      </nav>
      <ResourceView resource={resource} onRetry={retry} label="Loading import">
        {(job) => <JobView job={job} reload={reload} replayed={replayed} />}
      </ResourceView>
    </div>
  );
}

type RowDialog = { row: ImportRow } | null;

function JobView({ job, reload, replayed }: { job: ImportJob; reload: () => Promise<void>; replayed: boolean }) {
  const { trust, schoolId, base, can } = useStudentScope();
  const [confirm, setConfirm] = useState<"execute" | "cancel" | null>(null);
  const [rowDialog, setRowDialog] = useState<RowDialog>(null);
  const [outcome, setOutcome] = useState("");
  const [offset, setOffset] = useState(0);
  const [notice, setNotice] = useState<string | null>(null);
  const previewed = job.status === "PREVIEWED";
  const canExecute = can(IMPORT_PERM.execute);
  const legacyBlocked = job.legacy_number_rows > 0 && !can(IMPORT_PERM.legacy);
  const rows = useResource(
    () => listImportRows(trust.id, schoolId, job.id, { outcome: outcome || undefined, limit: ROWS_PER_PAGE, offset }),
    `import-rows-${trust.id}-${schoolId}-${job.id}-${outcome}-${offset}-${job.status}-${job.row_version}`,
  );

  const count = (key: string) => job.outcomes[key] ?? 0;
  const pending = count("POSSIBLE_DUPLICATE") + count("REQUIRES_REVIEW");

  async function after(message: string) {
    setConfirm(null);
    setRowDialog(null);
    setNotice(message);
    await Promise.all([reload(), rows.reload()]);
  }

  return (
    <div className="space-y-5">
      <Section title={`Import ${job.id}`} description={`${job.file_format} file · uploaded ${formatDateTime(job.created_at)} · ${job.total_rows} rows`}>
        <p>
          <Badge tone={STATUS_TEXT[job.status]?.[0] ?? "grey"}>{STATUS_TEXT[job.status]?.[1] ?? job.status}</Badge>
        </p>
        {(job.replayed || replayed) && (
          <Notice tone="info">
            This file was already uploaded with the same settings, so the earlier job is shown instead of a second one. Uploading it again does not create duplicate students.
          </Notice>
        )}
        {notice && <Notice tone="success">{notice}</Notice>}
        {previewed && (
          <Notice tone="info">
            <strong>Preview only.</strong> No student has been created. Review the rows below, decide the ones that need a decision, then import.
          </Notice>
        )}
        <div className="grid gap-3 sm:grid-cols-2 lg:grid-cols-5">
          <StatCard label="Ready" value={String(count("VALID"))} />
          <StatCard label="Possible duplicates" value={String(count("POSSIBLE_DUPLICATE"))} />
          <StatCard label="Need review" value={String(count("REQUIRES_REVIEW"))} />
          <StatCard label="Number conflicts" value={String(count("NUMBER_CONFLICT"))} />
          <StatCard label="Rejected" value={String(count("INVALID"))} />
        </div>
        {(job.legacy_number_rows > 0 || job.scheme_overlap_rows > 0) && (
          <Notice tone="warning">
            {job.legacy_number_rows > 0 && (
              <span className="block">
                {job.legacy_number_rows} row(s) carry an admission number from an old system. Recording them needs the number-correction permission and they are never renumbered.
              </span>
            )}
            {job.scheme_overlap_rows > 0 && (
              <span className="block">
                {job.scheme_overlap_rows} row(s) have an admission number in the range the school’s numbering scheme still issues. They are held back as number conflicts.
              </span>
            )}
          </Notice>
        )}
        {job.excluded_columns.length > 0 && <p className="text-sm text-secondary">Columns left out: {job.excluded_columns.join(", ")}.</p>}
        {!previewed && (
          <div className="grid gap-3 sm:grid-cols-3" data-testid="import-result">
            <StatCard label="Imported" value={String(job.imported_count)} />
            <StatCard label="Not imported (rejected or conflict)" value={String(job.failed_count)} />
            <StatCard label="Skipped" value={String(job.skipped_count)} />
          </div>
        )}
        {previewed && (
          <div className="space-y-2">
            {legacyBlocked && (
              <Notice tone="warning">Your permissions do not include recording old-system admission numbers, so you cannot import this file. A person with the number-correction permission can.</Notice>
            )}
            {pending > 0 && canExecute && (
              <Notice tone="warning">{pending} row(s) still need a decision. Rows without one are skipped, not imported.</Notice>
            )}
            {!canExecute && <Notice tone="info">Your permissions allow viewing this preview but not importing.</Notice>}
            {canExecute && (
              <p className="flex flex-wrap gap-2">
                <Button onClick={() => setConfirm("execute")} disabled={legacyBlocked || count("VALID") + pending === 0}>
                  Import students…
                </Button>
                <Button onClick={() => setConfirm("cancel")}>Cancel this import</Button>
              </p>
            )}
          </div>
        )}
        {!previewed && job.imported_count > 0 && (
          <p className="text-sm">
            <Link className={linkClass} href={base}>
              Open the student list
            </Link>
          </p>
        )}
      </Section>

      <Section title="Rows" description="Row numbers are the file’s own. Names and numbers are not shown after the preview.">
        <div className="max-w-xs">
          <FormField label="Show">
            {(props) => (
              <Select
                {...props}
                value={outcome}
                onChange={(e) => {
                  setOutcome(e.target.value);
                  setOffset(0);
                }}
              >
                <option value="">All rows</option>
                {Object.entries(OUTCOMES).map(([code, [, label]]) => (
                  <option key={code} value={code}>
                    {label}
                  </option>
                ))}
              </Select>
            )}
          </FormField>
        </div>
        <ResourceView resource={rows.resource} onRetry={rows.retry} label="Loading rows">
          {(data) =>
            data.items.length === 0 ? (
              <EmptyState title="No rows">No row matches this filter.</EmptyState>
            ) : (
              <div className="space-y-3">
                <DataTable
                  label="Import rows"
                  rows={data.items}
                  rowKey={(r) => r.row_number}
                  columns={[
                    { header: "File row", cell: (r) => `Row ${r.row_number}` },
                    { header: "Outcome", cell: (r) => <Badge tone={OUTCOMES[r.outcome]?.[0] ?? "grey"}>{OUTCOMES[r.outcome]?.[1] ?? r.outcome}</Badge> },
                    {
                      header: "Why",
                      cell: (r) =>
                        r.reason_codes.length === 0 ? (
                          "—"
                        ) : (
                          <ul className="list-disc pl-4">
                            {r.reason_codes.map((c) => (
                              <li key={c}>{codeText(c)}</li>
                            ))}
                          </ul>
                        ),
                    },
                    {
                      header: "Decision / result",
                      cell: (r) => (
                        <span>
                          {r.decision ? `${r.decision === "CREATE_NEW" ? "Create as new student" : "Skip"} — ${r.decision_reason ?? ""}` : ""}
                          {r.execution_status !== "PENDING" && (
                            <span className="block text-xs text-secondary">
                              {r.execution_status === "IMPORTED" ? (
                                r.student_id ? (
                                  <Link className={linkClass} href={`${base}/${r.student_id}`}>
                                    Imported — open student
                                  </Link>
                                ) : (
                                  "Imported"
                                )
                              ) : (
                                (r.execution_code && (EXEC_CODE_TEXT[r.execution_code] ?? codeText(r.execution_code))) || r.execution_status.toLowerCase()
                              )}
                            </span>
                          )}
                        </span>
                      ),
                    },
                    {
                      header: "Actions",
                      cell: (r) =>
                        previewed && canExecute && (r.outcome === "POSSIBLE_DUPLICATE" || r.outcome === "REQUIRES_REVIEW") ? (
                          <Button onClick={() => setRowDialog({ row: r })}>{r.decision ? "Change decision" : "Decide"}</Button>
                        ) : null,
                    },
                  ]}
                />
                <Pagination offset={offset} limit={ROWS_PER_PAGE} total={outcome ? count(outcome) : job.total_rows} onChange={setOffset} />
              </div>
            )
          }
        </ResourceView>
      </Section>

      {confirm === "execute" && (
        <ConfirmDialog
          title="Import students"
          confirmLabel="Import now"
          action={() => executeImport(trust.id, schoolId, job.id)}
          forbidden="Your permissions do not allow importing students."
          onDone={(done) => void after(`Import finished: ${done.imported_count} imported, ${done.failed_count} not imported, ${done.skipped_count} skipped.`)}
          onClose={() => setConfirm(null)}
          onConflict={() => void after("The import changed. The latest state is shown.")}
        >
          <div className="space-y-2 text-sm text-secondary">
            <p>
              This creates a student record for each ready row ({count("VALID")}) and for each row you decided to create as a new student. It cannot be undone
              from this screen.
            </p>
            <p>
              {pending} row(s) need a decision; those without one are skipped. {count("INVALID") + count("NUMBER_CONFLICT")} rejected row(s) are never imported.
              Possible duplicates are never merged.
            </p>
            {job.legacy_number_rows > 0 && <p>{job.legacy_number_rows} old-system admission number(s) will be recorded exactly as given.</p>}
          </div>
        </ConfirmDialog>
      )}
      {confirm === "cancel" && (
        <ConfirmDialog
          title="Cancel this import"
          confirmLabel="Cancel import"
          danger
          action={() => cancelImport(trust.id, schoolId, job.id)}
          forbidden="Your permissions do not allow cancelling imports."
          onDone={() => void after("Import cancelled. No student was created.")}
          onClose={() => setConfirm(null)}
          onConflict={() => void after("The import changed. The latest state is shown.")}
        >
          <p className="text-sm text-secondary">The preview is discarded. No student is created. You can upload the file again later.</p>
        </ConfirmDialog>
      )}
      {rowDialog && <DecideRow job={job} row={rowDialog.row} onClose={() => setRowDialog(null)} onDone={() => void after(`Decision recorded for row ${rowDialog.row.row_number}.`)} />}
    </div>
  );
}

function DecideRow({ job, row, onClose, onDone }: { job: ImportJob; row: ImportRow; onClose: () => void; onDone: () => void }) {
  const { trust, schoolId, can } = useStudentScope();
  const action = useAction();
  const duplicate = row.outcome === "POSSIBLE_DUPLICATE";
  const mayCreate = !duplicate || can(IMPORT_PERM.duplicateReview);
  const [decision, setDecision] = useState<"" | "CREATE_NEW" | "SKIP">("");
  const [reason, setReason] = useState("");
  const [errors, setErrors] = useState<{ decision?: string; reason?: string }>({});

  async function submit() {
    const next: typeof errors = {};
    if (!decision) next.decision = "Choose what to do with this row.";
    if (!reason.trim()) next.reason = "Give the reason for this decision.";
    setErrors(next);
    if (Object.keys(next).length || !decision) return;
    const result = await action.run(() => decideImportRow(trust.id, schoolId, job.id, row.row_number, { decision, reason: reason.trim() }));
    if (result?.ok) onDone();
  }

  return (
    <FormDialog title={`Decide row ${row.row_number}`} submitLabel="Record decision" pending={action.pending} onSubmit={() => void submit()} onClose={onClose}>
      <ul className="list-disc pl-5 text-sm text-secondary">
        {row.reason_codes.map((c) => (
          <li key={c}>{codeText(c)}</li>
        ))}
      </ul>
      {!mayCreate && (
        <Notice tone="info">Creating a new student from a possible duplicate needs the duplicate-review permission, which your account does not have. You can still skip the row.</Notice>
      )}
      <FormField label="Decision" error={errors.decision}>
        {(props) => (
          <Select {...props} value={decision} onChange={(e) => setDecision(e.target.value as typeof decision)}>
            <option value="">Choose…</option>
            {mayCreate && <option value="CREATE_NEW">{duplicate ? "This is a different person — create a new student" : "Create a new student"}</option>}
            <option value="SKIP">Skip this row</option>
          </Select>
        )}
      </FormField>
      <FormField label="Reason" error={errors.reason}>
        {(props) => <Textarea {...props} rows={2} maxLength={240} value={reason} onChange={(e) => setReason(e.target.value)} />}
      </FormField>
      <ActionError failure={action.failure} forbidden="Your permissions do not allow deciding this row." />
    </FormDialog>
  );
}
