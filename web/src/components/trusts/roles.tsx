"use client";

import Link from "next/link";
import { useParams, useRouter } from "next/navigation";
import { useState, type FormEvent } from "react";

import { ActionError, ConfirmDialog, ResourceView, useAction } from "@/components/api-states";
import { BackLink, Badge, Button, Card, Checkbox, DataTable, Disclosure, EmptyState, FieldError, FieldGroup, FormField, Input, Notice, Section, StatusBadge, buttonClass, linkClass } from "@/design-system";
import {
  createRole,
  getRole,
  listPermissions,
  updateRole,
  type Permission,
  type Role,
} from "@/lib/api/organizations";
import { useAccess } from "@/lib/session";
import { useResource } from "@/lib/use-resource";

import { loadRoleChoices } from "./staff";
import { useSchoolScope, useTrust } from "./trust-shell";

const AREAS: Record<string, string> = {
  organization: "Trust",
  school: "Schools",
  campus: "Campuses",
  campus_assignment: "School–campus links",
  membership: "Staff members",
  role: "Roles",
  support_grant: "Vendor support access",
  audit: "Audit history",
};

function byArea(permissions: Permission[]) {
  const groups = new Map<string, Permission[]>();
  for (const permission of permissions) {
    const area = AREAS[permission.resource] ?? permission.resource;
    groups.set(area, [...(groups.get(area) ?? []), permission]);
  }
  return [...groups];
}

const ProtectedBadge = () => <Badge tone="blue">Protected system role</Badge>;

export function RoleList() {
  const { trust } = useTrust();
  const { can } = useAccess(trust.id);
  const { schoolId: schoolScopeId } = useSchoolScope(trust.id);
  const data = useResource(
    () => loadRoleChoices(trust.id, schoolScopeId),
    `roles-${trust.id}-${schoolScopeId ?? "all"}`,
  );
  const base = `/trusts/${trust.id}/roles`;

  return (
    <ResourceView resource={data.resource} onRetry={data.retry}>
      {({ roles, permissions }) => (
        <div className="space-y-8">
          <Section
            title={schoolScopeId ? "School-applicable roles" : "Roles"}
            description={
              schoolScopeId
                ? "Approved non-system roles that can be assigned within your school (read-only)."
                : "A role is a named set of permissions that can be given to staff."
            }
            actions={
              can("role.manage") ? (
                <Link href={`${base}/new`} className={buttonClass("primary")}>
                  New role
                </Link>
              ) : undefined
            }
          >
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
                        <Link
                          href={`${base}/${role.id}`}
                          className={linkClass}
                        >
                          {role.display_name}
                        </Link>{" "}
                        {role.is_system_role && <ProtectedBadge />}
                        <span className="block text-xs text-secondary">{role.role_code}</span>
                      </>
                    ),
                  },
                  { header: "Status", cell: (role) => <StatusBadge status={role.status} /> },
                  { header: "Granted permissions", cell: (role) => role.permissions.length },
                ]}
              />
            )}
          </Section>
          <Disclosure summary={`Available permission catalogue (${permissions.length})`}>
            <p className="mb-2 text-sm text-secondary">Open a role to see the permissions granted to it.</p>
            <div className="grid gap-4 sm:grid-cols-2">
              {byArea(permissions).map(([area, items]) => (
                <div key={area}>
                  <h3 className="text-xs font-semibold uppercase tracking-wide text-secondary">
                    {area}
                  </h3>
                  <ul className="mt-1 space-y-1 text-sm text-primary">
                    {items.map((permission) => (
                      <li key={permission.code}>
                        {permission.description}
                        {!permission.school_applicable && (
                          <span className="text-xs text-secondary"> · whole Trust only</span>
                        )}
                      </li>
                    ))}
                  </ul>
                </div>
              ))}
            </div>
          </Disclosure>
        </div>
      )}
    </ResourceView>
  );
}

const codeFrom = (name: string) => name.trim().replace(/\s+/g, "_").toUpperCase().slice(0, 64);

