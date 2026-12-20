"use client";

import { useParams } from "next/navigation";
import { useState, type FormEvent } from "react";

import { ActionError, ResourceView, useAction } from "@/components/api-states";
import { useTrust } from "@/components/trusts/trust-shell";
import {
  Button,
  Checkbox,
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
import { listYears } from "@/lib/api/academics";
import {
  ROLLOVER_CATEGORIES,
  executeAcademicRollover,
  getAcademicRolloverRun,
  previewAcademicRollover,
  type AcademicRolloverRun,
  type RolloverPreview,
} from "@/lib/api/foundation-ops";
import { formatDateTime } from "@/lib/format";
import { newKey } from "@/lib/organization";
import { useAccess } from "@/lib/session";
import { useResource } from "@/lib/use-resource";

export function AcademicRollover() {
  const { trust } = useTrust();
  const { schoolId: schoolIdParam } = useParams<{ schoolId: string }>();
  const schoolId = Number(schoolIdParam);
  const { can } = useAccess(trust.id);

  if (!Number.isSafeInteger(schoolId) || schoolId <= 0) {
    return <Notice tone="error">This School address is not valid.</Notice>;
  }

  return (
    <AcademicRolloverPanel
      key={`${trust.id}-${schoolId}`}
      orgId={trust.id}
      schoolId={schoolId}
      trustName={trust.display_name}
      canExecute={can("academic.manage", schoolId) && can("academic_calendar.manage", schoolId)}
    />
  );
}

function AcademicRolloverPanel({
  orgId,
  schoolId,
  trustName,
  canExecute,
}: {
  orgId: number;
  schoolId: number;
  trustName: string;
  canExecute: boolean;
}) {
  const years = useResource(
    () => listYears(orgId, schoolId),
    `rollover-years-${orgId}-${schoolId}`,
  );

  const [sourceYearId, setSourceYearId] = useState("");
  const [destYearCode, setDestYearCode] = useState("");
  const [destYearName, setDestYearName] = useState("");
  const [destStartsOn, setDestStartsOn] = useState("");
  const [destEndsOn, setDestEndsOn] = useState("");
  const [destConfigCode, setDestConfigCode] = useState("");
  const [destConfigName, setDestConfigName] = useState("");
  const [includeDraftCapacity, setIncludeDraftCapacity] = useState(false);
  const [categories, setCategories] = useState<string[]>([
    "CONFIG_HIERARCHY",
    "MEDIUM_ASSIGNMENTS",
    "CURRICULUM_OFFERINGS",
    "CAMPUS_ASSOCIATIONS",
    "FACILITY_ASSOCIATIONS",
    "ACADEMIC_TERMS",
    "WORKING_PATTERNS",
  ]);
  const [preview, setPreview] = useState<RolloverPreview | null>(null);
  const [confirming, setConfirming] = useState(false);
  const [run, setRun] = useState<AcademicRolloverRun | null>(null);
  const [lookupId, setLookupId] = useState("");
  const [feedback, setFeedback] = useState<string | null>(null);

  const previewAction = useAction();
  const executeAction = useAction();
  const lookupAction = useAction();

  function toggleCategory(key: string, required: boolean) {
    if (required) return;
    setPreview(null);
    setCategories((prev) =>
      prev.includes(key) ? prev.filter((c) => c !== key) : [...prev, key],
    );
  }

  function buildPayload() {
    return {
      source_academic_year_id: Number(sourceYearId),
      destination_year_code: destYearCode.trim(),
      destination_year_name: destYearName.trim(),
      destination_starts_on: destStartsOn,
      destination_ends_on: destEndsOn,
      destination_config_code: destConfigCode.trim(),
      destination_config_name: destConfigName.trim(),
      selected_categories: categories,
      include_draft_capacity: includeDraftCapacity,
    };
  }

  async function onPreview(event: FormEvent) {
    event.preventDefault();
    setPreview(null);
    setFeedback(null);
    const result = await previewAction.run(() =>
      previewAcademicRollover(orgId, schoolId, buildPayload()),
    );
    if (result && result.ok) setPreview(result.data);
  }

  async function onExecute() {
    if (!preview?.can_execute) return;
    setFeedback(null);
    const result = await executeAction.run(() =>
      executeAcademicRollover(orgId, schoolId, {
        ...buildPayload(),
        idempotency_key: newKey(),
      }),
    );
    if (result && result.ok) {
      setConfirming(false);
      setRun(result.data);
      setFeedback(`Rollover run #${result.data.id} completed with status ${result.data.status}.`);
      years.reload();
    }
  }

  async function onLookupRun(event: FormEvent) {
    event.preventDefault();
    const id = Number(lookupId);
    if (!Number.isSafeInteger(id) || id <= 0) return;
    setRun(null);
    const result = await lookupAction.run(() => getAcademicRolloverRun(orgId, schoolId, id));
    if (result && result.ok) setRun(result.data);
  }

  return (
    <div className="space-y-4">
      <PageHeader
        title="Academic Year Rollover"
        description={`Preview and clone eligible academic configurations into a new academic year for School #${schoolId} under ${trustName}.`}
      />

      <Notice>
        <strong>Historical preservation:</strong> Rollover never modifies source-year records,
        never restores superseded Campus assignments/patterns/shifts, and does not perform
        automatic student promotion. Previewing makes no persistent changes.
      </Notice>

      {feedback && <Notice tone="success">{feedback}</Notice>}

      <Section
        title="1. Source & destination academic year"
        description="Choose the source academic year and define the destination draft year and configuration."
      >
        <ResourceView resource={years.resource} onRetry={years.retry} label="Loading academic years">
          {(data) =>
            data.items.length === 0 ? (
              <EmptyState title="No academic years found">
                Create an academic year in Academic Setup before running a rollover.
              </EmptyState>
            ) : (
              <form onSubmit={onPreview} className="space-y-4">
                <div className="grid gap-3 sm:grid-cols-2 lg:grid-cols-3">
                  <FormField label="Source academic year">
                    {(props) => (
                      <Select
                        {...props}
                        value={sourceYearId}
                        onChange={(e) => {
                          setSourceYearId(e.target.value);
                          setPreview(null);
                        }}
                        required
                      >
                        <option value="">Select source year</option>
                        {data.items.map((y) => (
                          <option key={y.id} value={String(y.id)}>
                            {y.name} ({y.year_code} · {y.status})
                          </option>
                        ))}
                      </Select>
                    )}
                  </FormField>
                  <FormField label="Destination year code">
                    {(props) => (
                      <Input
                        {...props}
                        value={destYearCode}
                        onChange={(e) => {
                          setDestYearCode(e.target.value);
                          setPreview(null);
                        }}
                        placeholder="e.g. 2027-28"
                        required
                      />
                    )}
                  </FormField>
                  <FormField label="Destination year name">
                    {(props) => (
                      <Input
                        {...props}
                        value={destYearName}
                        onChange={(e) => {
                          setDestYearName(e.target.value);
                          setPreview(null);
                        }}
                        placeholder="e.g. Academic Year 2027-28"
                        required
                      />
                    )}
                  </FormField>
                  <FormField label="Destination start date (IST)">
                    {(props) => (
                      <Input
                        {...props}
                        type="date"
                        value={destStartsOn}
                        onChange={(e) => {
                          setDestStartsOn(e.target.value);
                          setPreview(null);
                        }}
                        required
                      />
                    )}
                  </FormField>
                  <FormField label="Destination end date (IST)">
                    {(props) => (
                      <Input
                        {...props}
                        type="date"
                        value={destEndsOn}
                        onChange={(e) => {
                          setDestEndsOn(e.target.value);
                          setPreview(null);
                        }}
                        required
                      />
                    )}
                  </FormField>
                  <FormField label="Destination config code">
                    {(props) => (
                      <Input
                        {...props}
                        value={destConfigCode}
                        onChange={(e) => {
                          setDestConfigCode(e.target.value);
                          setPreview(null);
                        }}
                        placeholder="e.g. CFG-2027"
                        required
                      />
                    )}
                  </FormField>
                  <FormField label="Destination config name">
                    {(props) => (
                      <Input
                        {...props}
                        value={destConfigName}
                        onChange={(e) => {
                          setDestConfigName(e.target.value);
                          setPreview(null);
                        }}
                        placeholder="e.g. Configuration 2027-28"
                        required
                      />
                    )}
                  </FormField>
                </div>

                <div className="space-y-2">
                  <div className="text-sm font-medium text-heading">
                    2. Carry-forward categories
                  </div>
                  <div className="grid gap-2 sm:grid-cols-2">
                    {ROLLOVER_CATEGORIES.map((cat) => (
                      <Checkbox
                        key={cat.key}
                        checked={categories.includes(cat.key)}
                        disabled={cat.required}
                        onChange={() => toggleCategory(cat.key, cat.required)}
                      >
                        {cat.label}
                        {cat.required ? " (required)" : ""}
                      </Checkbox>
                    ))}
                  </div>
                  <Checkbox
                    checked={includeDraftCapacity}
                    onChange={(e) => {
                      setIncludeDraftCapacity(e.target.checked);
                      setPreview(null);
                    }}
                  >
                    Include draft capacity plans in rollover inputs
                  </Checkbox>
                </div>

                <div className="flex flex-wrap gap-2">
                  <Button
                    type="submit"
                    variant="primary"
                    disabled={previewAction.pending || !sourceYearId}
                  >
                    {previewAction.pending ? "Previewing…" : "Preview rollover"}
                  </Button>
                  {canExecute && preview?.can_execute && (
                    <Button variant="secondary" onClick={() => setConfirming(true)}>
                      Confirm &amp; execute rollover
                    </Button>
                  )}
                </div>
                <ActionError failure={previewAction.failure} />
                <ActionError failure={executeAction.failure} />
              </form>
            )
          }
        </ResourceView>
      </Section>

      {preview && (
        <Section
          title="3. Rollover preview"
          description="Eligible counts, conflicts, warnings, and skipped superseded associations."
        >
          <DetailList
            items={[
              ["Destination year code", preview.destination_year_code],
              ["Destination config code", preview.destination_config_code],
              ["Can execute", preview.can_execute ? "Yes" : "No (resolve conflicts first)"],
              ["Conflicts", String(preview.conflicts.length)],
              ["Warnings", String(preview.warnings.length)],
              ["Skipped associations", String(preview.skipped_associations.length)],
            ]}
          />
          <div className="mt-3 space-y-3">
            <DataTable
              label="Eligible record counts"
              rows={Object.entries(preview.eligible_counts).map(([k, v]) => ({ category: k, count: v }))}
              rowKey={(row) => row.category}
              columns={[
                { header: "Category", cell: (row) => row.category },
                { header: "Eligible records", cell: (row) => String(row.count) },
              ]}
            />
            {preview.conflicts.length > 0 && (
              <DataTable
                label="Rollover conflicts"
                rows={preview.conflicts.map((c, i) => ({ ...c, _k: i }) as Record<string, unknown> & { _k: number })}
                rowKey={(row) => row._k}
                columns={[
                  { header: "Code", cell: (row) => String(row.code ?? "CONFLICT") },
                  { header: "Message", cell: (row) => String(row.message ?? JSON.stringify(row)) },
                ]}
              />
            )}
            {preview.skipped_associations.length > 0 && (
              <DataTable
                label="Skipped superseded associations"
                rows={preview.skipped_associations.map((s, i) => ({ ...s, _k: i }) as Record<string, unknown> & { _k: number })}
                rowKey={(row) => row._k}
                columns={[
                  { header: "Type", cell: (row) => String(row.kind ?? row.entity ?? "—") },
                  { header: "Reason", cell: (row) => String(row.reason ?? JSON.stringify(row)) },
                ]}
              />
            )}
          </div>
        </Section>
      )}

      <Section
        title="4. Lookup rollover run"
        description="Retrieve execution status and diagnostics for a rollover run by its ID."
      >
        <form onSubmit={onLookupRun} className="flex flex-wrap items-end gap-3">
          <FormField label="Run ID">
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
            Load run
          </Button>
        </form>
        <div className="mt-2">
          <ActionError failure={lookupAction.failure} />
        </div>
        {run && (
          <div className="mt-4">
            <DetailList
              items={[
                ["Run ID", `#${run.id}`],
                ["Status", <StatusBadge key="s" status={run.status} />],
                ["Source year ID", `#${run.source_academic_year_id}`],
                ["Destination year ID", `#${run.destination_academic_year_id}`],
                ["Categories", run.selected_categories_json.join(", ")],
                ["Executed at", formatDateTime(run.executed_at)],
              ]}
            />
          </div>
        )}
      </Section>

      {confirming && preview && (
        <FormDialog
          title="Execute academic year rollover"
          onClose={() => setConfirming(false)}
          onSubmit={() => {
            void onExecute();
          }}
          submitLabel="Execute rollover"
          pending={executeAction.pending}
        >
          <p className="text-sm text-secondary">
            This will create destination year <strong>{destYearCode}</strong> and clone{" "}
            <strong>{categories.length}</strong> selected category/categories from source year ID #
            {sourceYearId}. Source-year history will not be modified.
          </p>
          <ActionError failure={executeAction.failure} />
        </FormDialog>
      )}
    </div>
  );
}
