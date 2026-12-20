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
  ALL_REFERENCE_TYPES,
  REFERENCE_TYPE_LABELS,
  RESET_POLICIES,
  activateNumberingScheme,
  createNumberingScheme,
  listNumberingSchemes,
  previewNumberingScheme,
  retireNumberingScheme,
  type InstitutionalReferenceType,
  type NumberingPreview,
  type NumberingScheme,
} from "@/lib/api/student-registers";
import { formatDate } from "@/lib/format";
import { useAccess } from "@/lib/session";
import { useResource } from "@/lib/use-resource";

export function SchoolNumberingSchemes() {
  const { trust } = useTrust();
  const { schoolId: schoolIdParam } = useParams<{ schoolId: string }>();
  const schoolId = Number(schoolIdParam);
  const { can } = useAccess(trust.id);

  if (!Number.isSafeInteger(schoolId) || schoolId <= 0) {
    return <Notice tone="error">This School address is not valid.</Notice>;
  }

  return (
    <NumberingSchemesPanel
      key={`${trust.id}-${schoolId}`}
      orgId={trust.id}
      schoolId={schoolId}
      trustName={trust.display_name}
      canManage={can("numbering.manage", schoolId)}
    />
  );
}

function NumberingSchemesPanel({
  orgId,
  schoolId,
  trustName,
  canManage,
}: {
  orgId: number;
  schoolId: number;
  trustName: string;
  canManage: boolean;
}) {
  const [refFilter, setRefFilter] = useState<InstitutionalReferenceType | "">("");
  const [creating, setCreating] = useState(false);
  const [previewTarget, setPreviewTarget] = useState<NumberingScheme | null>(null);
  const [retireTarget, setRetireTarget] = useState<NumberingScheme | null>(null);
  const [feedback, setFeedback] = useState<string | null>(null);
  const action = useAction();

  const schemes = useResource(
    () => listNumberingSchemes(orgId, schoolId, refFilter || undefined),
    `numbering-schemes-${orgId}-${schoolId}-${refFilter}`,
  );

  async function onActivate(scheme: NumberingScheme) {
    setFeedback(null);
    const result = await action.run(() =>
      activateNumberingScheme(orgId, schoolId, scheme.id, scheme.row_version),
    );
    if (result && result.ok) {
      setFeedback(`Numbering scheme "${scheme.scheme_code}" (v${scheme.version_number}) activated.`);
      schemes.reload();
    }
  }

  return (
    <div className="space-y-4">
      <PageHeader
        title="Reference Numbering Schemes"
        description={`Versioned, effective-dated reference-number sequences for School #${schoolId} under ${trustName}.`}
        actions={
          canManage ? (
            <Button variant="primary" onClick={() => setCreating(true)}>
              New numbering scheme
            </Button>
          ) : undefined
        }
      />

      <Notice>
        <strong>Configuration &amp; preview only:</strong> Previewing a scheme never allocates a
        number, advances a sequence counter, or modifies historical identifiers. Retiring or
        replacing a scheme leaves previously issued reference numbers unchanged.
      </Notice>

      {feedback && <Notice tone="success">{feedback}</Notice>}
      <ActionError failure={action.failure} />

      <Section
        title="Numbering scheme register"
        description="School-owned and inherited Trust numbering schemes. Effective dates use IST (Asia/Kolkata)."
      >
        <div className="mb-3 flex flex-wrap gap-3">
          <FormField label="Reference type">
            {(props) => (
              <Select
                {...props}
                value={refFilter}
                onChange={(e) => setRefFilter(e.target.value as InstitutionalReferenceType | "")}
              >
                <option value="">All reference types</option>
                {ALL_REFERENCE_TYPES.map((t) => (
                  <option key={t} value={t}>
                    {REFERENCE_TYPE_LABELS[t]}
                  </option>
                ))}
              </Select>
            )}
          </FormField>
        </div>

        <ResourceView
          resource={schemes.resource}
          onRetry={schemes.retry}
          label="Loading numbering schemes"
        >
          {(data) =>
            data.items.length === 0 ? (
              <EmptyState title="No numbering schemes configured">
                {refFilter
                  ? "No schemes match the selected reference type."
                  : "Create a draft numbering scheme to configure reference formatting."}
              </EmptyState>
            ) : (
              <DataTable
                label="Institutional numbering schemes"
                rows={data.items}
                rowKey={(row) => row.id}
                columns={[
                  {
                    header: "Scheme",
                    cell: (row) => (
                      <div>
                        <div className="font-medium text-heading">{row.scheme_code}</div>
                        <div className="text-xs text-secondary">
                          v{row.version_number} ·{" "}
                          {REFERENCE_TYPE_LABELS[row.reference_type as InstitutionalReferenceType] ??
                            row.reference_type}
                        </div>
                      </div>
                    ),
                  },
                  {
                    header: "Scope",
                    cell: (row) =>
                      row.scope_type === "TENANT" ? "Trust (Inherited)" : "School",
                    nowrap: true,
                  },
                  {
                    header: "Format pattern",
                    cell: (row) => (
                      <div>
                        <code className="text-xs text-heading">{row.format_pattern}</code>
                        <div className="text-xs text-secondary">
                          Start: {row.start_number} · Width: {row.padding_width} · Reset:{" "}
                          {row.reset_policy}
                        </div>
                      </div>
                    ),
                  },
                  {
                    header: "Effective (IST)",
                    cell: (row) => (
                      <span className="text-sm whitespace-nowrap">
                        {formatDate(row.effective_from)}
                        {row.effective_to ? ` → ${formatDate(row.effective_to)}` : " onward"}
                      </span>
                    ),
                    nowrap: true,
                  },
                  {
                    header: "Status",
                    cell: (row) => <StatusBadge status={row.status} />,
                    nowrap: true,
                  },
                  {
                    header: "Actions",
                    cell: (row) => {
                      const isInherited = row.scope_type === "TENANT";
                      return (
                        <div className="flex flex-wrap gap-1.5">
                          <Button
                            variant="secondary"
                            onClick={() => setPreviewTarget(row)}
                          >
                            Preview
                          </Button>
                          {canManage && !isInherited && row.status === "DRAFT" && (
                            <Button
                              variant="secondary"
                              onClick={() => onActivate(row)}
                              disabled={action.pending}
                            >
                              Activate
                            </Button>
                          )}
                          {canManage &&
                            !isInherited &&
                            (row.status === "DRAFT" || row.status === "ACTIVE") && (
                              <Button
                                variant="secondary"
                                onClick={() => setRetireTarget(row)}
                                disabled={action.pending}
                              >
                                Retire
                              </Button>
                            )}
                          {isInherited && (
                            <span className="self-center text-xs text-secondary">
                              Inherited (read-only)
                            </span>
                          )}
                        </div>
                      );
                    },
                  },
                ]}
              />
            )
          }
        </ResourceView>
      </Section>

      {creating && (
        <CreateSchemeDialog
          orgId={orgId}
          schoolId={schoolId}
          onClose={() => setCreating(false)}
          onCreated={(scheme) => {
            setCreating(false);
            setFeedback(`Draft numbering scheme "${scheme.scheme_code}" created.`);
            schemes.reload();
          }}
        />
      )}

      {previewTarget && (
        <PreviewSchemeDialog
          orgId={orgId}
          schoolId={schoolId}
          scheme={previewTarget}
          onClose={() => setPreviewTarget(null)}
        />
      )}

      {retireTarget && (
        <RetireSchemeDialog
          orgId={orgId}
          schoolId={schoolId}
          scheme={retireTarget}
          onClose={() => setRetireTarget(null)}
          onRetired={() => {
            const code = retireTarget.scheme_code;
            setRetireTarget(null);
            setFeedback(`Scheme "${code}" retired. Previously issued numbers remain unchanged.`);
            schemes.reload();
          }}
        />
      )}
    </div>
  );
}

