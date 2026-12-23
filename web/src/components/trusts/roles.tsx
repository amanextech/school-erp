"use client";

import Link from "next/link";
import { useParams, useRouter } from "next/navigation";
import { useMemo, useState, type FormEvent } from "react";

import { ActionError, ConfirmDialog, ResourceView, useAction } from "@/components/api-states";
import {
  BackLink,
  Badge,
  Button,
  Card,
  Checkbox,
  DataTable,
  Disclosure,
  EmptyState,
  FieldError,
  FieldGroup,
  FormDialog,
  FormField,
  Input,
  Notice,
  PanelTabs,
  Section,
  Select,
  StatusBadge,
  TabPanel,
  Textarea,
  buttonClass,
  linkClass,
} from "@/design-system";
import {
  createRole,
  getRole,
  listPermissions,
  updateRole,
  type Permission,
  type Role,
  type ScopeType,
} from "@/lib/api/organizations";
import {
  copyExistingRole,
  copyRoleFromTemplate,
  listRoleTemplates,
  previewRoleImpact,
  type RoleImpactPreview,
  type RoleTemplate,
} from "@/lib/api/rbac";
import { useAccess } from "@/lib/session";
import { useResource } from "@/lib/use-resource";

import { loadRoleChoices } from "./staff";
import { useSchoolScope, useTrust } from "./trust-shell";

/**
 * Friendly groupings for all permission resources in the backend catalogue.
 * Any newly introduced or unrecognized resource falls back to a humanized label
 * so no permission code is ever silently omitted.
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

/** Protected governance permissions (matching backend authz/permissions.py constants). */
export const PROTECTED_GOVERNANCE_PERMISSIONS = new Set([
  "access_admin.manage",
  "school_principal.manage",
  "school_lifecycle.manage",
  "role.manage",
  "role.assign",
]);

/** Governed approval permissions (matching backend GOVERNED_APPROVAL_PERMISSIONS). */
export const GOVERNED_APPROVAL_PERMISSIONS = new Set([
  "academic_capacity.approve",
  "student_privacy.approve",
  "student_register.decide",
  "student_retention.approve",
  "student_transfer.decide",
]);

export function areaLabel(resource: string): string {
  if (AREAS[resource]) return AREAS[resource];
  const cleaned = resource.replaceAll("_", " ").trim();
  return cleaned ? cleaned.charAt(0).toUpperCase() + cleaned.slice(1) : "Other permissions";
}

function byArea(permissions: Permission[]) {
  const groups = new Map<string, Permission[]>();
  for (const permission of permissions) {
    const area = areaLabel(permission.resource);
    groups.set(area, [...(groups.get(area) ?? []), permission]);
  }
  return [...groups];
}

const ProtectedBadge = () => <Badge tone="blue">Protected system role</Badge>;

function RoleScopeBadge({ role }: { role: Role }) {
  if (role.is_system_role) return <ProtectedBadge />;
  if (role.scope_type === "SCHOOL") return <Badge tone="amber">School-owned</Badge>;
  return <Badge tone="grey">Trust-wide</Badge>;
}

function ProvenanceLine({ role }: { role: Role }) {
  const parts: string[] = [];
  if (role.template_code) {
    parts.push(
      role.source_template_version
        ? `From template ${role.template_code} (v${role.source_template_version})`
        : `From template ${role.template_code}`,
    );
  }
  if (role.source_role_id) {
    parts.push(`Copied from role #${role.source_role_id}`);
  }
  if (parts.length === 0) return null;
  return <span className="block text-xs text-secondary">{parts.join(" · ")}</span>;
}

const codeFrom = (name: string) =>
  name
    .trim()
    .replace(/[^A-Za-z0-9\s_]+/g, "")
    .replace(/\s+/g, "_")
    .toUpperCase()
    .slice(0, 64);

