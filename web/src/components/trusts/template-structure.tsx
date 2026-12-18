"use client";

import { Badge, Button, Card, Checkbox, DataTable, EmptyState, FormField, Input, Select } from "@/design-system";
import type { Row, Structure } from "@/lib/api/trust-templates";

/**
 * The content of a master template, shown and edited as dedicated fields, never as raw JSON.
 * The sections and fields are exactly those the server accepts (docs/FOUNDATION-API-REFERENCE.md,
 * "Structure format"). Everything is addressed by business code. Whether the content is valid is
 * decided by the server; a draft may be incomplete.
 */

type Field = {
  key: string;
  label: string;
  type: "text" | "number" | "bool" | "select" | "ref" | "multi";
  options?: string[];
  /** For `ref` and `multi`: the section and key whose values may be chosen. */
  from?: [section: string, key: string];
  hint?: string;
};

type SectionSpec = {
  key: string;
  label: string;
  one: string;
  intro?: string;
  fields: Field[];
  nested?: { key: string; label: string; one: string; fields: Field[] };
};

const SUBJECT_CATEGORIES = ["CORE", "LANGUAGE", "ELECTIVE", "CO_CURRICULAR", "VOCATIONAL", "SKILL", "OTHER"];

export const SECTIONS: SectionSpec[] = [
  {
    key: "departments", label: "Departments", one: "department",
    fields: [
      { key: "department_code", label: "Code", type: "text" },
      { key: "name", label: "Name", type: "text" },
    ],
  },
  {
    key: "streams", label: "Streams", one: "stream",
    fields: [
      { key: "stream_code", label: "Code", type: "text" },
      { key: "name", label: "Name", type: "text" },
      { key: "department_code", label: "Department", type: "ref", from: ["departments", "department_code"] },
    ],
  },
  {
    key: "levels", label: "Levels", one: "level",
    intro: "A level can name an earlier level as its parent.",
    fields: [
      { key: "level_code", label: "Code", type: "text" },
      { key: "name", label: "Name", type: "text" },
      { key: "parent_level_code", label: "Parent level", type: "ref", from: ["levels", "level_code"] },
    ],
  },
  {
    key: "classes", label: "Classes and sections", one: "class",
    fields: [
      { key: "class_code", label: "Code", type: "text" },
      { key: "name", label: "Name", type: "text" },
      { key: "level_code", label: "Level", type: "ref", from: ["levels", "level_code"] },
      { key: "department_code", label: "Department", type: "ref", from: ["departments", "department_code"] },
      { key: "allows_streams", label: "Allows streams", type: "bool" },
    ],
    nested: {
      key: "sections", label: "Sections", one: "section",
      fields: [
        { key: "section_code", label: "Code", type: "text" },
        { key: "name", label: "Name", type: "text" },
        { key: "stream_code", label: "Stream", type: "ref", from: ["streams", "stream_code"] },
        { key: "capacity", label: "Capacity", type: "number" },
      ],
    },
  },
  {
    key: "mediums", label: "Teaching mediums", one: "medium",
    fields: [
      { key: "medium_code", label: "Code", type: "text" },
      { key: "name", label: "Name", type: "text" },
      { key: "description", label: "Description", type: "text" },
    ],
  },
  {
    key: "subjects", label: "Subjects", one: "subject",
    fields: [
      { key: "subject_code", label: "Code", type: "text" },
      { key: "name", label: "Name", type: "text" },
      { key: "category", label: "Category", type: "select", options: SUBJECT_CATEGORIES },
      { key: "department_code", label: "Department", type: "ref", from: ["departments", "department_code"] },
      { key: "description", label: "Description", type: "text" },
    ],
  },
  {
    key: "medium_assignments", label: "Medium assignments", one: "medium assignment",
    intro: "Target CONFIG applies to the whole configuration; CLASS needs a class; STREAM needs a stream.",
    fields: [
      { key: "medium_code", label: "Medium", type: "ref", from: ["mediums", "medium_code"] },
      { key: "target_kind", label: "Target", type: "select", options: ["CONFIG", "CLASS", "STREAM"] },
      { key: "class_code", label: "Class", type: "ref", from: ["classes", "class_code"] },
      { key: "stream_code", label: "Stream", type: "ref", from: ["streams", "stream_code"] },
      { key: "is_primary", label: "Primary medium", type: "bool" },
    ],
  },
  {
    key: "offerings", label: "Curriculum offerings", one: "offering",
    intro: "Each offering has a reference used by subject groups.",
    fields: [
      { key: "ref", label: "Reference", type: "text" },
      { key: "subject_code", label: "Subject", type: "ref", from: ["subjects", "subject_code"] },
      { key: "level_code", label: "Level", type: "ref", from: ["levels", "level_code"] },
      { key: "class_code", label: "Class", type: "ref", from: ["classes", "class_code"] },
      { key: "stream_code", label: "Stream", type: "ref", from: ["streams", "stream_code"] },
      { key: "offering_type", label: "Type", type: "select", options: ["MANDATORY", "ELECTIVE"] },
    ],
  },
  {
    key: "groups", label: "Subject groups", one: "subject group",
    fields: [
      { key: "group_code", label: "Code", type: "text" },
      { key: "name", label: "Name", type: "text" },
      { key: "group_kind", label: "Kind", type: "select", options: ["MANDATORY_SET", "ELECTIVE_GROUP"] },
      { key: "class_code", label: "Class", type: "ref", from: ["classes", "class_code"] },
      { key: "stream_code", label: "Stream", type: "ref", from: ["streams", "stream_code"] },
      { key: "min_select", label: "Fewest to choose", type: "number" },
      { key: "max_select", label: "Most to choose", type: "number" },
      { key: "items", label: "Offerings in the group", type: "multi", from: ["offerings", "ref"] },
    ],
  },
];

