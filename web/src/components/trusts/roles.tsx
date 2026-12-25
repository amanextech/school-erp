"use client";

import Link from "next/link";
import { useParams, useRouter } from "next/navigation";
import { useState, type FormEvent } from "react";

import { ActionError, ConfirmDialog, ResourceView, useAction } from "@/components/api-states";
import {
  BackLink,
  Badge,
  Button,
  Card,
  DataTable,
  Disclosure,
  EmptyState,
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
  getRole,
  listRoles,
  pageSchools,
  updateRole,
  type Permission,
  type Role,
} from "@/lib/api/organizations";
import {
  listRoleTemplates,
  previewRoleImpact,
  type RoleImpactPreview,
  type RoleTemplate,
  type SodRule,
} from "@/lib/api/rbac";
import { useAccess } from "@/lib/session";
import { useResource } from "@/lib/use-resource";

import { RoleComposer, loadRoleReference } from "./role-composer";
import { RoleHistory, RoleHolders, loadHolders, scopeName, type Holder } from "./role-insights";
import {
  PermissionCatalogueView,
  PermissionChanges,
  PermissionGroups,
  PermissionPicker,
  SodNotes,
  type Modules,
} from "./role-permissions";
import { useSchoolScope, useTrust } from "./trust-shell";

const ProtectedBadge = () => <Badge tone="blue">Protected system role</Badge>;