export function RoleList() {
  const { trust } = useTrust();
  const { can } = useAccess(trust.id);
  const { isSchoolWorkspace, schoolId: schoolScopeId } = useSchoolScope(trust.id);
  const [tab, setTab] = useState<"roles" | "templates" | "catalogue">("roles");
  const [copyingTemplate, setCopyingTemplate] = useState<RoleTemplate | null>(null);
  const [notice, setNotice] = useState("");
  const router = useRouter();

  const data = useResource(async () => {
    const [choices, templates] = await Promise.all([
      loadRoleChoices(trust.id, schoolScopeId),
      listRoleTemplates(trust.id, { schoolId: schoolScopeId }),
    ]);
    if (!choices.ok) return choices;
    return {
      ok: true as const,
      data: {
        ...choices.data,
        templates: templates.ok ? templates.data.items : [],
        templatesError: templates.ok ? null : templates.message,
      },
    };
  }, `roles-${trust.id}-${schoolScopeId ?? "all"}`);

  const base = `/trusts/${trust.id}/roles`;
  const canCreate = can("role.manage", schoolScopeId);

  return (
    <ResourceView resource={data.resource} onRetry={data.retry}>
      {({ roles, permissions, templates, templatesError }) => {
        const permMap = new Map(permissions.map((p) => [p.code, p]));
        return (
          <div className="space-y-6">
            {notice && <Notice tone="success">{notice}</Notice>}
            <Section
              title={schoolScopeId ? "School Roles & Templates" : "Roles & Templates"}
              description={
                schoolScopeId
                  ? "Manage School-owned custom roles, inspect approved Trust-wide roles (read-only), and copy product role templates."
                  : "A role is a named set of permissions independent of staff designations. Product templates are immutable starting points."
              }
              actions={
                canCreate ? (
                  <Link href={`${base}/new`} className={buttonClass("primary")}>
                    New role
                  </Link>
                ) : undefined
              }
            >
              <PanelTabs
                label="Role administration sections"
                idPrefix="role-admin"
                tabs={[
                  { id: "roles", label: `Roles (${roles.length})` },
                  { id: "templates", label: `Role Templates (${templates.length})` },
                  { id: "catalogue", label: `Permission Catalogue (${permissions.length})` },
                ]}
                value={tab}
                onChange={(id) => setTab(id)}
              />

              {tab === "roles" && (
              <TabPanel idPrefix="role-admin" id="roles">
                {roles.length === 0 ? (
                  <EmptyState title="No roles yet" />
                ) : (
                  <DataTable
                    label="Roles"
                    rows={roles}
                    rowKey={(role) => role.id}
                    columns={[
                      {
                        header: "Role",
                        cell: (role) => (
                          <>
                            <Link href={`${base}/${role.id}`} className={linkClass}>
                              {role.display_name}
                            </Link>{" "}
                            <RoleScopeBadge role={role} />
                            <span className="block text-xs text-secondary">{role.role_code}</span>
                            {role.description && (
                              <span className="block text-xs text-secondary">{role.description}</span>
                            )}
                            <ProvenanceLine role={role} />
                          </>
                        ),
                      },
                      { header: "Status", cell: (role) => <StatusBadge status={role.status} /> },
                      {
                        header: "Permissions",
                        cell: (role) => role.permissions.length,
                        nowrap: true,
                      },
                      {
                        header: "Active assignments",
                        cell: (role) =>
                          typeof role.active_assignment_count === "number"
                            ? role.active_assignment_count
                            : "—",
                        nowrap: true,
                      },
                    ]}
                  />
                )}
              </TabPanel>
              )}

              {tab === "templates" && (
              <TabPanel idPrefix="role-admin" id="templates">
                <div className="space-y-4">
                  <Notice tone="info">
                    Product role templates are immutable starting points. Copy a template to create
                    a customizable institutional role without modifying the template itself.
                  </Notice>
                  {templatesError && <Notice tone="warning">{templatesError}</Notice>}
                  {templates.length === 0 ? (
                    <EmptyState title="No role templates available" />
                  ) : (
                    <div className="grid gap-4">
                      {templates.map((template) => (
                        <Card key={template.template_code}>
                          <div className="flex flex-wrap items-start justify-between gap-3">
                            <div className="space-y-1">
                              <div className="flex flex-wrap items-center gap-2">
                                <h3 className="text-base font-semibold text-heading">
                                  {template.display_name}
                                </h3>
                                <Badge tone="blue">Product template v{template.version}</Badge>
                                <Badge tone={template.scope_type === "SCHOOL" ? "amber" : "grey"}>
                                  {template.scope_type === "SCHOOL" ? "School scope" : "Trust scope"}
                                </Badge>
                              </div>
                              <p className="text-xs text-secondary">{template.template_code}</p>
                              <p className="text-sm text-secondary">{template.description}</p>
                            </div>
                            {canCreate && (
                              <Button
                                variant="secondary"
                                onClick={() => setCopyingTemplate(template)}
                              >
                                Copy to custom role
                              </Button>
                            )}
                          </div>
                          <div className="mt-3">
                            <Disclosure
                              summary={`Inspect permissions (${template.permissions.length})`}
                            >
                              <ul className="mt-2 grid gap-1 text-sm sm:grid-cols-2">
                                {template.permissions.map((code) => {
                                  const meta = permMap.get(code);
                                  return (
                                    <li key={code} className="text-primary">
                                      <span>{meta?.description ?? code}</span>
                                      <span className="block text-xs text-secondary">{code}</span>
                                    </li>
                                  );
                                })}
                              </ul>
                            </Disclosure>
                          </div>
                        </Card>
                      ))}
                    </div>
                  )}
                </div>
              </TabPanel>
              )}

              {tab === "catalogue" && (
              <TabPanel idPrefix="role-admin" id="catalogue">
                <PermissionCatalogueView permissions={permissions} />
              </TabPanel>
              )}
            </Section>

            {copyingTemplate && (
              <CopyTemplateDialog
                organizationId={trust.id}
                template={copyingTemplate}
                defaultScope={isSchoolWorkspace ? "SCHOOL" : (copyingTemplate.scope_type as ScopeType)}
                fixedSchoolId={isSchoolWorkspace ? schoolScopeId : undefined}
                onClose={() => setCopyingTemplate(null)}
                onDone={(created) => {
                  setCopyingTemplate(null);
                  setNotice(`Created custom role “${created.display_name}” from template ${copyingTemplate.template_code}.`);
                  router.push(`${base}/${created.id}`);
                }}
              />
            )}
          </div>
        );
      }}
    </ResourceView>
  );
}

