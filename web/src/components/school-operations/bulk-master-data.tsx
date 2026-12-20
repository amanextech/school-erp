"use client";

import { useParams } from "next/navigation";
import { useState, type FormEvent } from "react";

import { ActionError, ResourceView, useAction } from "@/components/api-states";
import { useTrust } from "@/components/trusts/trust-shell";
import {
  Button,
  DataTable,
  DetailList,
  EmptyState,
  FormDialog,
  FormField,
  Input,
  Notice,
  PageHeader,
  Section,
  Select,
  StatusBadge,
} from "@/design-system";
import {
  executeBulkImport,
  exportBulkMasterData,
  getBulkImportBatch,
  getBulkTemplate,
  listBulkEntities,
  previewBulkImport,
  type BulkDuplicateMode,
  type BulkImportBatch,
  type BulkImportPreview,
  type BulkTemplate,
} from "@/lib/api/foundation-ops";
import { formatDateTime } from "@/lib/format";
import { newKey } from "@/lib/organization";
import { useAccess } from "@/lib/session";
import { useResource } from "@/lib/use-resource";

function downloadText(filename: string, content: string, mime = "text/csv;charset=utf-8") {
  const blob = new Blob([content], { type: mime });
  const url = URL.createObjectURL(blob);
  const a = document.createElement("a");
  a.href = url;
  a.download = filename;
  a.click();
  URL.revokeObjectURL(url);
}

function downloadBlob(filename: string, blob: Blob) {
  const url = URL.createObjectURL(blob);
  const a = document.createElement("a");
  a.href = url;
  a.download = filename;
  a.click();
  URL.revokeObjectURL(url);
}

export function BulkMasterData() {
  const { trust } = useTrust();
  const { schoolId: schoolIdParam } = useParams<{ schoolId: string }>();
  const schoolId = Number(schoolIdParam);
  const { can } = useAccess(trust.id);

  if (!Number.isSafeInteger(schoolId) || schoolId <= 0) {
    return <Notice tone="error">This School address is not valid.</Notice>;
  }

  return (
    <BulkMasterDataPanel
      key={`${trust.id}-${schoolId}`}
      orgId={trust.id}
      schoolId={schoolId}
      trustName={trust.display_name}
      can={can}
    />
  );
}