function PermissionPicker({
  organizationId,
  permissions,
  selected,
  onChange,
  disabled,
}: {
  organizationId: number;
  permissions: Permission[];
  selected: Set<string>;
  onChange: (selected: Set<string>) => void;
  disabled?: boolean;
}) {
  const { can } = useAccess(organizationId);
  return (
    <fieldset disabled={disabled}>
      <legend className="text-sm font-medium text-primary">
        Permissions ({selected.size} selected)
      </legend>
      <p className="text-xs text-secondary">You can only give permissions you hold yourself.</p>
      <div className="mt-2 grid gap-3 sm:grid-cols-2">
        {byArea(permissions).map(([area, items]) => (
          <FieldGroup key={area} legend={area}>
            {items.map((permission) => (
              <Checkbox
                  key={permission.code}
                  hint={
                    !can(permission.code)
                      ? "You don’t hold this, so you can’t change it"
                      : permission.school_applicable
                        ? undefined
                        : "Whole Trust only"
                  }
                  disabled={!can(permission.code)}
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
            ))}
          </FieldGroup>
        ))}
      </div>
    </fieldset>
  );
}

export function NewRole() {
  const { trust } = useTrust();
  const router = useRouter();
  const permissions = useResource(() => listPermissions(trust.id), `permissions-${trust.id}`);
  const [name, setName] = useState("");
  const [code, setCode] = useState<string | null>(null);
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
    const result = await run(() =>
      createRole(trust.id, {
        role_code: roleCode.trim(),
        display_name: name.trim(),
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
                <FormField label="Role name" error={errors.name} hint="For example, Admission Officer.">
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
              <PermissionPicker
                organizationId={trust.id}
                permissions={catalogue}
                selected={selected} onChange={setSelected} />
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
            // A new version from the server resets the form to it.
            key={role.row_version}
            role={role}
            permissions={permissions}
            readOnly={isSchoolWorkspace}
            reload={data.reload}
            onSaved={setMessage}
          />
        )}
      </ResourceView>
    </div>
  );
}

function RoleEditor({
  role,
  permissions,
  readOnly,
  reload,
  onSaved,
}: {
  role: Role;
  permissions: Permission[];
  readOnly: boolean;
  reload: () => Promise<void>;
  onSaved: (message: string) => void;
}) {
  const [name, setName] = useState(role.display_name);
  const [selected, setSelected] = useState(() => new Set(role.permissions));
  const [nameError, setNameError] = useState<string>();
  const [toggling, setToggling] = useState(false);
  const { pending, failure, run } = useAction();
  const inactive = role.status === "INACTIVE";
  const { can, holds } = useAccess(role.organization_id);
  const canManage = !readOnly && can("role.manage");

  async function submit(event: FormEvent) {
    event.preventDefault();
    onSaved("");
    setNameError(name.trim() ? undefined : "Name the role.");
    if (!name.trim()) return;

    const permissionList = [...selected].sort();
    const changes = {
      ...(name.trim() !== role.display_name && { display_name: name.trim() }),
      ...(permissionList.join() !== [...role.permissions].sort().join() && {
        permissions: permissionList,
      }),
    };
    if (!Object.keys(changes).length) return onSaved("There was nothing to save.");

    const result = await run(() =>
      updateRole(role.organization_id, role.id, {
        expected_row_version: role.row_version,
        ...changes,
      }),
    );
    if (result?.ok) {
      onSaved("Role saved.");
      await reload();
    }
  }

  if (role.is_system_role || !canManage) {
    return (
      <Section
        title={role.display_name}
        actions={role.is_system_role ? <ProtectedBadge /> : <StatusBadge status={role.status} />}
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
        <Card>
          <ul className="grid gap-1 text-sm sm:grid-cols-2">
            {permissions
              .filter((permission) => role.permissions.includes(permission.code))
              .map((permission) => (
                <li key={permission.code}>{permission.description}</li>
              ))}
          </ul>
        </Card>
      </Section>
    );
  }

  return (
    <Section
      title={role.display_name}
      description={`Code ${role.role_code}. Changes apply at once to everyone holding this role.`}
      actions={
        <>
          <StatusBadge status={role.status} />
          {/* Switching a role on or off changes permissions, so all must be held. */}
          {holds(role.permissions) && (
            <Button variant={inactive ? "secondary" : "subtle"} onClick={() => setToggling(true)}>
              {inactive ? "Reactivate role" : "Deactivate role"}
            </Button>
          )}
        </>
      }
    >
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
          <PermissionPicker
            organizationId={role.organization_id}
            permissions={permissions}
            selected={selected} onChange={setSelected} />
          <ActionError
            failure={failure}
            forbidden="You can’t make this change. You cannot widen a role you hold yourself, or give or take permissions you do not hold."
            // A two-part save can stop halfway, so reloading shows what was applied.
            onReload={() => void reload()}
          />
          <Button type="submit" variant="primary" disabled={pending}>
            {pending ? "Saving…" : "Save role"}
          </Button>
        </form>
      </Card>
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