function PermissionCatalogueView({ permissions }: { permissions: Permission[] }) {
  const [search, setSearch] = useState("");
  const [scopeFilter, setScopeFilter] = useState<"ALL" | "SCHOOL" | "TRUST">("ALL");
  const [classFilter, setClassFilter] = useState<"ALL" | "GOVERNANCE" | "APPROVAL">("ALL");

  const filtered = useMemo(() => {
    const q = search.trim().toLowerCase();
    return permissions.filter((p) => {
      if (scopeFilter === "SCHOOL" && !p.school_applicable) return false;
      if (scopeFilter === "TRUST" && p.school_applicable) return false;
      if (classFilter === "GOVERNANCE" && !PROTECTED_GOVERNANCE_PERMISSIONS.has(p.code)) return false;
      if (classFilter === "APPROVAL" && !GOVERNED_APPROVAL_PERMISSIONS.has(p.code)) return false;
      if (!q) return true;
      return (
        p.code.toLowerCase().includes(q) ||
        p.description.toLowerCase().includes(q) ||
        areaLabel(p.resource).toLowerCase().includes(q)
      );
    });
  }, [permissions, search, scopeFilter, classFilter]);

  return (
    <div className="space-y-4">
      <div className="grid gap-3 sm:grid-cols-3">
        <FormField label="Search permissions">
          {(props) => (
            <Input
              {...props}
              type="search"
              placeholder="Search code, description, or area"
              value={search}
              onChange={(e) => setSearch(e.target.value)}
            />
          )}
        </FormField>
        <FormField label="Applicability">
          {(props) => (
            <Select
              {...props}
              value={scopeFilter}
              onChange={(e) => setScopeFilter(e.target.value as "ALL" | "SCHOOL" | "TRUST")}
            >
              <option value="ALL">All ({permissions.length})</option>
              <option value="SCHOOL">School-applicable</option>
              <option value="TRUST">Trust-only</option>
            </Select>
          )}
        </FormField>
        <FormField label="Classification">
          {(props) => (
            <Select
              {...props}
              value={classFilter}
              onChange={(e) => setClassFilter(e.target.value as "ALL" | "GOVERNANCE" | "APPROVAL")}
            >
              <option value="ALL">All classifications</option>
              <option value="GOVERNANCE">Protected governance</option>
              <option value="APPROVAL">Governed approvals</option>
            </Select>
          )}
        </FormField>
      </div>
      <p className="text-xs text-secondary" role="status">
        Showing {filtered.length} of {permissions.length} product permissions.
      </p>
      {filtered.length === 0 ? (
        <EmptyState title="No matching permissions" />
      ) : (
        <div className="grid gap-4 sm:grid-cols-2">
          {byArea(filtered).map(([area, items]) => (
            <Card key={area}>
              <h3 className="text-xs font-semibold uppercase tracking-wide text-secondary">
                {area} ({items.length})
              </h3>
              <ul className="mt-2 space-y-2 text-sm text-primary">
                {items.map((permission) => (
                  <li key={permission.code}>
                    <div className="flex flex-wrap items-center gap-1.5">
                      <span>{permission.description}</span>
                      {!permission.school_applicable && <Badge tone="grey">Trust only</Badge>}
                      {PROTECTED_GOVERNANCE_PERMISSIONS.has(permission.code) && (
                        <Badge tone="blue">Protected governance</Badge>
                      )}
                      {GOVERNED_APPROVAL_PERMISSIONS.has(permission.code) && (
                        <Badge tone="amber">Governed approval</Badge>
                      )}
                    </div>
                    <span className="block text-xs text-secondary">{permission.code}</span>
                  </li>
                ))}
              </ul>
            </Card>
          ))}
        </div>
      )}
    </div>
  );
}

