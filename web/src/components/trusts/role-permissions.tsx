"use client";

/**
 * Permission presentation for the role screens (RBAC-002, RBAC-010, RBAC-023, RBAC-024).
 *
 * Every classification shown here is the server's (`GET /permissions`); nothing is decided
 * by a permission or role name, and the server still refuses whatever it does not allow.
 */

import { useMemo, useState } from "react";

import {
  Badge,
  Button,
  Card,
  Checkbox,
  EmptyState,
  FieldGroup,
  FormField,
  Input,
  Notice,
  Select,
} from "@/design-system";
import type { Permission } from "@/lib/api/organizations";
import type { InstitutionModuleStatus, SodRule } from "@/lib/api/rbac";

/**
 * Friendly headings for permission resources. A resource with no entry gets a humanized
 * label, so no permission is ever left out.
 */
export const AREAS: Record<string, string> = {
  organization: "Trust profile",
  school: "Schools",
  school_lifecycle: "School lifecycle",
  school_principal: "Governing Principal",
  school_regulatory: "School regulatory profile",
  campus: "Campuses",
  campus_assignment: "School–campus links",
  academic: "Academic structure",
  academic_calendar: "Academic calendar",
  academic_progression: "Academic progression",
  academic_capacity: "Academic capacity",
  policy: "Policies & settings",
  approval_policy: "Approval policies",
  committee: "School committees",
  document: "School compliance documents",
  document_requirement: "Document requirements",
  branding: "School branding",
  numbering: "Numbering schemes",
  trust_legal: "Trust legal entity",
  trust_governance: "Trust governance register",
  trust_branding: "Trust branding",
  trust_template: "Trust academic templates",
  trust_document: "Trust documents",
  membership: "Staff members",
  role: "Roles & assignments",
  access_admin: "Access administration",
  support_grant: "Vendor support access",
  privacy_request: "Privacy requests",
  audit: "Audit history",
  student: "Students",
  student_sensitive: "Student sensitive details",
  student_identity: "Student identity",
  student_document: "Student documents",
  student_duplicate: "Student duplicates",
  student_relationship: "Guardians & contacts",
  student_identifier: "Student identifiers",
  student_register: "General Register",
  student_enrollment: "Student enrollment",
  student_placement: "Student placement",
  student_academic: "Student academic search",
  student_subject: "Student subjects",
  student_eligibility: "Enrollment eligibility",
  student_capacity: "Student capacity",
  student_roster: "Academic rosters",
  student_transfer: "Student transfers",
  student_promotion: "Student promotion",
  student_withdrawal: "Student withdrawal",
  student_certificate: "Student certificates",
  student_privacy: "Student privacy",
  student_retention: "Student retention",
};

const humanize = (value: string) => {
  const words = value.replaceAll("_", " ").trim().toLowerCase();
  return words ? words.charAt(0).toUpperCase() + words.slice(1) : "Other";
};

export const areaLabel = (resource: string) => AREAS[resource] ?? humanize(resource);

/** The operation the server names for a permission. "manage" covers creating and changing. */
export const operationLabel = (action: string) =>
  action === "manage" ? "Create and change" : humanize(action ?? "");

export type Modules = Map<string, InstitutionModuleStatus>;

export const moduleMap = (items: InstitutionModuleStatus[] = []): Modules =>
  new Map(items.map((item) => [item.module_code, item]));

export const moduleLabel = (code: string, modules?: Modules) =>
  modules?.get(code)?.display_name ?? humanize(code ?? "");

const moduleEnabled = (code: string, modules?: Modules) => {
  const state = modules?.get(code)?.state;
  return !state || state === "MANDATORY" || state === "ACTIVE";
};

/** The server's markers for one permission, in plain words. */
export function permissionMarks(permission: Permission, modules?: Modules) {
  const marks: { label: string; tone: "grey" | "blue" | "amber" | "red" }[] = [];
  if (permission.scope_applicability === "TRUST_ONLY" || !permission.school_applicable) {
    marks.push({ label: "Whole Trust only", tone: "grey" });
  }
  if (permission.protected_governance) marks.push({ label: "Protected governance", tone: "blue" });
  if (permission.access_administration) marks.push({ label: "Access administration", tone: "blue" });
  if (permission.sensitive_data) marks.push({ label: "Sensitive data", tone: "red" });
  if (permission.governed_approval) marks.push({ label: "Governed approval", tone: "amber" });
  if (permission.general_delegation === "PROHIBITED") {
    marks.push({ label: "Cannot be delegated", tone: "grey" });
  }
  if (permission.module_code && !moduleEnabled(permission.module_code, modules)) {
    marks.push({ label: "Module not enabled", tone: "amber" });
  }
  return marks;
}