const codesOf = (s: Structure, from: [string, string]) =>
  (s[from[0]] ?? []).map((r) => String(r[from[1]] ?? "").trim()).filter(Boolean);

/** Empty values are left out so the server applies its own defaults. */
export function cleanStructure(s: Structure): Structure {
  const clean = (row: Row): Row => {
    const out: Row = {};
    for (const [k, v] of Object.entries(row)) {
      if (v === "" || v === undefined || v === null) continue;
      out[k] = Array.isArray(v) && v.length && typeof v[0] === "object" ? (v as Row[]).map(clean) : v;
    }
    return out;
  };
  const out: Structure = {};
  for (const spec of SECTIONS) if ((s[spec.key] ?? []).length) out[spec.key] = s[spec.key].map(clean);
  return out;
}

export const countRows = (s: Structure) => SECTIONS.reduce((n, spec) => n + (s[spec.key]?.length ?? 0), 0);

// --- Read-only ---------------------------------------------------------------------------

const show = (v: unknown) =>
  Array.isArray(v) ? v.map((x) => (typeof x === "object" ? "" : String(x))).filter(Boolean).join(", ")
  : typeof v === "boolean" ? (v ? "Yes" : "No")
  : v === null || v === undefined ? "" : String(v);

export function StructureView({ structure }: { structure: Structure }) {
  const present = SECTIONS.filter((spec) => (structure[spec.key] ?? []).length > 0);
  if (present.length === 0) {
    return <EmptyState title="No content">This version has no configuration content.</EmptyState>;
  }
  return (
    <div className="space-y-5">
      {present.map((spec) => (
        <div key={spec.key} className="space-y-2">
          <h4 className="text-sm font-semibold text-heading">
            {spec.label} <Badge tone="grey">{String(structure[spec.key].length)}</Badge>
          </h4>
          <DataTable
            label={spec.label}
            rows={structure[spec.key]}
            rowKey={(r) => structure[spec.key].indexOf(r)}
            columns={[
              ...spec.fields.map((f) => ({ header: f.label, cell: (r: Row) => show(r[f.key]) })),
              ...(spec.nested
                ? [{
                    header: spec.nested.label,
                    cell: (r: Row) => show(((r[spec.nested!.key] as Row[]) ?? []).map((x) => x.section_code ?? x.name)),
                  }]
                : []),
            ]}
          />
        </div>
      ))}
    </div>
  );
}

// --- Editor ------------------------------------------------------------------------------

function FieldInput({
  spec, index, field, row, structure, onChange,
}: {
  spec: string;
  index: number;
  field: Field;
  row: Row;
  structure: Structure;
  onChange: (value: unknown) => void;
}) {
  const label = `${spec} ${index + 1} ${field.label}`;
  const value = row[field.key];
  if (field.type === "bool") {
    return (
      <Checkbox aria-label={label} checked={value === true} onChange={(e) => onChange(e.target.checked)}>
        {field.label}
      </Checkbox>
    );
  }
  if (field.type === "multi") {
    const chosen = (Array.isArray(value) ? value : []) as string[];
    const options = codesOf(structure, field.from!);
    return (
      <fieldset className="space-y-1">
        <legend className="text-sm font-medium">{field.label}</legend>
        {options.length === 0 && <p className="text-xs text-secondary">Add offerings first.</p>}
        {options.map((o) => (
          <Checkbox
            key={o}
            aria-label={`${label} ${o}`}
            checked={chosen.includes(o)}
            onChange={(e) => onChange(e.target.checked ? [...chosen, o] : chosen.filter((x) => x !== o))}
          >
            {o}
          </Checkbox>
        ))}
      </fieldset>
    );
  }
  return (
    <FormField label={field.label} hint={field.hint}>
      {(props) =>
        field.type === "select" || field.type === "ref" ? (
          <Select {...props} aria-label={label} value={String(value ?? "")} onChange={(e) => onChange(e.target.value)}>
            <option value="">{field.type === "ref" ? "None" : "Choose"}</option>
            {(field.type === "select" ? field.options! : [...new Set(codesOf(structure, field.from!))]).map((o) => (
              <option key={o} value={o}>{o}</option>
            ))}
          </Select>
        ) : field.type === "number" ? (
          <Input
            {...props}
            aria-label={label}
            inputMode="numeric"
            value={String(value ?? "")}
            onChange={(e) => onChange(e.target.value === "" ? "" : /^\d+$/.test(e.target.value) ? Number(e.target.value) : value)}
          />
        ) : (
          <Input {...props} aria-label={label} maxLength={160} value={String(value ?? "")} onChange={(e) => onChange(e.target.value)} />
        )
      }
    </FormField>
  );
}