function CopyTemplateDialog({
  organizationId,
  template,
  defaultScope,
  fixedSchoolId,
  onDone,
  onClose,
}: {
  organizationId: number;
  template: RoleTemplate;
  defaultScope: ScopeType;
  fixedSchoolId?: number;
  onDone: (role: Role) => void;
  onClose: () => void;
}) {
  const [name, setName] = useState(`${template.display_name} Copy`);
  const [code, setCode] = useState<string | null>(null);
  const [description, setDescription] = useState(template.description);
  const [scope, setScope] = useState<ScopeType>(fixedSchoolId ? "SCHOOL" : defaultScope);
  const [errors, setErrors] = useState<{ name?: string; code?: string }>({});
  const { pending, failure, run } = useAction();
  const roleCode = code ?? codeFrom(name);

  async function submit() {
    const problems = {
      name: name.trim() ? undefined : "Name the custom role.",
      code: roleCode.trim() ? undefined : "Enter a role code.",
    };
    setErrors(problems);
    if (problems.name || problems.code) return;

    const result = await run(() =>
      copyRoleFromTemplate(organizationId, template.template_code, {
        role_code: roleCode.trim(),
        display_name: name.trim(),
        description: description.trim() || null,
        scope_type: fixedSchoolId ? "SCHOOL" : scope,
        school_id: fixedSchoolId ?? null,
      }),
    );
    if (result?.ok) onDone(result.data);
  }

  return (
    <FormDialog
      title={`Copy template: ${template.display_name}`}
      submitLabel="Create custom role"
      pending={pending}
      onSubmit={() => void submit()}
      onClose={onClose}
    >
      <p className="text-sm text-secondary">
        Creates a customizable institutional role from immutable product template{" "}
        <strong>{template.template_code}</strong> (v{template.version}). Source provenance is
        preserved automatically.
      </p>
      <FormField label="Custom role name" error={errors.name}>
        {(props) => (
          <Input
            {...props}
            maxLength={120}
            value={name}
            onChange={(e) => setName(e.target.value)}
          />
        )}
      </FormField>
      <FormField label="Role code" error={errors.code} hint="Cannot be changed later.">
        {(props) => (
          <Input
            {...props}
            maxLength={64}
            value={roleCode}
            onChange={(e) => setCode(e.target.value)}
          />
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
            <Select
              {...props}
              value={scope}
              onChange={(e) => setScope(e.target.value as ScopeType)}
            >
              <option value="TENANT">Trust-wide</option>
              <option value="SCHOOL">School-scoped</option>
            </Select>
          )}
        </FormField>
      )}
      <ActionError
        failure={failure}
        forbidden="You cannot copy this template with the requested scope or permissions."
      />
    </FormDialog>
  );
}

function CopyRoleDialog({
  role,
  fixedSchoolId,
  onDone,
  onClose,
}: {
  role: Role;
  fixedSchoolId?: number;
  onDone: (created: Role) => void;
  onClose: () => void;
}) {
  const [name, setName] = useState(`${role.display_name} Copy`);
  const [code, setCode] = useState<string | null>(null);
  const [description, setDescription] = useState(role.description ?? "");
  const [scope, setScope] = useState<ScopeType>(
    fixedSchoolId ? "SCHOOL" : (role.scope_type ?? "TENANT"),
  );
  const [errors, setErrors] = useState<{ name?: string; code?: string }>({});
  const { pending, failure, run } = useAction();
  const roleCode = code ?? codeFrom(name);

  async function submit() {
    const problems = {
      name: name.trim() ? undefined : "Name the copied role.",
      code: roleCode.trim() ? undefined : "Enter a role code.",
    };
    setErrors(problems);
    if (problems.name || problems.code) return;

    const result = await run(() =>
      copyExistingRole(role.organization_id, role.id, {
        role_code: roleCode.trim(),
        display_name: name.trim(),
        description: description.trim() || null,
        scope_type: fixedSchoolId ? "SCHOOL" : scope,
        school_id: fixedSchoolId ?? null,
      }),
    );
    if (result?.ok) onDone(result.data);
  }

  return (
    <FormDialog
      title={`Copy role: ${role.display_name}`}
      submitLabel="Copy role"
      pending={pending}
      onSubmit={() => void submit()}
      onClose={onClose}
    >
      <p className="text-sm text-secondary">
        Creates a new custom role copied from <strong>{role.role_code}</strong>. Source-role
        provenance is retained.
      </p>
      <FormField label="New role name" error={errors.name}>
        {(props) => (
          <Input
            {...props}
            maxLength={120}
            value={name}
            onChange={(e) => setName(e.target.value)}
          />
        )}
      </FormField>
      <FormField label="Role code" error={errors.code} hint="Cannot be changed later.">
        {(props) => (
          <Input
            {...props}
            maxLength={64}
            value={roleCode}
            onChange={(e) => setCode(e.target.value)}
          />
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
            <Select
              {...props}
              value={scope}
              onChange={(e) => setScope(e.target.value as ScopeType)}
            >
              <option value="TENANT">Trust-wide</option>
              <option value="SCHOOL">School-scoped</option>
            </Select>
          )}
        </FormField>
      )}
      <ActionError
        failure={failure}
        forbidden="You cannot copy this role into the selected scope."
      />
    </FormDialog>
  );
}