const isOrdinary = (p: Permission) =>
  !p.protected_governance && !p.access_administration && !p.sensitive_data && !p.governed_approval;

function byArea(permissions: Permission[]) {
  const groups = new Map<string, Permission[]>();
  for (const permission of permissions) {
    const area = areaLabel(permission.resource);
    groups.set(area, [...(groups.get(area) ?? []), permission]);
  }
  return [...groups].sort(([a], [b]) => a.localeCompare(b));
}

const matches = (p: Permission, query: string) =>
  !query ||
  [p.code, p.description, areaLabel(p.resource)].some((text) => text.toLowerCase().includes(query));

/** A read-only list of permissions, grouped by area. */
export function PermissionGroups({
  permissions,
  modules,
}: {
  permissions: Permission[];
  modules?: Modules;
}) {
  if (!permissions.length) return <EmptyState title="No permissions" />;
  return (
    <div className="grid gap-4 md:grid-cols-2">
      {byArea(permissions).map(([area, items]) => (
        <Card key={area}>
          <h3 className="text-xs font-semibold uppercase tracking-wide text-secondary">
            {area} ({items.length})
          </h3>
          <ul className="mt-2 space-y-2 text-sm text-primary">
            {items.map((permission) => (
              <li key={permission.code} className="break-words">
                <div className="flex flex-wrap items-center gap-1.5">
                  <span>{permission.description}</span>
                  {permissionMarks(permission, modules).map((mark) => (
                    <Badge key={mark.label} tone={mark.tone}>
                      {mark.label}
                    </Badge>
                  ))}
                </div>
                <span className="block text-xs text-secondary">
                  {operationLabel(permission.action)} · {permission.code}
                </span>
              </li>
            ))}
          </ul>
        </Card>
      ))}
    </div>
  );
}

const CLASSIFICATIONS = {
  ALL: { label: "All classifications", test: () => true },
  SENSITIVE: { label: "Sensitive data", test: (p: Permission) => p.sensitive_data },
  GOVERNANCE: { label: "Protected governance", test: (p: Permission) => p.protected_governance },
  ACCESS: { label: "Access administration", test: (p: Permission) => p.access_administration },
  APPROVAL: { label: "Governed approvals", test: (p: Permission) => p.governed_approval },
  NO_DELEGATION: {
    label: "Cannot be delegated",
    test: (p: Permission) => p.general_delegation === "PROHIBITED",
  },
} satisfies Record<string, { label: string; test: (p: Permission) => boolean }>;

type Classification = keyof typeof CLASSIFICATIONS;