function BulkMasterDataPanel({
  orgId,
  schoolId,
  trustName,
  can,
}: {
  orgId: number;
  schoolId: number;
  trustName: string;
  can: (code: string, schoolId?: number | null) => boolean;
}) {
  const catalogue = useResource(
    () => listBulkEntities(orgId, schoolId),
    `bulk-entities-${orgId}-${schoolId}`,
  );

  const [entityType, setEntityType] = useState("");
  const [template, setTemplate] = useState<BulkTemplate | null>(null);
  const [duplicateMode, setDuplicateMode] = useState<BulkDuplicateMode>("FAIL_ON_DUPLICATE");
  const [file, setFile] = useState<File | null>(null);
  const [preview, setPreview] = useState<BulkImportPreview | null>(null);
  const [confirming, setConfirming] = useState(false);
  const [batch, setBatch] = useState<BulkImportBatch | null>(null);
  const [lookupId, setLookupId] = useState("");
  const [feedback, setFeedback] = useState<string | null>(null);

  const templateAction = useAction();
  const previewAction = useAction();
  const executeAction = useAction();
  const exportAction = useAction();
  const lookupAction = useAction();

  const entities = catalogue.resource.state === "ready" ? catalogue.resource.data.supported : [];
  const selectedSpec = entities.find((e) => e.entity_type === entityType);
  const canImportSelected = Boolean(
    selectedSpec?.required_permission && can(selectedSpec.required_permission, schoolId),
  );
  const canExportSelected = Boolean(
    (template?.export_permission && can(template.export_permission, schoolId)) ||
      (selectedSpec?.export_permission && can(selectedSpec.export_permission, schoolId)) ||
      (!template &&
        !selectedSpec?.export_permission &&
        (can("academic.view", schoolId) || can("campus.view", schoolId))),
  );

  async function onLoadTemplate() {
    if (!entityType) return;
    setFeedback(null);
    const result = await templateAction.run(() => getBulkTemplate(orgId, schoolId, entityType));
    if (result && result.ok) {
      setTemplate(result.data);
      downloadText(`${entityType.toLowerCase()}_template.csv`, result.data.sample_csv);
      setFeedback(`Template for ${entityType} downloaded.`);
    }
  }

  async function onPreview(event: FormEvent) {
    event.preventDefault();
    if (!entityType || !file) return;
    setPreview(null);
    setFeedback(null);
    const result = await previewAction.run(() =>
      previewBulkImport(orgId, schoolId, {
        entityType,
        file,
        duplicateMode,
        templateVersion: template?.template_version ?? "1.0",
      }),
    );
    if (result && result.ok) setPreview(result.data);
  }

  async function onExecute() {
    if (!entityType || !file || !preview?.can_execute) return;
    setFeedback(null);
    const result = await executeAction.run(() =>
      executeBulkImport(orgId, schoolId, {
        idempotencyKey: newKey(),
        entityType,
        file,
        duplicateMode,
        templateVersion: template?.template_version ?? "1.0",
      }),
    );
    if (result && result.ok) {
      setConfirming(false);
      setBatch(result.data);
      setFeedback(`Import batch #${result.data.id} finished with status ${result.data.status}.`);
    }
  }

  async function onExport() {
    if (!entityType) return;
    setFeedback(null);
    const result = await exportAction.run(() => exportBulkMasterData(orgId, schoolId, entityType));
    if (result && result.ok) {
      downloadBlob(result.data.filename || `${entityType.toLowerCase()}_export.csv`, result.data.blob);
      setFeedback(`Export for ${entityType} downloaded.`);
    }
  }

  async function onLookupBatch(event: FormEvent) {
    event.preventDefault();
    const id = Number(lookupId);
    if (!Number.isSafeInteger(id) || id <= 0) return;
    setBatch(null);
    const result = await lookupAction.run(() => getBulkImportBatch(orgId, schoolId, id));
    if (result && result.ok) setBatch(result.data);
  }

  return (
    <div className="space-y-4">
      <PageHeader
        title="Bulk Master Data Import & Export"
        description={`Validate, import, and export supported School master data for School #${schoolId} under ${trustName}.`}
      />

      <Notice>
        <strong>All-or-nothing validation:</strong> Dry-run validation never modifies School
        records. Review row-level errors and duplicates before confirming execution. The backend
        exposes batch lookup by ID (no list-all history endpoint in this release).
      </Notice>

      {feedback && <Notice tone="success">{feedback}</Notice>}

      <Section
        title="1. Supported entity catalogue"
        description="Select a School master-data entity to download its template, validate a CSV import, or export data."
      >
        <ResourceView
          resource={catalogue.resource}
          onRetry={catalogue.retry}
          label="Loading supported entities"
        >
          {(data) =>
            data.supported.length === 0 ? (
              <EmptyState title="No bulk entities available">
                Your account does not have access to any bulk master-data entities.
              </EmptyState>
            ) : (
              <div className="space-y-3">
                <DataTable
                  label="Supported bulk master-data entities"
                  rows={data.supported}
                  rowKey={(row) => row.entity_type}
                  columns={[
                    { header: "Entity", cell: (row) => row.entity_type },
                    {
                      header: "Import permission",
                      cell: (row) => String(row.required_permission ?? "—"),
                    },
                    {
                      header: "Formats",
                      cell: (row) => Array.isArray(row.formats) ? row.formats.join(", ") : "CSV",
                    },
                    {
                      header: "Action",
                      cell: (row) => (
                        <Button
                          variant={entityType === row.entity_type ? "primary" : "secondary"}
                          onClick={() => {
                            setEntityType(row.entity_type);
                            setTemplate(null);
                            setPreview(null);
                          }}
                        >
                          {entityType === row.entity_type ? "Selected" : "Select"}
                        </Button>
                      ),
                    },
                  ]}
                />
                {Object.keys(data.unsupported).length > 0 && (
                  <p className="text-xs text-secondary">
                    Unsupported entities in this release:{" "}
                    {Object.entries(data.unsupported)
                      .map(([k, v]) => `${k} (${v})`)
                      .join("; ")}
                    .
                  </p>
                )}
              </div>
            )
          }
        </ResourceView>
      </Section>

      {entityType && (
        <Section
          title={`2. Template & Export — ${entityType}`}
          description="Download a starter CSV template or export existing authorized records."
        >
          <div className="flex flex-wrap gap-2">
            <Button
              variant="secondary"
              onClick={onLoadTemplate}
              disabled={templateAction.pending}
            >
              Download template
            </Button>
            {canExportSelected && (
              <Button
                variant="secondary"
                onClick={onExport}
                disabled={exportAction.pending}
              >
                Export CSV
              </Button>
            )}
          </div>
          <div className="mt-2">
            <ActionError failure={templateAction.failure} />
            <ActionError failure={exportAction.failure} />
          </div>
          {template && (
            <div className="mt-3">
              <DetailList
                items={[
                  ["Template version", template.template_version],
                  ["Required columns", template.required_columns.join(", ") || "—"],
                  ["Optional columns", template.optional_columns.join(", ") || "—"],
                ]}
              />
            </div>
          )}
        </Section>
      )}

      {entityType && canImportSelected && (
        <Section
          title={`3. Validate & Import — ${entityType}`}
          description="Upload a CSV file (max 2 MiB), run dry-run validation, inspect row-level errors, then confirm execution."
        >
          <form onSubmit={onPreview} noValidate className="grid gap-3 sm:grid-cols-2">
            <FormField label="CSV file">
              {(props) => (
                <Input
                  {...props}
                  type="file"
                  accept=".csv,text/csv"
                  onChange={(e) => {
                    setFile(e.target.files?.[0] ?? null);
                    setPreview(null);
                  }}
                  required
                />
              )}
            </FormField>
            <FormField label="Duplicate handling">
              {(props) => (
                <Select
                  {...props}
                  value={duplicateMode}
                  onChange={(e) => {
                    setDuplicateMode(e.target.value as BulkDuplicateMode);
                    setPreview(null);
                  }}
                >
                  <option value="FAIL_ON_DUPLICATE">Fail on duplicate</option>
                  <option value="SKIP_EXISTING">Skip existing duplicates</option>
                </Select>
              )}
            </FormField>
            <div className="sm:col-span-2 flex flex-wrap gap-2">
              <Button
                type="submit"
                variant="primary"
                disabled={previewAction.pending || !file}
              >
                {previewAction.pending ? "Validating…" : "Validate (dry run)"}
              </Button>
              {preview?.can_execute && (
                <Button variant="secondary" onClick={() => setConfirming(true)}>
                  Confirm &amp; execute import
                </Button>
              )}
            </div>
          </form>
          <div className="mt-3">
            <ActionError failure={previewAction.failure} />
            <ActionError failure={executeAction.failure} />
          </div>

          {preview && (
            <div className="mt-4 space-y-3">
              <DetailList
                items={[
                  ["Total rows", String(preview.total_rows)],
                  ["Valid rows", String(preview.valid_count)],
                  ["Duplicates", String(preview.duplicate_count)],
                  ["Errors", String(preview.error_count)],
                  ["Can execute", preview.can_execute ? "Yes" : "No (fix errors first)"],
                ]}
              />
              {preview.errors.length > 0 && (
                <DataTable
                  label="Row-level validation errors"
                  rows={preview.errors.map((e, i) => ({ ...e, _k: i }) as Record<string, unknown> & { _k: number })}
                  rowKey={(row) => row._k}
                  columns={[
                    { header: "Row", cell: (row) => String(row.row_number ?? row.row ?? "—") },
                    { header: "Field", cell: (row) => String(row.field ?? "—") },
                    { header: "Message", cell: (row) => String(row.message ?? row.error ?? JSON.stringify(row)) },
                  ]}
                />
              )}
              {preview.duplicates.length > 0 && (
                <DataTable
                  label="Detected duplicates"
                  rows={preview.duplicates.map((d, i) => ({ ...d, _k: i }) as Record<string, unknown> & { _k: number })}
                  rowKey={(row) => row._k}
                  columns={[
                    { header: "Row", cell: (row) => String(row.row_number ?? row.row ?? "—") },
                    { header: "Key / Detail", cell: (row) => String(row.message ?? row.key ?? JSON.stringify(row)) },
                  ]}
                />
              )}
            </div>
          )}
        </Section>
      )}

      <Section
        title="4. Lookup import batch"
        description="Retrieve execution outcomes for a previous import batch by its ID."
      >
        <form onSubmit={onLookupBatch} className="flex flex-wrap items-end gap-3">
          <FormField label="Batch ID">
            {(props) => (
              <Input
                {...props}
                type="number"
                min={1}
                value={lookupId}
                onChange={(e) => setLookupId(e.target.value)}
                placeholder="e.g. 1"
              />
            )}
          </FormField>
          <Button type="submit" variant="secondary" disabled={lookupAction.pending || !lookupId}>
            Load batch
          </Button>
        </form>
        <div className="mt-2">
          <ActionError failure={lookupAction.failure} />
        </div>
        {batch && (
          <div className="mt-4">
            <DetailList
              items={[
                ["Batch ID", `#${batch.id}`],
                ["Entity", batch.entity_type],
                ["Status", <StatusBadge key="s" status={batch.status} />],
                ["Total rows", String(batch.total_rows)],
                ["Created", String(batch.created_count)],
                ["Updated", String(batch.updated_count)],
                ["Skipped", String(batch.skipped_count)],
                ["Failed", String(batch.failed_count)],
                ["Executed at", formatDateTime(batch.executed_at)],
              ]}
            />
          </div>
        )}
      </Section>

      {confirming && preview && (
        <FormDialog
          title={`Execute bulk import for ${entityType}`}
          onClose={() => setConfirming(false)}
          onSubmit={() => {
            void onExecute();
          }}
          submitLabel="Execute import"
          pending={executeAction.pending}
        >
          <p className="text-sm text-secondary">
            You are importing <strong>{preview.total_rows}</strong> row(s) of{" "}
            <strong>{entityType}</strong> into School #{schoolId} ({duplicateMode}).
          </p>
          <ActionError failure={executeAction.failure} />
        </FormDialog>
      )}
    </div>
  );
}