function PermissionPicker({
  organizationId,
  schoolId,
  permissions,
  selected,
  onChange,
  disabled,
}: {
  organizationId: number;
  schoolId?: number;
  permissions: Permission[];
  selected: Set<string>;
  onChange: (selected: Set<string>) => void;
  disabled?: boolean;
}) {
  const { can } = useAccess(organizationId);
  const [search, setSearch] = useState("");
  const [filter, setFilter] = useState<"ALL" | "SELECTED" | "GOVERNANCE" | "APPROVAL">("ALL");

  const visible = useMemo(() => {
    const q = search.trim().toLowerCase();
    return permissions.filter((p) => {
      if (filter === "SELECTED" && !selected.has(p.code)) return false;
      if (filter === "GOVERNANCE" && !PROTECTED_GOVERNANCE_PERMISSIONS.has(p.code)) return false;
      if (filter === "APPROVAL" && !GOVERNED_APPROVAL_PERMISSIONS.has(p.code)) return false;
      if (!q) return true;
      return (
        p.code.toLowerCase().includes(q) ||
        p.description.toLowerCase().includes(q) ||
        areaLabel(p.resource).toLowerCase().includes(q)
      );
    });
  }, [permissions, search, filter, selected]);

  return (
    <fieldset disabled={disabled} className="space-y-3">
      <legend className="text-sm font-medium text-primary">
        Permissions ({selected.size} selected)
      </legend>
      <p className="text-xs text-secondary">
        You can only grant or revoke permissions you hold yourself. Hidden or filtered permissions
        keep their current selection.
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
            />
          )}
        </FormField>
        <FormField label="Filter">
          {(props) => (
            <Select
              {...props}
              value={filter}
              onChange={(e) =>
                setFilter(e.target.value as "ALL" | "SELECTED" | "GOVERNANCE" | "APPROVAL")
              }
            >
              <option value="ALL">All permissions ({permissions.length})</option>
              <option value="SELECTED">Selected only ({selected.size})</option>
              <option value="GOVERNANCE">Protected governance</option>
              <option value="APPROVAL">Governed approvals</option>
            </Select>
          )}
        </FormField>
      </div>
      {visible.length === 0 ? (
        <EmptyState title="No permissions match this filter" />
      ) : (
        <div className="mt-2 grid gap-3 sm:grid-cols-2">
          {byArea(visible).map(([area, items]) => (
            <FieldGroup key={area} legend={area}>
              {items.map((permission) => {
                const allowed = can(permission.code, schoolId);
                const tags: string[] = [];
                if (!permission.school_applicable) tags.push("Whole Trust only");
                if (PROTECTED_GOVERNANCE_PERMISSIONS.has(permission.code))
                  tags.push("Protected governance");
                if (GOVERNED_APPROVAL_PERMISSIONS.has(permission.code))
                  tags.push("Governed approval");
                const hint = !allowed
                  ? `You don’t hold ${permission.code}, so you can’t change it`
                  : [permission.code, ...tags].join(" · ");
                return (
                  <Checkbox
                    key={permission.code}
                    hint={hint}
                    disabled={!allowed}
                    checked={selected.has(permission.code)}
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
          ))}
        </div>
      )}
    </fieldset>
  );
}

export function NewRole() {
  const { trust } = useTrust();
  const { isSchoolWorkspace, schoolId } = useSchoolScope(trust.id);
  const router = useRouter();
  const permissions = useResource(
    () => listPermissions(trust.id, schoolId),
    `permissions-${trust.id}-${schoolId ?? "all"}`,
  );
  const [name, setName] = useState("");
  const [code, setCode] = useState<string | null>(null);
  const [description, setDescription] = useState("");
  const [scope, setScope] = useState<ScopeType>(isSchoolWorkspace ? "SCHOOL" : "TENANT");
  const [selected, setSelected] = useState(new Set<string>());
  const [errors, setErrors] = useState<{ name?: string; code?: string; permissions?: string }>({});
  const { pending, failure, run } = useAction();
  const base = `/trusts/${trust.id}/roles`;
  const roleCode = code ?? codeFrom(name);

  async function submit(event: FormEvent) {
    event.preventDefault();
    const problems = {
      name: name.trim() ? undefined : "Name the role.",
      code: roleCode.trim() ? undefined : "Enter a short code.",
      permissions: selected.size ? undefined : "Choose at least one permission.",
    };
    setErrors(problems);
    if (Object.values(problems).some(Boolean)) return;
    const effectiveScope: ScopeType = isSchoolWorkspace ? "SCHOOL" : scope;
    const result = await run(() =>
      createRole(trust.id, {
        role_code: roleCode.trim(),
        display_name: name.trim(),
        description: description.trim() || null,
        scope_type: effectiveScope,
        school_id: effectiveScope === "SCHOOL" ? (schoolId ?? null) : null,
        permissions: [...selected].sort(),
      }),
    );
    if (result?.ok) router.push(`${base}/${result.data.id}`);
  }

  return (
    <Section title="New role">
      <ResourceView resource={permissions.resource} onRetry={permissions.retry}>
        {(catalogue) => (
          <Card>
            <form onSubmit={submit} noValidate className="space-y-4">
              <div className="grid gap-4 sm:grid-cols-2">
                <FormField
                  label="Role name"
                  error={errors.name}
                  hint="For example, Admission Officer."
                >
                  {(props) => (
                    <Input
                      {...props}
                      maxLength={120}
                      value={name}
                      onChange={(event) => setName(event.target.value)}
                    />
                  )}
                </FormField>
                <FormField label="Role code" error={errors.code} hint="Cannot be changed later.">
                  {(props) => (
                    <Input
                      {...props}
                      maxLength={64}
                      value={roleCode}
                      onChange={(event) => setCode(event.target.value)}
                    />
                  )}
                </FormField>
              </div>
              <div className="grid gap-4 sm:grid-cols-2">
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
                {!isSchoolWorkspace && (
                  <FormField label="Scope">
                    {(props) => (
                      <Select
                        {...props}
                        value={scope}
                        onChange={(e) => setScope(e.target.value as ScopeType)}
                      >
                        <option value="TENANT">Trust-wide</option>
                        <option value="SCHOOL">School-owned</option>
                      </Select>
                    )}
                  </FormField>
                )}
              </div>
              <PermissionPicker
                organizationId={trust.id}
                schoolId={schoolId}
                permissions={catalogue}
                selected={selected}
                onChange={setSelected}
              />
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
                  {pending ? "Creating…" : "Create role"}
                </Button>
                <Link href={base} className={buttonClass()}>
                  Cancel
                </Link>
              </div>
            </form>
          </Card>
        )}
      </ResourceView>
    </Section>
  );
}

export function RoleDetail() {
  const { trust } = useTrust();
  const { roleId } = useParams<{ roleId: string }>();
  const id = Number(roleId);
  const { isSchoolWorkspace, schoolId } = useSchoolScope(trust.id);
  const data = useResource(async () => {
    const [role, permissions] = await Promise.all([
      getRole(trust.id, id, schoolId),
      listPermissions(trust.id, schoolId),
    ]);
    if (!role.ok) return role;
    if (!permissions.ok) return permissions;
    return { ok: true, data: { role: role.data, permissions: permissions.data } };
  }, `role-${trust.id}-${roleId}-${schoolId}`);
  const [message, setMessage] = useState("");

  return (
    <div className="space-y-4">
      <BackLink href={`/trusts/${trust.id}/roles`}>All roles</BackLink>
      {message && <Notice tone="success">{message}</Notice>}
      <ResourceView resource={data.resource} onRetry={data.retry}>
        {({ role, permissions }) => (
          <RoleEditor
            key={role.row_version}
            role={role}
            permissions={permissions}
            isSchoolWorkspace={isSchoolWorkspace}
            schoolId={schoolId}
            reload={data.reload}
            onSaved={setMessage}
          />
        )}
      </ResourceView>
    </div>
  );
}

function ImpactSummary({ preview }: { preview: RoleImpactPreview }) {
  return (
    <Card>
      <div className="space-y-3">
        <div className="flex flex-wrap items-center justify-between gap-2">
          <h3 className="text-sm font-semibold text-heading">
            Impact preview (not saved yet)
          </h3>
          <Badge tone={preview.can_apply ? "green" : "red"}>
            {preview.can_apply ? "Can apply" : "Blocked by policy"}
          </Badge>
        </div>
        <p className="text-xs text-secondary">
          Affects <strong>{preview.affected_assignment_count}</strong> active assignment(s)
          {preview.affected_school_ids.length > 0
            ? ` across school(s) ${preview.affected_school_ids.join(", ")}`
            : ""}
          {preview.has_tenant_assignments ? " · Includes Trust-wide assignments" : ""}
          {preview.has_governing_principal_assignment
            ? " · Includes governing Principal assignment"
            : ""}
        </p>
        {preview.added_permissions.length > 0 && (
          <div className="text-xs">
            <strong className="text-primary">
              Adding ({preview.added_permissions.length}):
            </strong>{" "}
            {preview.added_permissions.join(", ")}
          </div>
        )}
        {preview.removed_permissions.length > 0 && (
          <div className="text-xs">
            <strong className="text-primary">
              Removing ({preview.removed_permissions.length}):
            </strong>{" "}
            {preview.removed_permissions.join(", ")}
          </div>
        )}
        {preview.prohibited_or_protected_issues.length > 0 && (
          <Notice tone="warning">
            <ul className="list-disc pl-4 text-xs">
              {preview.prohibited_or_protected_issues.map((issue) => (
                <li key={issue}>{issue}</li>
              ))}
            </ul>
          </Notice>
        )}
      </div>
    </Card>
  );
}

function RoleEditor({
  role,
  permissions,
  isSchoolWorkspace,
  schoolId,
  reload,
  onSaved,
}: {
  role: Role;
  permissions: Permission[];
  isSchoolWorkspace: boolean;
  schoolId?: number;
  reload: () => Promise<void>;
  onSaved: (message: string) => void;
}) {
  const router = useRouter();
  const [name, setName] = useState(role.display_name);
  const [description, setDescription] = useState(role.description ?? "");
  const [selected, setSelected] = useState(() => new Set(role.permissions));
  const [nameError, setNameError] = useState<string>();
  const [toggling, setToggling] = useState(false);
  const [copying, setCopying] = useState(false);
  const [preview, setPreview] = useState<RoleImpactPreview | null>(null);
  const [previewError, setPreviewError] = useState<string | null>(null);
  const [previewing, setPreviewing] = useState(false);
  const { pending, failure, run } = useAction();
  const inactive = role.status === "INACTIVE";
  const { can, holds } = useAccess(role.organization_id);

  // School-scoped admins can edit only School-owned roles in their own school.
  const canEditInScope = !isSchoolWorkspace || (role.scope_type === "SCHOOL" && role.school_id === schoolId);
  const canManage = canEditInScope && can("role.manage", schoolId);
  const canCopy = !role.is_system_role && can("role.manage", schoolId);

  const permissionsChanged =
    [...selected].sort().join() !== [...role.permissions].sort().join();

  function updateSelected(next: Set<string>) {
    setSelected(next);
    // Invalidate any previous impact preview whenever the proposed configuration changes.
    setPreview(null);
    setPreviewError(null);
  }

  async function runPreview() {
    setPreviewError(null);
    setPreviewing(true);
    const res = await previewRoleImpact(role.organization_id, role.id, {
      permissions: [...selected].sort(),
      status: role.status,
      school_id: schoolId ?? null,
    });
    setPreviewing(false);
    if (!res.ok) {
      setPreviewError(res.message);
      setPreview(null);
      return;
    }
    setPreview(res.data);
  }

  async function submit(event: FormEvent) {
    event.preventDefault();
    onSaved("");
    setNameError(name.trim() ? undefined : "Name the role.");
    if (!name.trim()) return;

    const permissionList = [...selected].sort();
    const changes = {
      ...(name.trim() !== role.display_name && { display_name: name.trim() }),
      ...((description.trim() || null) !== (role.description ?? null) && {
        description: description.trim() || null,
      }),
      ...(permissionsChanged && { permissions: permissionList }),
    };
    if (!Object.keys(changes).length) return onSaved("There was nothing to save.");

    // Require an up-to-date impact preview before applying permission changes.
    if (permissionsChanged && !preview) {
      await runPreview();
      return;
    }
    if (preview && !preview.can_apply) return;

    const result = await run(() =>
      updateRole(role.organization_id, role.id, {
        expected_row_version: role.row_version,
        ...changes,
      }),
    );
    if (result?.ok) {
      setPreview(null);
      onSaved("Role saved.");
      await reload();
    }
  }

  if (role.is_system_role || !canManage) {
    return (
      <Section
        title={role.display_name}
        actions={
          <>
            <RoleScopeBadge role={role} />
            <StatusBadge status={role.status} />
            {canCopy && (
              <Button variant="secondary" onClick={() => setCopying(true)}>
                Copy role
              </Button>
            )}
          </>
        }
      >
        {role.is_system_role ? (
          <Notice>
            This role is built in and cannot be edited or assigned here. Manage who holds it under{" "}
            <Link
              href={`/trusts/${role.organization_id}/administrators`}
              className="font-medium underline"
            >
              Super Admins
            </Link>
            .
          </Notice>
        ) : (
          <Notice>You can view this role but not change it.</Notice>
        )}
        <ProvenanceLine role={role} />
        {role.description && <p className="text-sm text-secondary">{role.description}</p>}
        <Card>
          <ul className="grid gap-1 text-sm sm:grid-cols-2">
            {permissions
              .filter((permission) => role.permissions.includes(permission.code))
              .map((permission) => (
                <li key={permission.code}>
                  <span>{permission.description}</span>
                  <span className="block text-xs text-secondary">{permission.code}</span>
                </li>
              ))}
          </ul>
        </Card>
        {copying && (
          <CopyRoleDialog
            role={role}
            fixedSchoolId={isSchoolWorkspace ? schoolId : undefined}
            onClose={() => setCopying(false)}
            onDone={(created) => {
              setCopying(false);
              router.push(`/trusts/${role.organization_id}/roles/${created.id}`);
            }}
          />
        )}
      </Section>
    );
  }

  return (
    <Section
      title={role.display_name}
      description={`Code ${role.role_code}. Changes apply at once to everyone holding this role.`}
      actions={
        <>
          <RoleScopeBadge role={role} />
          <StatusBadge status={role.status} />
          <Button variant="secondary" onClick={() => setCopying(true)}>
            Copy role
          </Button>
          {holds(role.permissions, schoolId) && (
            <Button variant={inactive ? "secondary" : "subtle"} onClick={() => setToggling(true)}>
              {inactive ? "Reactivate role" : "Deactivate role"}
            </Button>
          )}
        </>
      }
    >
      <ProvenanceLine role={role} />
      {typeof role.active_assignment_count === "number" && (
        <p className="text-xs text-secondary">
          Currently assigned to {role.active_assignment_count} active assignment(s).
        </p>
      )}
      <Card>
        <form onSubmit={submit} noValidate className="space-y-4">
          <FormField label="Role name" error={nameError}>
            {(props) => (
              <Input
                {...props}
                maxLength={120}
                value={name}
                onChange={(event) => setName(event.target.value)}
              />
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
          <PermissionPicker
            organizationId={role.organization_id}
            schoolId={schoolId}
            permissions={permissions}
            selected={selected}
            onChange={updateSelected}
          />
          {previewError && <Notice tone="warning">{previewError}</Notice>}
          {preview && <ImpactSummary preview={preview} />}
          <ActionError
            failure={failure}
            forbidden="You can’t make this change. You cannot widen a role you hold yourself, or give or take permissions you do not hold."
            onReload={() => void reload()}
          />
          <div className="flex flex-wrap gap-2">
            {permissionsChanged && (
              <Button
                type="button"
                variant="secondary"
                disabled={previewing || pending}
                onClick={() => void runPreview()}
              >
                {previewing ? "Previewing…" : "Preview impact"}
              </Button>
            )}
            <Button
              type="submit"
              variant="primary"
              disabled={pending || (!!preview && !preview.can_apply)}
            >
              {pending ? "Saving…" : "Save role"}
            </Button>
            {preview && (
              <Button type="button" variant="subtle" onClick={() => setPreview(null)}>
                Cancel preview
              </Button>
            )}
          </div>
        </form>
      </Card>
      {copying && (
        <CopyRoleDialog
          role={role}
          fixedSchoolId={isSchoolWorkspace ? schoolId : undefined}
          onClose={() => setCopying(false)}
          onDone={(created) => {
            setCopying(false);
            router.push(`/trusts/${role.organization_id}/roles/${created.id}`);
          }}
        />
      )}
      {toggling && (
        <ConfirmDialog
          title={inactive ? "Reactivate role?" : "Deactivate role?"}
          confirmLabel={inactive ? "Reactivate" : "Deactivate"}
          danger={!inactive}
          forbidden="You don’t have permission to change this role’s status."
          action={() =>
            updateRole(role.organization_id, role.id, {
              expected_row_version: role.row_version,
              status: inactive ? "ACTIVE" : "INACTIVE",
            })
          }
          onClose={() => setToggling(false)}
          onConflict={() => void reload()}
          onDone={() => {
            setToggling(false);
            onSaved(inactive ? "Role reactivated." : "Role deactivated.");
            void reload();
          }}
        >
          <p>
            {inactive
              ? "People who still hold this role get its permissions again."
              : "Everyone holding this role loses its permissions until it is reactivated."}
          </p>
        </ConfirmDialog>
      )}
    </Section>
  );
}