export function PermissionCatalogueView({
  permissions,
  modules,
}: {
  permissions: Permission[];
  modules?: Modules;
}) {
  const [search, setSearch] = useState("");
  const [module, setModule] = useState("");
  const [action, setAction] = useState("");
  const [scope, setScope] = useState<"ALL" | "SCHOOL" | "TRUST">("ALL");
  const [classification, setClassification] = useState<Classification>("ALL");

  const moduleCodes = [...new Set(permissions.map((p) => p.module_code).filter(Boolean))].sort();
  const actions = [...new Set(permissions.map((p) => p.action).filter(Boolean))].sort();

  const filtered = useMemo(() => {
    const query = search.trim().toLowerCase();
    return permissions.filter(
      (p) =>
        (!module || p.module_code === module) &&
        (!action || p.action === action) &&
        (scope === "ALL" || p.school_applicable === (scope === "SCHOOL")) &&
        CLASSIFICATIONS[classification].test(p) &&
        matches(p, query),
    );
  }, [permissions, search, module, action, scope, classification]);

  return (
    <div className="space-y-4">
      <p className="text-sm text-secondary">
        Only permissions that exist in the application today are listed. Planned features are not
        included.
      </p>
      <div className="grid gap-3 sm:grid-cols-2 lg:grid-cols-3">
        <FormField label="Search permissions">
          {(props) => (
            <Input
              {...props}
              type="search"
              placeholder="Search name, code, or area"
              value={search}
              onChange={(e) => setSearch(e.target.value)}
            />
          )}
        </FormField>
        <FormField label="Module">
          {(props) => (
            <Select {...props} value={module} onChange={(e) => setModule(e.target.value)}>
              <option value="">All modules</option>
              {moduleCodes.map((code) => (
                <option key={code} value={code}>
                  {moduleLabel(code, modules)}
                </option>
              ))}
            </Select>
          )}
        </FormField>
        <FormField label="Operation">
          {(props) => (
            <Select {...props} value={action} onChange={(e) => setAction(e.target.value)}>
              <option value="">All operations</option>
              {actions.map((code) => (
                <option key={code} value={code}>
                  {operationLabel(code)}
                </option>
              ))}
            </Select>
          )}
        </FormField>
        <FormField label="Applicability">
          {(props) => (
            <Select {...props} value={scope} onChange={(e) => setScope(e.target.value as typeof scope)}>
              <option value="ALL">Any scope</option>
              <option value="SCHOOL">School or Trust</option>
              <option value="TRUST">Whole Trust only</option>
            </Select>
          )}
        </FormField>
        <FormField label="Classification">
          {(props) => (
            <Select
              {...props}
              value={classification}
              onChange={(e) => setClassification(e.target.value as Classification)}
            >
              {Object.entries(CLASSIFICATIONS).map(([key, { label }]) => (
                <option key={key} value={key}>
                  {label}
                </option>
              ))}
            </Select>
          )}
        </FormField>
      </div>
      <p className="text-xs text-secondary" role="status">
        Showing {filtered.length} of {permissions.length} permissions.
      </p>
      {filtered.length === 0 ? (
        <EmptyState title="No matching permissions">Clear the search or a filter.</EmptyState>
      ) : (
        moduleCodes
          .concat(filtered.some((p) => !p.module_code) ? [""] : [])
          .filter((code) => filtered.some((p) => (p.module_code ?? "") === code))
          .map((code) => (
            <section key={code} className="space-y-2" aria-label={moduleLabel(code, modules)}>
              <h2 className="text-sm font-semibold text-heading">{moduleLabel(code, modules)}</h2>
              <PermissionGroups
                permissions={filtered.filter((p) => (p.module_code ?? "") === code)}
                modules={modules}
              />
            </section>
          ))
      )}
    </div>
  );
}

/**
 * Individual and per-area selection. `lockReason` says why a box cannot be changed; group
 * selection never picks a locked, sensitive, protected, access-administration or approval
 * permission.
 */
