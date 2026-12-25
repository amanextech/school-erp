"use client";

/**
 * One editor for a new role, a template copy and a role copy (RBAC-008, RBAC-009, RBAC-010),
 * so the permissions are reviewed and can be changed before anything is saved.
 */

import { useState, type FormEvent } from "react";

import { ActionError, ResourceView, useAction } from "@/components/api-states";
import {
  Button,
  Card,
  FieldError,
  FormField,
  Input,
  Notice,
  Section,
  Select,
  Textarea,
} from "@/design-system";
import {
  createRole,
  listPermissions,
  pageSchools,
  type Permission,
  type Role,
  type School,
  type ScopeType,
} from "@/lib/api/organizations";
import {
  copyExistingRole,
  copyRoleFromTemplate,
  getInstitutionModuleEntitlements,
  listSodRules,
  type RoleTemplate,
  type SodRule,
} from "@/lib/api/rbac";
import { useAccess } from "@/lib/session";
import { useResource } from "@/lib/use-resource";

import { PermissionChanges, PermissionPicker, SodNotes, moduleMap, type Modules } from "./role-permissions";

export type RoleSource =
  | { kind: "blank" }
  | { kind: "template"; template: RoleTemplate }
  | { kind: "role"; role: Role };

const codeFrom = (name: string) =>
  name
    .trim()
    .replace(/[^A-Za-z0-9\s_]+/g, "")
    .replace(/\s+/g, "_")
    .toUpperCase()
    .slice(0, 64);

/** Reference data the role screens share. Only the catalogue is required. */
export async function loadRoleReference(organizationId: number, schoolId?: number) {
  const [permissions, modules, sod] = await Promise.all([
    listPermissions(organizationId, schoolId),
    getInstitutionModuleEntitlements(organizationId, schoolId),
    listSodRules(organizationId, schoolId),
  ]);
  if (!permissions.ok) return permissions;
  return {
    ok: true as const,
    data: {
      permissions: permissions.data,
      modules: moduleMap(modules.ok ? modules.data?.items : []),
      sodRules: sod.ok ? (sod.data?.items ?? []) : [],
      sodUnavailable: !sod.ok,
    },
  };
}

export function RoleComposer({
  organizationId,
  source,
  fixedSchoolId,
  onCancel,
  onCreated,
}: {
  organizationId: number;
  source: RoleSource;
  /** Set in a School workspace: the new role belongs to that School. */
  fixedSchoolId?: number;
  onCancel: () => void;
  onCreated: (role: Role) => void;
}) {
  const data = useResource(async () => {
    const [reference, schools] = await Promise.all([
      loadRoleReference(organizationId, fixedSchoolId),
      fixedSchoolId ? null : pageSchools(organizationId, 100, 0),
    ]);
    if (!reference.ok) return reference;
    return {
      ok: true as const,
      data: { ...reference.data, schools: schools?.ok ? schools.data.items : [] },
    };
  }, `role-composer-${organizationId}-${fixedSchoolId ?? "trust"}`);

  const title =
    source.kind === "blank"
      ? "New role"
      : source.kind === "template"
        ? `Copy template: ${source.template.display_name}`
        : `Copy role: ${source.role.display_name}`;

  return (
    <Section
      title={title}
      description="Nothing is saved until you create the role. It applies to no one until it is assigned."
    >
      <ResourceView resource={data.resource} onRetry={data.retry}>
        {(reference) => (
          <ComposerForm
            organizationId={organizationId}
            source={source}
            fixedSchoolId={fixedSchoolId}
            onCancel={onCancel}
            onCreated={onCreated}
            {...reference}
          />
        )}
      </ResourceView>
    </Section>
  );
}