function RoleScopeBadge({ role }: { role: Role }) {
  if (role.is_system_role) return <ProtectedBadge />;
  return (
    <>
      {role.scope_type === "SCHOOL" ? (
        <Badge tone="amber">School-owned</Badge>
      ) : (
        <Badge tone="grey">Trust-wide</Badge>
      )}{" "}
      <Badge tone="grey">Custom role</Badge>
    </>
  );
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

/** Which level of authority this screen is acting at (RBAC-004). */
function ScopeNotice({ schoolId, schoolName }: { schoolId?: number; schoolName?: string }) {
  const { trust } = useTrust();
  return (
    <Notice>
      <strong>
        {schoolId
          ? `School scope: ${schoolName ?? `School ${schoolId}`}`
          : `Trust scope: ${trust.display_name}`}
      </strong>
      .{" "}
      {schoolId
        ? "You manage this School’s own roles. Trust-wide roles are read-only here, and Trust and platform settings are controlled above the School."
        : "Changes to Trust-wide roles can affect every School. Platform roles and module entitlements are managed by the platform, not here."}
    </Notice>
  );
}

export function RoleList() {
  const { trust } = useTrust();
  const { can, canSomewhere } = useAccess(trust.id);
  const { isSchoolWorkspace, schoolId: schoolScopeId } = useSchoolScope(trust.id);
  const [tab, setTab] = useState<"roles" | "templates" | "catalogue">("roles");
  const [copying, setCopying] = useState<RoleTemplate | null>(null);
  const [search, setSearch] = useState("");
  const [status, setStatus] = useState("");
  const router = useRouter();

  const data = useResource(async () => {
    const [reference, roles, templates, schools] = await Promise.all([
      loadRoleReference(trust.id, schoolScopeId),
      listRoles(trust.id, schoolScopeId),
      listRoleTemplates(trust.id, { schoolId: schoolScopeId }),
      canSomewhere("school.view") ? pageSchools(trust.id, 100, 0) : null,
    ]);
    if (!roles.ok) return roles;
    if (!reference.ok) return reference;
    return {
      ok: true as const,
      data: {
        ...reference.data,
        roles: roles.data,
        templates: templates.ok ? templates.data.items : [],
        templatesError: templates.ok ? null : templates.message,
        schools: new Map(schools?.ok ? schools.data.items.map((s) => [s.id, s.display_name]) : []),
      },
    };
  }, `roles-${trust.id}-${schoolScopeId ?? "all"}`);

  const base = `/trusts/${trust.id}/roles`;
  const canCreate = can("role.manage", schoolScopeId);

  if (copying) {
    return (
      <RoleComposer
        organizationId={trust.id}
        source={{ kind: "template", template: copying }}
        fixedSchoolId={isSchoolWorkspace ? schoolScopeId : undefined}
        onCancel={() => setCopying(null)}
        onCreated={(created) => router.push(`${base}/${created.id}`)}
      />
    );
  }

  return (
    <ResourceView resource={data.resource} onRetry={data.retry}>
      {({ roles, permissions, modules, templates, templatesError, schools }) => {
        const query = search.trim().toLowerCase();
        const shown = roles.filter(
          (role) =>
            (!status || role.status === status) &&
            (!query ||
              [role.display_name, role.role_code, role.description ?? ""].some((v) =>
                v.toLowerCase().includes(query),
              )),
        );
        return (
          <div className="space-y-6">
            <ScopeNotice
              schoolId={schoolScopeId}
              schoolName={schoolScopeId ? schools.get(schoolScopeId) : undefined}
            />
            <Section
              title={schoolScopeId ? "School Roles & Templates" : "Roles & Templates"}
              description="A role is a named set of application permissions. It is separate from a person’s job title or designation: changing one never changes the other."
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
                    <EmptyState title="No roles yet">Create a role, or copy a template.</EmptyState>
                  ) : (
                    <div className="space-y-3">
                      <div className="grid gap-3 sm:grid-cols-2">
                        <FormField label="Search roles">
                          {(props) => (
                            <Input {...props} type="search" value={search} onChange={(e) => setSearch(e.target.value)} />
                          )}
                        </FormField>
                        <FormField label="Status">
                          {(props) => (
                            <Select {...props} value={status} onChange={(e) => setStatus(e.target.value)}>
                              <option value="">Any status</option>
                              <option value="ACTIVE">Active</option>
                              <option value="INACTIVE">Inactive</option>
                            </Select>
                          )}
                        </FormField>
                      </div>
                      {shown.length === 0 ? (
                        <EmptyState title="No matching roles">Clear the search or the status filter.</EmptyState>
                      ) : (
                        <DataTable
                          label="Roles"
                          rows={shown}
                          rowKey={(role) => role.id}
                          cardsBelow="xl"
                          columns={[
                            {
                              header: "Role",
                              cell: (role) => (
                                <>
                                  <Link href={`${base}/${role.id}`} className={linkClass}>
                                    {role.display_name}
                                  </Link>{" "}
                                  <RoleScopeBadge role={role} />
                                  <span className="block break-words text-xs text-secondary">
                                    {role.role_code}
                                  </span>
                                  {role.description && (
                                    <span className="block text-xs text-secondary">{role.description}</span>
                                  )}
                                  <ProvenanceLine role={role} />
                                </>
                              ),
                            },
                            {
                              header: "Scope",
                              cell: (role) =>
                                role.school_id ? scopeName(role.school_id, schools) : "Whole Trust",
                            },
                            { header: "Status", cell: (role) => <StatusBadge status={role.status} /> },
                            { header: "Permissions", cell: (role) => role.permissions.length, nowrap: true },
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
                    </div>
                  )}
                </TabPanel>
              )}

              {tab === "templates" && (
                <TabPanel idPrefix="role-admin" id="templates">
                  <div className="space-y-4">
                    <Notice tone="info">
                      Product role templates are immutable starting points. They are optional: your
                      institution does not have to create these positions. Copying one makes a role
                      of your own and leaves the template unchanged.
                    </Notice>
                    {templatesError && <Notice tone="warning">{templatesError}</Notice>}
                    {templates.length === 0 ? (
                      <EmptyState title="No role templates available" />
                    ) : (
                      <div className="grid gap-4">
                        {templates.map((template) => (
                          <Card key={template.template_code}>
                            <div className="flex flex-wrap items-start justify-between gap-3">
                              <div className="min-w-0 space-y-1">
                                <div className="flex flex-wrap items-center gap-2">
                                  <h3 className="text-base font-semibold text-heading">
                                    {template.display_name}
                                  </h3>
                                  <Badge tone="blue">Product template v{template.version}</Badge>
                                  <Badge tone={template.scope_type === "SCHOOL" ? "amber" : "grey"}>
                                    {template.scope_type === "SCHOOL" ? "School scope" : "Trust scope"}
                                  </Badge>
                                  <Badge tone="grey">Read-only</Badge>
                                </div>
                                <p className="break-words text-xs text-secondary">{template.template_code}</p>
                                <p className="text-sm text-secondary">{template.description}</p>
                              </div>
                              {canCreate && (
                                <Button variant="secondary" onClick={() => setCopying(template)}>
                                  Copy to custom role
                                </Button>
                              )}
                            </div>
                            <div className="mt-3">
                              <Disclosure summary={`Inspect permissions (${template.permissions.length})`}>
                                <TemplatePermissions
                                  codes={template.permissions}
                                  permissions={permissions}
                                  modules={modules}
                                />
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
                  <PermissionCatalogueView permissions={permissions} modules={modules} />
                </TabPanel>
              )}
            </Section>
          </div>
        );
      }}
    </ResourceView>
  );
}

/** A code the viewer's catalogue does not describe is still shown, never dropped. */
function TemplatePermissions({
  codes,
  permissions,
  modules,
}: {
  codes: string[];
  permissions: Permission[];
  modules: Modules;
}) {
  const known = permissions.filter((p) => codes.includes(p.code));
  const unknown = codes.filter((c) => !known.some((p) => p.code === c));
  return (
    <div className="space-y-2">
      {known.length > 0 && <PermissionGroups permissions={known} modules={modules} />}
      {unknown.length > 0 && <p className="break-words text-xs text-secondary">{unknown.join(", ")}</p>}
    </div>
  );
}

export function NewRole() {
  const { trust } = useTrust();
  const { isSchoolWorkspace, schoolId } = useSchoolScope(trust.id);
  const router = useRouter();
  const base = `/trusts/${trust.id}/roles`;
  return (
    <RoleComposer
      organizationId={trust.id}
      source={{ kind: "blank" }}
      fixedSchoolId={isSchoolWorkspace ? schoolId : undefined}
      onCancel={() => router.push(base)}
      onCreated={(created) => router.push(`${base}/${created.id}`)}
    />
  );
}

export function RoleDetail() {
  const { trust } = useTrust();
  const { roleId } = useParams<{ roleId: string }>();
  const id = Number(roleId);
  const { can, canSomewhere } = useAccess(trust.id);
  const { isSchoolWorkspace, schoolId } = useSchoolScope(trust.id);
  const router = useRouter();
  const [copying, setCopying] = useState<Role | null>(null);
  const [message, setMessage] = useState("");

  const data = useResource(async () => {
    const [role, reference, people, schools] = await Promise.all([
      getRole(trust.id, id, schoolId),
      loadRoleReference(trust.id, schoolId),
      loadHolders(trust.id, id, { schoolId, readMembers: can("membership.view", schoolId) }),
      canSomewhere("school.view") ? pageSchools(trust.id, 100, 0) : null,
    ]);
    if (!role.ok) return role;
    if (!reference.ok) return reference;
    return {
      ok: true as const,
      data: {
        role: role.data,
        ...reference.data,
        ...people,
        schools: new Map(schools?.ok ? schools.data.items.map((s) => [s.id, s.display_name]) : []),
      },
    };
  }, `role-${trust.id}-${roleId}-${schoolId}`);

  if (copying) {
    return (
      <RoleComposer
        organizationId={trust.id}
        source={{ kind: "role", role: copying }}
        fixedSchoolId={isSchoolWorkspace ? schoolId : undefined}
        onCancel={() => setCopying(null)}
        onCreated={(created) => {
          setCopying(null);
          router.push(`/trusts/${trust.id}/roles/${created.id}`);
        }}
      />
    );
  }

  return (
    <div className="space-y-4">
      <BackLink href={`/trusts/${trust.id}/roles`}>All roles</BackLink>
      {message && <Notice tone="success">{message}</Notice>}
      <ResourceView resource={data.resource} onRetry={data.retry}>
        {({ role, permissions, modules, sodRules, sodUnavailable, holders, members, schools }) => (
          <div className="space-y-6">
            <ScopeNotice schoolId={schoolId} schoolName={schoolId ? schools.get(schoolId) : undefined} />
            <RoleEditor
              key={role.row_version}
              role={role}
              permissions={permissions}
              modules={modules}
              sodRules={sodRules}
              sodUnavailable={sodUnavailable}
              holders={holders}
              schools={schools}
              isSchoolWorkspace={isSchoolWorkspace}
              schoolId={schoolId}
              reload={data.reload}
              onSaved={setMessage}
              onCopy={() => setCopying(role)}
            />
            <RoleHolders holders={holders} schools={schools} />
            {can("audit.view", schoolId) && (
              <RoleHistory
                version={role.row_version}
                organizationId={trust.id}
                roleId={role.id}
                schoolId={schoolId}
                members={members}
                permissions={permissions}
              />
            )}
          </div>
        )}
      </ResourceView>
    </div>
  );
}

/** Who a change reaches, as far as the viewer may read names. */
function AffectedPeople({ holders, total }: { holders: Holder[] | null; total?: number }) {
  if (holders === null) return null;
  const shown = holders.slice(0, 8);
  // The preview counts every assignment the change reaches; the list holds only what this person may read.
  const unseen = total === undefined ? 0 : total - holders.length;
  return (
    <div className="break-words text-xs">
      {holders.length > 0 && (
        <>
          <strong className="text-primary">People affected:</strong> {shown.map((h) => h.name).join(", ")}
          {holders.length > shown.length && ` and ${holders.length - shown.length} more`}
        </>
      )}
      {unseen > 0 && (
        <p>
          This list is not complete: {total} assignment(s) are affected, and {unseen} of them are outside what you
          can see.
        </p>
      )}
    </div>
  );
}

function ImpactSummary({
  preview,
  permissions,
  holders,
  schools,
}: {
  preview: RoleImpactPreview;
  permissions: Permission[];
  holders: Holder[] | null;
  schools: Map<number, string>;
}) {
  return (
    <div className="space-y-2">
      <p className="text-xs text-secondary">
        Affects <strong>{preview.affected_assignment_count}</strong> active assignment(s)
        {preview.affected_school_ids.length > 0
          ? ` in ${preview.affected_school_ids.map((id) => scopeName(id, schools)).join(", ")}`
          : ""}
        {preview.has_tenant_assignments ? " · Includes Trust-wide assignments" : ""}
        {preview.has_governing_principal_assignment ? " · Includes governing Principal assignment" : ""}
        {preview.scheduled_assignment_count > 0
          ? ` · ${preview.scheduled_assignment_count} not started yet`
          : ""}
      </p>
      <AffectedPeople holders={holders} total={preview.affected_assignment_count} />
      <PermissionChanges
        added={preview.added_permissions}
        removed={preview.removed_permissions}
        permissions={permissions}
      />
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
  );
}

function RoleEditor({
  role,
  permissions,
  modules,
  sodRules,
  sodUnavailable,
  holders,
  schools,
  isSchoolWorkspace,
  schoolId,
  reload,
  onSaved,
  onCopy,
}: {
  role: Role;
  permissions: Permission[];
  modules: Modules;
  sodRules: SodRule[];
  sodUnavailable: boolean;
  holders: Holder[] | null;
  schools: Map<number, string>;
  isSchoolWorkspace: boolean;
  schoolId?: number;
  reload: () => Promise<void>;
  onSaved: (message: string) => void;
  onCopy: () => void;
}) {
  const [name, setName] = useState(role.display_name);
  const [description, setDescription] = useState(role.description ?? "");
  const [selected, setSelected] = useState(() => new Set(role.permissions));
  const [nameError, setNameError] = useState<string>();
  const [toggling, setToggling] = useState(false);
  const [confirming, setConfirming] = useState(false);
  const [preview, setPreview] = useState<RoleImpactPreview | null>(null);
  const [previewError, setPreviewError] = useState<string | null>(null);
  const [previewing, setPreviewing] = useState(false);
  const { pending, failure, run } = useAction();
  const inactive = role.status === "INACTIVE";
  const { can, holds, membership } = useAccess(role.organization_id);
  const roleSchool = role.school_id ?? schoolId;

  // School-scoped admins can edit only School-owned roles in their own school.
  const canEditInScope = !isSchoolWorkspace || (role.scope_type === "SCHOOL" && role.school_id === schoolId);
  const canManage = canEditInScope && can("role.manage", roleSchool);
  const canCopy = !role.is_system_role && can("role.manage", schoolId);

  // Without the holder list, neither protection can be judged, so nothing is offered that depends on it.
  const holdersUnknown = holders === null;
  const ownRole = !!holders?.some((h) => h.membership_id === membership?.membership_id);
  const principalHeld = !!holders?.some((h) => h.is_governing_principal);
  const principalLocked = principalHeld && !can("school_principal.manage");

  const inScope = permissions.filter((p) => role.scope_type !== "SCHOOL" || p.school_applicable);
  const saved = new Set(role.permissions);
  const permissionsChanged = [...selected].sort().join() !== [...saved].sort().join();

  function lockReason(p: Permission) {
    if (holdersUnknown) return "Who holds this role could not be loaded, so permissions can’t be changed";
    if (!can(p.code, roleSchool)) return "You don’t hold this permission, so you can’t change it";
    if (saved.has(p.code)) {
      return principalLocked ? "Protected while the governing Principal holds this role" : null;
    }
    if (p.protected_governance) return "Protected: cannot be added to a custom role";
    if (p.access_administration && !can("access_admin.manage")) {
      return "Needs access administration authority";
    }
    return ownRole ? "You hold this role, so you can’t add to it" : null;
  }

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
      return null;
    }
    setPreview(res.data);
    return res.data;
  }

  const changes = () => ({
    ...(name.trim() !== role.display_name && { display_name: name.trim() }),
    ...((description.trim() || null) !== (role.description ?? null) && {
      description: description.trim() || null,
    }),
    ...(permissionsChanged && { permissions: [...selected].sort() }),
  });

  const save = () =>
    updateRole(role.organization_id, role.id, {
      expected_row_version: role.row_version,
      ...changes(),
    });

  async function submit(event: FormEvent) {
    event.preventDefault();
    onSaved("");
    setNameError(name.trim() ? undefined : "Name the role.");
    if (!name.trim() || previewing) return;
    if (!Object.keys(changes()).length) return onSaved("There was nothing to save.");

    // A permission change reaches other people: show who, then ask.
    if (permissionsChanged) {
      const current = preview ?? (await runPreview());
      if (current?.can_apply) setConfirming(true);
      return;
    }

    const result = await run(save);
    if (result?.ok) {
      onSaved("Role saved.");
      await reload();
    }
  }

  const copyButton = canCopy && (
    <Button variant="secondary" onClick={onCopy}>
      Copy role
    </Button>
  );

  const principalNotice = principalHeld && (
    <Notice tone="warning">
      <strong>Protected responsibility.</strong> The governing Principal of a School holds this role.
      Removing permissions or deactivating it needs Trust authority, and the appointment itself is
      managed separately.
    </Notice>
  );

  if (role.is_system_role || !canManage) {
    return (
      <Section
        title={role.display_name}
        actions={
          <>
            <RoleScopeBadge role={role} />
            <StatusBadge status={role.status} />
            {copyButton}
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
        {principalNotice}
        <ProvenanceLine role={role} />
        {role.description && <p className="text-sm text-secondary">{role.description}</p>}
        <TemplatePermissions codes={role.permissions} permissions={permissions} modules={modules} />
      </Section>
    );
  }

  const affected = typeof role.active_assignment_count === "number" ? role.active_assignment_count : null;

  return (
    <Section
      title={role.display_name}
      description={`Code ${role.role_code}. Changes apply at once to everyone holding this role.`}
      actions={
        <>
          <RoleScopeBadge role={role} />
          <StatusBadge status={role.status} />
          {copyButton}
          {!holdersUnknown && holds(role.permissions, roleSchool) && !(principalLocked && !inactive) && !(ownRole && inactive) && (
            <Button variant={inactive ? "secondary" : "subtle"} onClick={() => setToggling(true)}>
              {inactive ? "Reactivate role" : "Deactivate role"}
            </Button>
          )}
        </>
      }
    >
      <ProvenanceLine role={role} />
      {affected !== null && (
        <p className="text-xs text-secondary">Currently assigned to {affected} active assignment(s).</p>
      )}
      {principalNotice}
      {holdersUnknown && (
        <Notice tone="warning">
          Who holds this role could not be loaded. Permission and status changes are unavailable until it can.
        </Notice>
      )}
      {ownRole && (
        <Notice>You hold this role yourself, so you cannot add permissions to it.</Notice>
      )}
      <Card>
        <form onSubmit={submit} noValidate className="space-y-4">
          <FormField label="Role name" error={nameError}>
            {(props) => (
              <Input {...props} maxLength={120} value={name} onChange={(event) => setName(event.target.value)} />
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
            permissions={inScope}
            selected={selected}
            onChange={updateSelected}
            lockReason={lockReason}
            modules={modules}
          />
          <SodNotes rules={sodRules} selected={selected} permissions={permissions} unavailable={sodUnavailable} />
          {previewError && <Notice tone="warning">{previewError}</Notice>}
          {preview && (
            <Card>
              <div className="space-y-3">
                <div className="flex flex-wrap items-center justify-between gap-2">
                  <h3 className="text-sm font-semibold text-heading">Impact preview (not saved yet)</h3>
                  <Badge tone={preview.can_apply ? "green" : "red"}>
                    {preview.can_apply ? "Can apply" : "Blocked by policy"}
                  </Badge>
                </div>
                <ImpactSummary preview={preview} permissions={permissions} holders={holders} schools={schools} />
              </div>
            </Card>
          )}
          <ActionError
            failure={failure}
            forbidden="You can’t make this change. You cannot widen a role you hold yourself, or give or take permissions you do not hold."
            onReload={() => void reload()}
          />
          <div className="flex flex-wrap gap-2">
            {permissionsChanged && (
              <Button variant="secondary" disabled={previewing || pending} onClick={() => void runPreview()}>
                {previewing ? "Previewing…" : "Preview impact"}
              </Button>
            )}
            <Button
              type="submit"
              variant="primary"
              disabled={pending || previewing || (!!preview && !preview.can_apply)}
            >
              {pending ? "Saving…" : "Save role"}
            </Button>
            {preview && (
              <Button variant="subtle" onClick={() => setPreview(null)}>
                Cancel preview
              </Button>
            )}
          </div>
        </form>
      </Card>
      {confirming && preview && (
        <ConfirmDialog
          title="Apply permission changes?"
          confirmLabel="Apply changes"
          forbidden="You can’t make this change. You cannot widen a role you hold yourself, or give or take permissions you do not hold."
          action={save}
          onClose={() => setConfirming(false)}
          onConflict={() => void reload()}
          onDone={() => {
            setConfirming(false);
            onSaved("Role saved.");
            void reload();
          }}
        >
          <ImpactSummary preview={preview} permissions={permissions} holders={holders} schools={schools} />
        </ConfirmDialog>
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
          {affected !== null && <p>{affected} active assignment(s).</p>}
          <AffectedPeople holders={holders} />
        </ConfirmDialog>
      )}
    </Section>
  );
}
