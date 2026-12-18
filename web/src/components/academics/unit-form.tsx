"use client";

import { useState } from "react";

import { ActionError, useAction } from "@/components/api-states";
import { Checkbox, FormDialog, FormField, Input, Select } from "@/design-system";
import type { UnitValues } from "@/lib/api/academics";
import type { ApiResult } from "@/lib/api/client";

export interface Field {
  key: string;
  label: string;
  type?: "text" | "number" | "date" | "select" | "checkbox";
  /** For selects. ``numeric`` options are record identifiers. */
  options?: [value: string, label: string][];
  numeric?: boolean;
  required?: boolean;
  maxLength?: number;
  hint?: string;
  /** Set when the record is made and fixed afterwards. */
  createOnly?: boolean;
}

type Draft = Record<string, string | boolean>;

const toDraft = (fields: Field[], record: object | null, defaults: UnitValues): Draft =>
  Object.fromEntries(
    fields.map((f) => {
      const value = (record ? (record as Record<string, unknown>)[f.key] : defaults[f.key]) ?? null;
      return [f.key, f.type === "checkbox" ? Boolean(value) : value === null ? "" : String(value)];
    }),
  );

function toValue(field: Field, raw: string | boolean): UnitValues[string] {
  if (typeof raw === "boolean") return raw;
  const text = raw.trim();
  if (text === "") return null;
  return field.type === "number" || field.numeric ? Number(text) : text;
}

/**
 * One form for departments, academic units and configuration details. Editing sends only what changed;
 * relationships, codes and dates are judged by the server, whose refusal is shown.
 */
export function UnitForm<T>({
  title,
  submitLabel,
  fields,
  record = null,
  defaults = {},
  forbidden,
  note,
  save,
  onSaved,
  onReload,
  onClose,
}: {
  title: string;
  submitLabel: string;
  fields: Field[];
  record?: object | null;
  defaults?: UnitValues;
  forbidden: string;
  note?: string;
  save: (values: UnitValues) => Promise<ApiResult<T>>;
  onSaved: (data: T) => void;
  onReload?: () => void;
  onClose: () => void;
}) {
  const shown = record ? fields.filter((f) => !f.createOnly) : fields;
  const [initial] = useState(() => toDraft(shown, record, defaults));
  const [draft, setDraft] = useState(initial);
  const [errors, setErrors] = useState<Record<string, string>>({});
  const { pending, failure, run } = useAction();

  async function submit() {
    const missing = Object.fromEntries(
      shown.filter((f) => f.required && toValue(f, draft[f.key]) === null).map((f) => [f.key, `Enter ${f.label.toLowerCase()}.`]),
    );
    setErrors(missing);
    if (Object.keys(missing).length) return;
    const changed = record ? shown.filter((f) => draft[f.key] !== initial[f.key]) : shown;
    if (record && changed.length === 0) {
      onClose();
      return;
    }
    const result = await run(() => save(Object.fromEntries(changed.map((f) => [f.key, toValue(f, draft[f.key])]))));
    if (result?.ok) onSaved(result.data);
  }

  const set = (key: string, value: string | boolean) => setDraft((d) => ({ ...d, [key]: value }));

  return (
    <FormDialog title={title} submitLabel={submitLabel} pending={pending} onSubmit={() => void submit()} onClose={onClose}>
      <ActionError failure={failure} forbidden={forbidden} onReload={onReload} />
      {note && <p className="text-sm text-secondary">{note}</p>}
      <div className="grid gap-4 sm:grid-cols-2">
        {shown.map((f) =>
          f.type === "checkbox" ? (
            <Checkbox key={f.key} checked={Boolean(draft[f.key])} onChange={(e) => set(f.key, e.target.checked)}>
              {f.label}
            </Checkbox>
          ) : (
            <FormField key={f.key} label={f.label} optional={!f.required} error={errors[f.key]} hint={f.hint}>
              {(p) =>
                f.type === "select" ? (
                  <Select {...p} value={String(draft[f.key])} onChange={(e) => set(f.key, e.target.value)}>
                    <option value="">{f.required ? "Choose" : "None"}</option>
                    {f.options?.map(([value, label]) => (
                      <option key={value} value={value}>
                        {label}
                      </option>
                    ))}
                  </Select>
                ) : (
                  <Input
                    {...p}
                    type={f.type ?? "text"}
                    min={f.type === "number" ? 1 : undefined}
                    maxLength={f.maxLength}
                    value={String(draft[f.key])}
                    onChange={(e) => set(f.key, e.target.value)}
                  />
                )
              }
            </FormField>
          ),
        )}
      </div>
    </FormDialog>
  );
}