function CreateSchemeDialog({
  orgId,
  schoolId,
  onClose,
  onCreated,
}: {
  orgId: number;
  schoolId: number;
  onClose: () => void;
  onCreated: (scheme: NumberingScheme) => void;
}) {
  const [schemeCode, setSchemeCode] = useState("");
  const [referenceType, setReferenceType] = useState<InstitutionalReferenceType>("CUSTOM");
  const [prefix, setPrefix] = useState("SCH");
  const [suffix, setSuffix] = useState("");
  const [paddingWidth, setPaddingWidth] = useState("4");
  const [startNumber, setStartNumber] = useState("1");
  const [formatPattern, setFormatPattern] = useState("{PREFIX}-{AY}-{SEQ}{SUFFIX}");
  const [resetPolicy, setResetPolicy] = useState("ACADEMIC_YEAR");
  const [effectiveFrom, setEffectiveFrom] = useState("");
  const [effectiveTo, setEffectiveTo] = useState("");
  const action = useAction();

  async function onSubmit() {
    const result = await action.run(() =>
      createNumberingScheme(orgId, schoolId, {
        scheme_code: schemeCode.trim(),
        reference_type: referenceType,
        prefix: prefix.trim(),
        suffix: suffix.trim(),
        padding_width: Number(paddingWidth),
        start_number: Number(startNumber),
        format_pattern: formatPattern.trim(),
        reset_policy: resetPolicy,
        effective_from: effectiveFrom,
        effective_to: effectiveTo || null,
      }),
    );
    if (result && result.ok) onCreated(result.data);
  }

  return (
    <FormDialog
      title="New numbering scheme"
      onClose={onClose}
      onSubmit={onSubmit}
      submitLabel="Create draft scheme"
      pending={action.pending}
    >
      <p className="text-sm text-secondary">
        Schemes are created as drafts. Supported tokens: <code>{"{PREFIX}"}</code>,{" "}
        <code>{"{SUFFIX}"}</code>, <code>{"{SEQ}"}</code> (required once), <code>{"{YYYY}"}</code>,{" "}
        <code>{"{YY}"}</code>, <code>{"{AY}"}</code> (required for Academic Year reset), and{" "}
        <code>{"{SCHOOL_CODE}"}</code>.
      </p>
      <ActionError failure={action.failure} />
      <div className="grid gap-3 sm:grid-cols-2">
        <FormField label="Scheme code">
          {(props) => (
            <Input
              {...props}
              value={schemeCode}
              onChange={(e) => setSchemeCode(e.target.value)}
              maxLength={40}
              required
            />
          )}
        </FormField>
        <FormField label="Reference type">
          {(props) => (
            <Select
              {...props}
              value={referenceType}
              onChange={(e) => setReferenceType(e.target.value as InstitutionalReferenceType)}
              required
            >
              {ALL_REFERENCE_TYPES.map((t) => (
                <option key={t} value={t}>
                  {REFERENCE_TYPE_LABELS[t]}
                </option>
              ))}
            </Select>
          )}
        </FormField>
      </div>
      <div className="grid gap-3 sm:grid-cols-2">
        <FormField label="Prefix">
          {(props) => (
            <Input
              {...props}
              value={prefix}
              onChange={(e) => setPrefix(e.target.value)}
              maxLength={24}
            />
          )}
        </FormField>
        <FormField label="Suffix" optional>
          {(props) => (
            <Input
              {...props}
              value={suffix}
              onChange={(e) => setSuffix(e.target.value)}
              maxLength={24}
            />
          )}
        </FormField>
      </div>
      <FormField label="Format pattern">
        {(props) => (
          <Input
            {...props}
            value={formatPattern}
            onChange={(e) => setFormatPattern(e.target.value)}
            maxLength={80}
            required
          />
        )}
      </FormField>
      <div className="grid gap-3 sm:grid-cols-3">
        <FormField label="Padding width">
          {(props) => (
            <Input
              {...props}
              type="number"
              min={1}
              max={12}
              value={paddingWidth}
              onChange={(e) => setPaddingWidth(e.target.value)}
              required
            />
          )}
        </FormField>
        <FormField label="Start number">
          {(props) => (
            <Input
              {...props}
              type="number"
              min={1}
              value={startNumber}
              onChange={(e) => setStartNumber(e.target.value)}
              required
            />
          )}
        </FormField>
        <FormField label="Reset policy">
          {(props) => (
            <Select
              {...props}
              value={resetPolicy}
              onChange={(e) => setResetPolicy(e.target.value)}
              required
            >
              {RESET_POLICIES.map(([val, label]) => (
                <option key={val} value={val}>
                  {label}
                </option>
              ))}
            </Select>
          )}
        </FormField>
      </div>
      <div className="grid gap-3 sm:grid-cols-2">
        <FormField label="Effective from (IST)">
          {(props) => (
            <Input
              {...props}
              type="date"
              value={effectiveFrom}
              onChange={(e) => setEffectiveFrom(e.target.value)}
              required
            />
          )}
        </FormField>
        <FormField label="Effective to (IST)" optional>
          {(props) => (
            <Input
              {...props}
              type="date"
              value={effectiveTo}
              onChange={(e) => setEffectiveTo(e.target.value)}
            />
          )}
        </FormField>
      </div>
    </FormDialog>
  );
}

