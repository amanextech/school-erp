"use client";

import { useState, type FormEvent } from "react";

import { ActionError, ResourceView, useAction } from "@/components/api-states";
import {
  Button,
  Checkbox,
  DataTable,
  EmptyState,
  FormDialog,
  FormField,
  Input,
  Notice,
  Section,
  Select,
  StatusBadge,
  Textarea,
} from "@/design-system";
import {
  SCHOOL_SETTING_SPECS,
  SETTING_SPEC_BY_KEY,
  formatTypedValue,
  listSchoolSettings,
  resolveSchoolSettings,
  retireSchoolSetting,
  upsertSchoolSetting,
  type EffectiveSettings,
  type SchoolSetting,
} from "@/lib/api/policies";
import { formatDate } from "@/lib/format";
import { useResource } from "@/lib/use-resource";

const STATUS_OPTIONS = ["", "ACTIVE", "RETIRED"] as const;

export function SettingsTab({
  orgId,
  schoolId,
  canManage,
}: {
  orgId: number;
  schoolId: number;
  canManage: boolean;
}) {
  const [statusFilter, setStatusFilter] = useState("");
  const [editing, setEditing] = useState<{ existing?: SchoolSetting } | null>(null);
  const [retiring, setRetiring] = useState<SchoolSetting | null>(null);
  const [feedback, setFeedback] = useState<string | null>(null);

  const settings = useResource(
    () => listSchoolSettings(orgId, { schoolId, status: statusFilter || undefined }),
    `school-settings-${orgId}-${schoolId}-${statusFilter}`,
  );

  // Resolver state
  const [resolveAsOf, setResolveAsOf] = useState("");
  const [resolved, setResolved] = useState<EffectiveSettings | null>(null);
  const resolveCall = useAction();

  async function onResolve(event: FormEvent) {
    event.preventDefault();
    setResolved(null);
    const result = await resolveCall.run(() =>
      resolveSchoolSettings(orgId, { schoolId, asOf: resolveAsOf || undefined }),
    );
    if (result && result.ok) setResolved(result.data);
  }

  return (
    <div className="space-y-4">
      <Notice>
        <strong>Configuration vs enforcement:</strong> Operational settings are stored and resolved
        with Trust-to-School inheritance. Recording a setting here does not automatically enforce
        downstream workflows where no operational consumer is connected.
      </Notice>

      {feedback && <Notice tone="success">{feedback}</Notice>}

      <Section
        title="School operational settings"
        description="Typed operational settings for this School and inherited Trust defaults."
        actions={
          canManage ? (
            <Button variant="primary" onClick={() => setEditing({})}>
              Record School setting
            </Button>
          ) : undefined
        }
      >
        <div className="mb-3 flex flex-wrap gap-3">
          <FormField label="Status">
            {(props) => (
              <Select
                {...props}
                value={statusFilter}
                onChange={(e) => setStatusFilter(e.target.value)}
              >
                {STATUS_OPTIONS.map((s) => (
                  <option key={s || "all"} value={s}>
                    {s ? s : "All statuses"}
                  </option>
                ))}
              </Select>
            )}
          </FormField>
        </div>

        <ResourceView
          resource={settings.resource}
          onRetry={settings.retry}
          label="Loading school settings"
        >
          {(data) =>
            data.items.length === 0 ? (
              <EmptyState title="No settings recorded">
                {statusFilter
                  ? "No settings match the selected status."
                  : "Default values apply until a Trust or School setting is recorded."}
              </EmptyState>
            ) : (
              <DataTable
                label="School operational settings"
                rows={data.items}
                rowKey={(row) => row.id}
                columns={[
                  {
                    header: "Setting",
                    cell: (row) => (
                      <div>
                        <div className="font-medium text-heading">
                          {SETTING_SPEC_BY_KEY.get(row.setting_key)?.label ?? row.setting_key}
                        </div>
                        <div className="text-xs text-secondary">{row.setting_key}</div>
                      </div>
                    ),
                  },
                  {
                    header: "Value",
                    cell: (row) => formatTypedValue(row.value_json),
                  },
                  {
                    header: "Scope",
                    cell: (row) =>
                      row.scope_type === "TENANT"
                        ? row.allow_school_override
                          ? "Trust (Inherited)"
                          : "Trust (Locked)"
                        : "School",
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
                      if (!canManage || isInherited || row.status !== "ACTIVE") {
                        return (
                          <span className="text-xs text-secondary">
                            {isInherited ? "Inherited (read-only)" : "Read-only"}
                          </span>
                        );
                      }
                      return (
                        <div className="flex flex-wrap gap-1.5">
                          <Button variant="secondary" onClick={() => setEditing({ existing: row })}>
                            Edit
                          </Button>
                          <Button variant="secondary" onClick={() => setRetiring(row)}>
                            Retire
                          </Button>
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

      <Section
        title="Resolve effective settings"
        description="Preview the resolved value and source for every supported setting on a given date."
      >
        <form onSubmit={onResolve} className="flex flex-wrap items-end gap-3">
          <FormField label="As of date (IST)">
            {(props) => (
              <Input
                {...props}
                type="date"
                value={resolveAsOf}
                onChange={(e) => setResolveAsOf(e.target.value)}
              />
            )}
          </FormField>
          <Button type="submit" variant="primary" disabled={resolveCall.pending}>
            Resolve settings
          </Button>
        </form>
        <div className="mt-3">
          <ActionError failure={resolveCall.failure} />
        </div>
        {resolved && (
          <div className="mt-4">
            <DataTable
              label={`Effective settings as of ${formatDate(resolved.as_of)}`}
              rows={Object.entries(resolved.settings).map(([key, entry]) => ({
                key,
                value: formatTypedValue(
                  entry && typeof entry === "object" && "value" in entry ? entry : { value: entry },
                ),
                source:
                  entry && typeof entry === "object" && "source" in entry
                    ? String(entry.source)
                    : "Resolved",
              }))}
              rowKey={(row) => row.key}
              columns={[
                {
                  header: "Setting",
                  cell: (row) => SETTING_SPEC_BY_KEY.get(row.key)?.label ?? row.key,
                },
                { header: "Effective value", cell: (row) => row.value },
                { header: "Source", cell: (row) => row.source, nowrap: true },
              ]}
            />
          </div>
        )}
      </Section>

      {editing && (
        <SettingDialog
          orgId={orgId}
          schoolId={schoolId}
          existing={editing.existing}
          onClose={() => setEditing(null)}
          onSaved={(msg) => {
            setEditing(null);
            setFeedback(msg);
            settings.reload();
          }}
        />
      )}

      {retiring && (
        <RetireSettingDialog
          orgId={orgId}
          setting={retiring}
          onClose={() => setRetiring(null)}
          onRetired={() => {
            const label =
              SETTING_SPEC_BY_KEY.get(retiring.setting_key)?.label ?? retiring.setting_key;
            setRetiring(null);
            setFeedback(`Setting "${label}" retired.`);
            settings.reload();
          }}
        />
      )}
    </div>
  );
}

function SettingDialog({
  orgId,
  schoolId,
  existing,
  onClose,
  onSaved,
}: {
  orgId: number;
  schoolId: number;
  existing?: SchoolSetting;
  onClose: () => void;
  onSaved: (message: string) => void;
}) {
  const [settingKey, setSettingKey] = useState(
    existing?.setting_key ?? SCHOOL_SETTING_SPECS[0].key,
  );
  const spec = SETTING_SPEC_BY_KEY.get(settingKey) ?? SCHOOL_SETTING_SPECS[0];

  const [rawValue, setRawValue] = useState<string>(() => {
    const val = existing ? existing.value_json?.value : spec.defaultValue;
    return Array.isArray(val) ? "" : String(val ?? "");
  });
  const [selectedDays, setSelectedDays] = useState<string[]>(() => {
    const val = existing ? existing.value_json?.value : spec.defaultValue;
    return Array.isArray(val) ? val.map(String) : ["MON", "TUE", "WED", "THU", "FRI", "SAT"];
  });
  const [effectiveFrom, setEffectiveFrom] = useState(existing?.effective_from ?? "");
  const [effectiveTo, setEffectiveTo] = useState(existing?.effective_to ?? "");
  const [changeReason, setChangeReason] = useState(existing?.change_reason ?? "");
  const [clientError, setClientError] = useState<string | null>(null);
  const action = useAction();

  function onKeyChange(nextKey: string) {
    setSettingKey(nextKey);
    const nextSpec = SETTING_SPEC_BY_KEY.get(nextKey);
    if (!nextSpec) return;
    if (nextSpec.valueType === "STRING_LIST" && Array.isArray(nextSpec.defaultValue)) {
      setSelectedDays(nextSpec.defaultValue.map(String));
    } else {
      setRawValue(String(nextSpec.defaultValue ?? ""));
    }
  }

  function toggleDay(day: string) {
    setSelectedDays((prev) =>
      prev.includes(day) ? prev.filter((d) => d !== day) : [...prev, day],
    );
  }

  async function onSubmit() {
    setClientError(null);
    let value: unknown;
    if (spec.valueType === "STRING_LIST") {
      if (selectedDays.length === 0) {
        setClientError("Select at least one working day.");
        return;
      }
      value = selectedDays;
    } else if (spec.valueType === "INTEGER") {
      const n = Number(rawValue);
      if (!Number.isInteger(n)) {
        setClientError("Enter a whole number.");
        return;
      }
      value = n;
    } else if (spec.valueType === "BOOLEAN") {
      value = rawValue === "true";
    } else {
      if (!rawValue.trim()) {
        setClientError("Enter a value.");
        return;
      }
      value = rawValue.trim();
    }

    const result = await action.run(() =>
      upsertSchoolSetting(orgId, {
        setting_key: spec.key,
        scope_type: "SCHOOL",
        school_id: schoolId,
        value_json: { value },
        effective_from: effectiveFrom,
        effective_to: effectiveTo || null,
        change_reason: changeReason.trim(),
        setting_id: existing?.id ?? null,
        expected_row_version: existing?.row_version ?? null,
      }),
    );
    if (result && result.ok) {
      onSaved(existing ? `Setting "${spec.label}" updated.` : `Setting "${spec.label}" recorded.`);
    }
  }

  return (
    <FormDialog
      title={existing ? `Edit "${spec.label}"` : "Record School setting"}
      onClose={onClose}
      onSubmit={onSubmit}
      submitLabel={existing ? "Save setting" : "Record setting"}
      pending={action.pending}
    >
      <p className="text-sm text-secondary">{spec.description}</p>
      {clientError ? (
        <Notice tone="error">{clientError}</Notice>
      ) : (
        <ActionError failure={action.failure} />
      )}
      {!existing && (
        <FormField label="Setting">
          {(props) => (
            <Select
              {...props}
              value={settingKey}
              onChange={(e) => onKeyChange(e.target.value)}
              required
            >
              {SCHOOL_SETTING_SPECS.map((s) => (
                <option key={s.key} value={s.key}>
                  {s.label}
                </option>
              ))}
            </Select>
          )}
        </FormField>
      )}

      {spec.valueType === "STRING_LIST" ? (
        <div className="space-y-1.5">
          <div className="text-sm font-medium text-heading">Working days</div>
          <div className="flex flex-wrap gap-3 pt-1">
            {(spec.allowedValues ?? []).map((day) => (
              <Checkbox
                key={day}
                checked={selectedDays.includes(day)}
                onChange={() => toggleDay(day)}
              >
                {day}
              </Checkbox>
            ))}
          </div>
        </div>
      ) : spec.valueType === "BOOLEAN" ? (
        <FormField label={spec.label}>
          {(props) => (
            <Select
              {...props}
              value={rawValue}
              onChange={(e) => setRawValue(e.target.value)}
              required
            >
              <option value="true">Yes</option>
              <option value="false">No</option>
            </Select>
          )}
        </FormField>
      ) : spec.valueType === "INTEGER" ? (
        <FormField label={spec.label}>
          {(props) => (
            <Input
              {...props}
              type="number"
              min={spec.min}
              max={spec.max}
              value={rawValue}
              onChange={(e) => setRawValue(e.target.value)}
              required
            />
          )}
        </FormField>
      ) : spec.valueType === "TIME_HHMM" ? (
        <FormField label={`${spec.label} (HH:MM)`}>
          {(props) => (
            <Input
              {...props}
              type="time"
              value={rawValue}
              onChange={(e) => setRawValue(e.target.value)}
              required
            />
          )}
        </FormField>
      ) : (
        <FormField label={spec.label}>
          {(props) => (
            <Input
              {...props}
              value={rawValue}
              maxLength={spec.maxLength}
              onChange={(e) => setRawValue(e.target.value)}
              required
            />
          )}
        </FormField>
      )}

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
        <FormField label="Effective to (IST)">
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

      <FormField label="Change reason">
        {(props) => (
          <Textarea
            {...props}
            value={changeReason}
            onChange={(e) => setChangeReason(e.target.value)}
            maxLength={500}
            required
          />
        )}
      </FormField>
    </FormDialog>
  );
}

function RetireSettingDialog({
  orgId,
  setting,
  onClose,
  onRetired,
}: {
  orgId: number;
  setting: SchoolSetting;
  onClose: () => void;
  onRetired: () => void;
}) {
  const [reason, setReason] = useState("");
  const action = useAction();

  async function onSubmit() {
    const result = await action.run(() =>
      retireSchoolSetting(orgId, setting.id, {
        expected_row_version: setting.row_version,
        change_reason: reason.trim(),
      }),
    );
    if (result && result.ok) onRetired();
  }

  return (
    <FormDialog
      title={`Retire "${SETTING_SPEC_BY_KEY.get(setting.setting_key)?.label ?? setting.setting_key}"`}
      onClose={onClose}
      onSubmit={onSubmit}
      submitLabel="Retire setting"
      danger
      pending={action.pending}
    >
      <p className="text-sm text-secondary">Retiring preserves historical configuration records.</p>
      <ActionError failure={action.failure} />
      <FormField label="Reason for retiring">
        {(props) => (
          <Textarea
            {...props}
            value={reason}
            onChange={(e) => setReason(e.target.value)}
            maxLength={500}
            required
          />
        )}
      </FormField>
    </FormDialog>
  );
}