export function PermissionPicker({
  permissions,
  selected,
  onChange,
  lockReason,
  modules,
}: {
  permissions: Permission[];
  selected: Set<string>;
  onChange: (selected: Set<string>) => void;
  lockReason: (permission: Permission, checked: boolean) => string | null;
  modules?: Modules;
}) {
  const [search, setSearch] = useState("");
  const [filter, setFilter] = useState<"SELECTED" | Classification>("ALL");

  const visible = useMemo(() => {
    const query = search.trim().toLowerCase();
    return permissions.filter(
      (p) =>
        (filter === "SELECTED" ? selected.has(p.code) : CLASSIFICATIONS[filter].test(p)) &&
        matches(p, query),
    );
  }, [permissions, search, filter, selected]);

  function setAll(items: Permission[], on: boolean) {
    const next = new Set(selected);
    for (const p of items) {
      if (lockReason(p, next.has(p.code))) continue;
      if (on && isOrdinary(p)) next.add(p.code);
      if (!on) next.delete(p.code);
    }
    onChange(next);
  }

  return (
    <fieldset className="space-y-3">
      <legend className="text-sm font-medium text-primary">
        Permissions ({selected.size} selected)
      </legend>
      <p className="text-xs text-secondary">
        You can only add or remove permissions you hold yourself. “Select ordinary” never adds
        sensitive, protected, access-administration or approval permissions: choose those one by
        one. Hidden or filtered permissions keep their selection.
      </p>
      <div className="grid gap-3 sm:grid-cols-2">
        <FormField label="Search permissions">
          {(props) => (
            <Input
              {...props}
              type="search"
              placeholder="Filter by code, name, or area"
              value={search}
              onChange={(e) => setSearch(e.target.value)}
              // Enter in a filter box must not submit the role.
              onKeyDown={(e) => e.key === "Enter" && e.preventDefault()}
            />
          )}
        </FormField>
        <FormField label="Filter">
          {(props) => (
            <Select {...props} value={filter} onChange={(e) => setFilter(e.target.value as typeof filter)}>
              <option value="SELECTED">Selected only ({selected.size})</option>
              {Object.entries(CLASSIFICATIONS).map(([key, { label }]) => (
                <option key={key} value={key}>
                  {key === "ALL" ? `All permissions (${permissions.length})` : label}
                </option>
              ))}
            </Select>
          )}
        </FormField>
      </div>
      {visible.length === 0 ? (
        <EmptyState title="No permissions match this filter" />
      ) : (
        // A long catalogue scrolls in its own box, so the save actions stay within reach.
        <div
          role="group"
          aria-label="Permission list"
          tabIndex={0}
          className="mt-2 grid max-h-[32rem] gap-3 overflow-y-auto pr-1 md:grid-cols-2"
        >
          {byArea(visible).map(([area, items]) => (
            <div key={area} className="min-w-0 break-words">
              <FieldGroup legend={area}>
                <div className="flex flex-wrap gap-2">
                  <Button variant="subtle" aria-label={`Select ordinary ${area}`} onClick={() => setAll(items, true)}>
                    Select ordinary
                  </Button>
                  <Button variant="subtle" aria-label={`Clear ${area}`} onClick={() => setAll(items, false)}>
                    Clear
                  </Button>
                </div>
                {items.map((permission) => {
                  const checked = selected.has(permission.code);
                  const locked = lockReason(permission, checked);
                  const marks = permissionMarks(permission, modules).map((m) => m.label);
                  return (
                    <Checkbox
                      key={permission.code}
                      hint={[permission.code, ...marks, ...(locked ? [locked] : [])].join(" · ")}
                      disabled={!!locked}
                      checked={checked}
                      onChange={(event) => {
                        const next = new Set(selected);
                        if (event.target.checked) next.add(permission.code);
                        else next.delete(permission.code);
                        onChange(next);
                      }}
                    >
                      {permission.description}
                    </Checkbox>
                  );
                })}
              </FieldGroup>
            </div>
          ))}
        </div>
      )}
    </fieldset>
  );
}

/** Permissions added or removed, named in plain language. */
export function PermissionChanges({
  added,
  removed,
  permissions,
}: {
  added: string[];
  removed: string[];
  permissions: Permission[];
}) {
  const names = new Map(permissions.map((p) => [p.code, p.description]));
  if (!added.length && !removed.length) {
    return <p className="text-xs text-secondary">No permission differences.</p>;
  }
  return (
    <>
      {(
        [
          ["Adding", added],
          ["Removing", removed],
        ] as const
      ).map(
        ([label, codes]) =>
          codes.length > 0 && (
            <div key={label} className="break-words text-xs">
              <strong className="text-primary">
                {label} ({codes.length}):
              </strong>{" "}
              {codes.map((code) => `${names.get(code) ?? code} (${code})`).join(", ")}
            </div>
          ),
      )}
    </>
  );
}

/**
 * The institution's own separation-of-duties rules that name two selected permissions.
 * Shown for information: the server decides what is refused, and when.
 */
export function SodNotes({
  rules,
  selected,
  permissions,
  unavailable,
}: {
  rules: SodRule[];
  selected: Set<string>;
  permissions: Permission[];
  unavailable?: boolean;
}) {
  const names = new Map(permissions.map((p) => [p.code, p.description]));
  const found = rules.filter(
    (r) => r.status === "ACTIVE" && selected.has(r.permission_a_code) && selected.has(r.permission_b_code),
  );
  return (
    <>
      {unavailable && (
        <Notice tone="warning">
          Separation-of-duties rules could not be loaded, so warnings may be missing. The server still refuses a
          mandatory conflict.
        </Notice>
      )}
      {found.map((rule) => (
        <Notice key={rule.id} tone={rule.severity === "MANDATORY" ? "error" : "warning"}>
          <strong>
            {rule.severity === "MANDATORY" ? "Mandatory separation of duties" : "Advisory warning"}:{" "}
            {rule.display_name}.
          </strong>{" "}
          This role holds both “{names.get(rule.permission_a_code) ?? rule.permission_a_code}” and “
          {names.get(rule.permission_b_code) ?? rule.permission_b_code}”.{" "}
          {rule.severity === "MANDATORY"
            ? "The server refuses any assignment or change that would give one person both."
            : "You can still save; review who will hold this role."}
        </Notice>
      ))}
    </>
  );
}