function PreviewSchemeDialog({
  orgId,
  schoolId,
  scheme,
  onClose,
}: {
  orgId: number;
  schoolId: number;
  scheme: NumberingScheme;
  onClose: () => void;
}) {
  const [asOf, setAsOf] = useState(() =>
    new Intl.DateTimeFormat("en-CA", { timeZone: "Asia/Kolkata" }).format(new Date()),
  );
  const [academicYearCode, setAcademicYearCode] = useState("");
  const [preview, setPreview] = useState<NumberingPreview | null>(null);
  const action = useAction();

  async function onSubmit(event: FormEvent) {
    event.preventDefault();
    setPreview(null);
    const result = await action.run(() =>
      previewNumberingScheme(orgId, schoolId, scheme.id, asOf, academicYearCode.trim() || undefined),
    );
    if (result && result.ok) setPreview(result.data);
  }

  return (
    <FormDialog
      title={`Preview "${scheme.scheme_code}"`}
      onClose={onClose}
      onSubmit={() => {
        const fakeEvent = { preventDefault: () => {} } as FormEvent;
        void onSubmit(fakeEvent);
      }}
      submitLabel="Run non-consuming preview"
      cancelLabel="Close"
      pending={action.pending}
    >
      <p className="text-sm text-secondary">
        This preview never allocates a number or increments the sequence counter.
      </p>
      <ActionError failure={action.failure} />
      <div className="grid gap-3 sm:grid-cols-2">
        <FormField label="As of date (IST)">
          {(props) => (
            <Input
              {...props}
              type="date"
              value={asOf}
              onChange={(e) => setAsOf(e.target.value)}
              required
            />
          )}
        </FormField>
        <FormField label="Academic year code" optional>
          {(props) => (
            <Input
              {...props}
              value={academicYearCode}
              onChange={(e) => setAcademicYearCode(e.target.value)}
              placeholder="e.g. 2026-27"
            />
          )}
        </FormField>
      </div>
      {preview && (
        <DetailList
          items={[
            ["Preview value", preview.preview_value],
            ["Next sequence number", String(preview.next_sequence_number)],
            ["Reset scope key", preview.reset_scope_key],
          ]}
        />
      )}
    </FormDialog>
  );
}

function RetireSchemeDialog({
  orgId,
  schoolId,
  scheme,
  onClose,
  onRetired,
}: {
  orgId: number;
  schoolId: number;
  scheme: NumberingScheme;
  onClose: () => void;
  onRetired: () => void;
}) {
  const [effectiveTo, setEffectiveTo] = useState("");
  const action = useAction();

  async function onSubmit() {
    const result = await action.run(() =>
      retireNumberingScheme(orgId, schoolId, scheme.id, scheme.row_version, effectiveTo || undefined),
    );
    if (result && result.ok) onRetired();
  }

  return (
    <FormDialog
      title={`Retire scheme "${scheme.scheme_code}"`}
      onClose={onClose}
      onSubmit={onSubmit}
      submitLabel="Retire scheme"
      danger
      pending={action.pending}
    >
      <p className="text-sm text-secondary">
        Previously allocated reference numbers remain preserved and unchanged.
      </p>
      <ActionError failure={action.failure} />
      <FormField label="Effective end date (IST)" optional>
        {(props) => (
          <Input
            {...props}
            type="date"
            value={effectiveTo}
            onChange={(e) => setEffectiveTo(e.target.value)}
          />
        )}
      </FormField>
    </FormDialog>
  );
}