export function StructureEditor({
  structure, onChange, disabled,
}: {
  structure: Structure;
  onChange: (next: Structure) => void;
  disabled?: boolean;
}) {
  const setRows = (key: string, rows: Row[]) => onChange({ ...structure, [key]: rows });

  return (
    <div className="space-y-5">
      {SECTIONS.map((spec) => {
        const rows = structure[spec.key] ?? [];
        return (
          <Card key={spec.key}>
            <div className="space-y-3">
              <div className="flex flex-wrap items-center justify-between gap-2">
                <h4 className="text-sm font-semibold text-heading">
                  {spec.label} <Badge tone="grey">{String(rows.length)}</Badge>
                </h4>
                <Button disabled={disabled} onClick={() => setRows(spec.key, [...rows, {}])}>
                  {`Add ${spec.one}`}
                </Button>
              </div>
              {spec.intro && <p className="text-xs text-secondary">{spec.intro}</p>}
              {rows.length === 0 && <p className="text-sm text-secondary">None yet.</p>}
              {rows.map((row, i) => (
                <div key={i} className="space-y-3 rounded-control border border-line p-3">
                  <div className="grid gap-3 sm:grid-cols-2 lg:grid-cols-3">
                    {spec.fields.map((f) => (
                      <FieldInput
                        key={f.key}
                        spec={spec.one}
                        index={i}
                        field={f}
                        row={row}
                        structure={structure}
                        onChange={(v) => setRows(spec.key, rows.map((r, j) => (j === i ? { ...r, [f.key]: v } : r)))}
                      />
                    ))}
                  </div>
                  {spec.nested && (
                    <div className="space-y-2 border-l-2 border-line pl-3">
                      <p className="text-xs font-medium text-secondary">{spec.nested.label}</p>
                      {((row[spec.nested.key] as Row[]) ?? []).map((sub, k) => (
                        <div key={k} className="grid gap-3 sm:grid-cols-2 lg:grid-cols-4">
                          {spec.nested!.fields.map((f) => (
                            <FieldInput
                              key={f.key}
                              spec={`${spec.one} ${i + 1} ${spec.nested!.one}`}
                              index={k}
                              field={f}
                              row={sub}
                              structure={structure}
                              onChange={(v) => {
                                const subs = ((row[spec.nested!.key] as Row[]) ?? []).map((x, m) => (m === k ? { ...x, [f.key]: v } : x));
                                setRows(spec.key, rows.map((r, j) => (j === i ? { ...r, [spec.nested!.key]: subs } : r)));
                              }}
                            />
                          ))}
                          <div className="flex items-end">
                            <Button
                              disabled={disabled}
                              aria-label={`Remove ${spec.one} ${i + 1} ${spec.nested!.one} ${k + 1}`}
                              onClick={() => {
                                const subs = ((row[spec.nested!.key] as Row[]) ?? []).filter((_, m) => m !== k);
                                setRows(spec.key, rows.map((r, j) => (j === i ? { ...r, [spec.nested!.key]: subs } : r)));
                              }}
                            >
                              Remove {spec.nested!.one}
                            </Button>
                          </div>
                        </div>
                      ))}
                      <Button
                        disabled={disabled}
                        aria-label={`Add ${spec.one} ${i + 1} ${spec.nested.one}`}
                        onClick={() =>
                          setRows(spec.key, rows.map((r, j) => (j === i ? { ...r, [spec.nested!.key]: [...((r[spec.nested!.key] as Row[]) ?? []), {}] } : r)))
                        }
                      >
                        Add {spec.nested.one}
                      </Button>
                    </div>
                  )}
                  <Button disabled={disabled} aria-label={`Remove ${spec.one} ${i + 1}`} onClick={() => setRows(spec.key, rows.filter((_, j) => j !== i))}>
                    Remove {spec.one}
                  </Button>
                </div>
              ))}
            </div>
          </Card>
        );
      })}
    </div>
  );
}