function ComposerForm({
  organizationId,
  source,
  fixedSchoolId,
  onCancel,
  onCreated,
  permissions,
  modules,
  sodRules,
  sodUnavailable,
  schools,
}: {
  organizationId: number;
  source: RoleSource;
  fixedSchoolId?: number;
  onCancel: () => void;
  onCreated: (role: Role) => void;
  permissions: Permission[];
  modules: Modules;
  sodRules: SodRule[];
  sodUnavailable: boolean;
  schools: School[];
}) {
  const { can } = useAccess(organizationId);
  const original =
    source.kind === "template" ? source.template : source.kind === "role" ? source.role : null;
  // A Trust template can only become a Trust role.
  const trustOnlySource = source.kind === "template" && source.template.scope_type !== "SCHOOL";
  const ownSchools = schools.filter((s) => s.status === "ACTIVE" && can("role.manage", s.id));
  const trustAllowed = !fixedSchoolId && can("role.manage");
  const schoolAllowed = !!fixedSchoolId || (!trustOnlySource && ownSchools.length > 0);

  const [name, setName] = useState(original ? `${original.display_name} Copy` : "");
  const [code, setCode] = useState<string | null>(null);
  const [description, setDescription] = useState(original?.description ?? "");
  const [scope, setScope] = useState<ScopeType>(() => {
    if (fixedSchoolId) return "SCHOOL";
    if (!trustAllowed && schoolAllowed) return "SCHOOL";
    return source.kind === "role" ? (source.role.scope_type ?? "TENANT") : "TENANT";
  });
  const [chosenSchool, setChosenSchool] = useState<number | undefined>(
    source.kind === "role" ? (source.role.school_id ?? undefined) : undefined,
  );
  const [wanted, setWanted] = useState(() => new Set(original?.permissions ?? []));
  const [errors, setErrors] = useState<{ name?: string; code?: string; school?: string; permissions?: string }>({});
  const { pending, failure, run } = useAction();

  const roleCode = code ?? codeFrom(name);
  const schoolId = scope === "SCHOOL" ? (fixedSchoolId ?? chosenSchool) : undefined;
  const inScope = permissions.filter((p) => scope === "TENANT" || p.school_applicable);

  function lockReason(p: Permission, checked: boolean) {
    if (!can(p.code, schoolId)) return "You don’t hold this permission, so you can’t change it";
    if (!checked && p.protected_governance) return "Protected: cannot be added to a custom role";
    if (!checked && p.access_administration && !can("access_admin.manage")) {
      return "Needs access administration authority";
    }
    return null;
  }

  // What would be saved: the chosen permissions that this scope and this person allow.
  const grantable = new Set(
    inScope.filter((p) => !lockReason(p, false)).map((p) => p.code),
  );
  const effective = new Set([...wanted].filter((c) => grantable.has(c)));
  const names = new Map(permissions.map((p) => [p.code, p.description]));
  const leftOut = [...wanted].filter((c) => !effective.has(c)).sort();
  const sourceCodes = new Set(original?.permissions ?? []);
  const added = [...effective].filter((c) => !sourceCodes.has(c)).sort();
  const removed = [...sourceCodes].filter((c) => !effective.has(c)).sort();
  const changed = added.length > 0 || removed.length > 0;

  function select(next: Set<string>) {
    // Keep what is currently left out, so switching scope back restores it.
    setWanted(new Set([...next, ...leftOut]));
  }

  async function submit(event: FormEvent) {
    event.preventDefault();
    const problems = {
      name: name.trim() ? undefined : "Name the role.",
      code: roleCode.trim() ? undefined : "Enter a short code.",
      school: scope === "SCHOOL" && !schoolId ? "Choose the School that owns this role." : undefined,
      permissions: effective.size ? undefined : "Choose at least one permission.",
    };
    setErrors(problems);
    if (Object.values(problems).some(Boolean)) return;
    const body = {
      role_code: roleCode.trim(),
      display_name: name.trim(),
      description: description.trim() || null,
      scope_type: scope,
      school_id: schoolId ?? null,
    };
    const list = [...effective].sort();
    const result = await run(() => {
      if (source.kind === "template") {
        return copyRoleFromTemplate(organizationId, source.template.template_code, {
          ...body,
          permissions: list,
        });
      }
      // Either way the new role records the role it was copied from.
      if (source.kind === "role") {
        return copyExistingRole(organizationId, source.role.id, changed ? { ...body, permissions: list } : body);
      }
      return createRole(organizationId, { ...body, permissions: list });
    });
    if (result?.ok) onCreated(result.data);
  }

  return (
    <Card>
      <form onSubmit={submit} noValidate className="space-y-4">
        {source.kind === "template" && (
          <Notice>
            Starting from the read-only template {source.template.template_code} (version{" "}
            {source.template.version}). The template stays as it is.
          </Notice>
        )}
        {source.kind === "role" && (
          <Notice>
            Starting from {source.role.role_code}, which stays as it is. The new role will record that it was
            copied from that role{changed ? ", with your changes to its permissions" : ""}.
          </Notice>
        )}
        <div className="grid gap-4 sm:grid-cols-2">
          <FormField
            label={original ? "Custom role name" : "Role name"}
            error={errors.name}
            hint={original ? undefined : "For example, Admission Officer."}
          >
            {(props) => (
              <Input {...props} maxLength={120} value={name} onChange={(e) => setName(e.target.value)} />
            )}
          </FormField>
          <FormField label="Role code" error={errors.code} hint="Cannot be changed later.">
            {(props) => (
              <Input {...props} maxLength={64} value={roleCode} onChange={(e) => setCode(e.target.value)} />
            )}
          </FormField>
          <FormField label="Description" optional>
            {(props) => (
              <Textarea
                {...props}
                rows={2}
                maxLength={500}
                value={description}
                onChange={(e) => setDescription(e.target.value)}
              />
            )}
          </FormField>
          {!fixedSchoolId && (
            <FormField label="Role scope">
              {(props) => (
                <Select {...props} value={scope} onChange={(e) => setScope(e.target.value as ScopeType)}>
                  {trustAllowed && <option value="TENANT">Trust-wide</option>}
                  {schoolAllowed && <option value="SCHOOL">School-owned</option>}
                </Select>
              )}
            </FormField>
          )}
          {!fixedSchoolId && scope === "SCHOOL" && (
            <FormField label="Owning School" error={errors.school}>
              {(props) => (
                <Select
                  {...props}
                  value={chosenSchool ?? ""}
                  onChange={(e) => setChosenSchool(Number(e.target.value) || undefined)}
                >
                  <option value="">Choose a School</option>
                  {ownSchools.map((s) => (
                    <option key={s.id} value={s.id}>
                      {s.display_name}
                    </option>
                  ))}
                </Select>
              )}
            </FormField>
          )}
        </div>
        {leftOut.length > 0 && (
          <Notice tone="warning">
            {leftOut.length} permission(s) from the original are not included, because they do not
            apply to this scope or you cannot grant them:{" "}
            {leftOut.map((c) => `${names.get(c) ?? c} (${c})`).join(", ")}.
          </Notice>
        )}
        <PermissionPicker
          permissions={inScope}
          selected={effective}
          onChange={select}
          lockReason={lockReason}
          modules={modules}
        />
        {original && (
          <Card>
            <div className="space-y-2">
              <h3 className="text-sm font-semibold text-heading">
                Compared with {original.display_name}
              </h3>
              <PermissionChanges added={added} removed={removed} permissions={permissions} />
            </div>
          </Card>
        )}
        <SodNotes rules={sodRules} selected={effective} permissions={permissions} unavailable={sodUnavailable} />
        {errors.permissions && (
          <div role="alert">
            <FieldError>{errors.permissions}</FieldError>
          </div>
        )}
        <ActionError
          failure={failure}
          forbidden="You can’t create this role. You need role management, and can only include permissions you hold without an end date."
        />
        <div className="flex flex-wrap gap-2">
          <Button type="submit" variant="primary" disabled={pending}>
            {pending ? "Creating…" : original ? "Create custom role" : "Create role"}
          </Button>
          <Button onClick={onCancel} disabled={pending}>
            Cancel
          </Button>
        </div>
      </form>
    </Card>
  );
}
