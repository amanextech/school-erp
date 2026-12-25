"use client";

import { useState } from "react";

import { ActionError, useAction } from "@/components/api-states";
import { FormDialog, FormField, Input, Notice, Select } from "@/design-system";
import type { ApiResult } from "@/lib/api/client";
import {
  assignRole,
  getSchool,
  inviteMember,
  inviteSuperAdmin,
  pageSchools,
  type Invitation,
  type Member,
  type Permission,
  type Role,
  type RoleAssignment,
  type School,
  type ScopeType,
} from "@/lib/api/organizations";
import { useEntitlements } from "@/lib/entitlements";
import { institutionDayEnd, institutionDayStart, institutionZone } from "@/lib/institution-time";
import { daysFromNow, emailError } from "@/lib/format";
import { useCapabilities } from "@/lib/capabilities";
import { mobileError } from "@/lib/identifier";
import { useAccess } from "@/lib/session";
import { useResource } from "@/lib/use-resource";

/** Protected and inactive roles cannot be given through ordinary workflows. */
export const assignableRoles = (roles: Role[]) =>
  roles.filter((role) => !role.is_system_role && role.status === "ACTIVE");

/** A role with a Trust-wide permission cannot be held for a single school. */
export function canBeSchoolRole(role: Role, permissions: Permission[]) {
  const schoolWide = new Set(permissions.filter((p) => p.school_applicable).map((p) => p.code));
  return role.permissions.every((code) => schoolWide.has(code));
}

/**
 * Where the signed-in user may give this role: they need role.assign there and every
 * permission the role carries. The server checks this again.
 */
export function useGrantScopes(organizationId: number, permissions: Permission[], schoolId?: number) {
  const { can, holds, schoolsWith } = useAccess(organizationId);
  return (role: Role) => {
    const tenant = can("role.assign") && holds(role.permissions);
    const schoolRole = canBeSchoolRole(role, permissions);
    if (schoolId !== undefined) {
      const allowed = schoolRole && can("role.assign", schoolId) && holds(role.permissions, schoolId);
      return { tenant: false, school: allowed, schools: allowed ? [schoolId] : [] };
    }
    // With Trust-wide authority any school may be named; otherwise only these.
    const schools =
      schoolRole && !tenant
        ? schoolsWith("role.assign").filter((id) => holds(role.permissions, id))
        : [];
    return { tenant, school: schoolRole && (tenant || schools.length > 0), schools };
  };
}

type Scope = { type: ScopeType; schoolId: string };
type Allowed = { tenant: boolean; school: boolean; schools: number[] };

const NOWHERE: Allowed = { tenant: true, school: false, schools: [] };

const scopeType = (scope: Scope, allowed: Allowed): ScopeType =>
  !allowed.school ? "TENANT" : !allowed.tenant ? "SCHOOL" : scope.type;

function ScopeFields({
  organizationId,
  scope,
  onChange,
  allowed,
  error,
}: {
  organizationId: number;
  scope: Scope;
  onChange: (scope: Scope) => void;
  allowed: Allowed;
  error?: string;
}) {
  const type = scopeType(scope, allowed);
  const setSchool = (schoolId: string) => onChange({ ...scope, schoolId });
  const { canSomewhere } = useAccess(organizationId);
  const canListSchools = canSomewhere("school.view");
  const schoolsResource = useResource<School[]>(async () => {
    if (!allowed.school) return { ok: true, data: [] };
    if (canListSchools) {
      const res = await pageSchools(organizationId, 100, 0);
      if (!res.ok) return res;
      return { ok: true, data: res.data.items };
    }
    if (allowed.schools.length > 0) {
      const results = await Promise.all(allowed.schools.map((id) => getSchool(organizationId, id)));
      const loaded = results.filter((r): r is { ok: true; data: School } => r.ok).map((r) => r.data);
      if (loaded.length > 0) return { ok: true, data: loaded };
    }
    return { ok: true, data: [] };
  }, `scope-schools-${organizationId}-${allowed.school}-${canListSchools}-${allowed.schools.join(",")}`);

  const availableSchools = (
    schoolsResource.resource.state === "ready" ? schoolsResource.resource.data : []
  ).filter((s) => allowed.schools.length === 0 || allowed.schools.includes(s.id));

  return (
    <>
      <FormField
        label="Applies to"
        hint={
          !allowed.school
            ? "This role has Trust-wide permissions."
            : !allowed.tenant
              ? "You can give this role only for your own schools."
              : undefined
        }
      >
        {(props) => (
          <Select
            {...props}
            value={type}
            onChange={(event) => onChange({ ...scope, type: event.target.value as ScopeType })}
          >
            <option value="TENANT" disabled={!allowed.tenant}>
              Whole Trust
            </option>
            <option value="SCHOOL" disabled={!allowed.school}>
              One school
            </option>
          </Select>
        )}
      </FormField>
      {type === "SCHOOL" && (
        <FormField label="School" error={error}>
          {(props) => (
            <Select
              {...props}
              value={scope.schoolId}
              disabled={schoolsResource.resource.state === "loading"}
              onChange={(e) => setSchool(e.target.value)}
            >
              <option value="">
                {schoolsResource.resource.state === "loading"
                  ? "Loading schools…"
                  : availableSchools.length === 0 && allowed.schools.length === 0
                    ? "No schools available"
                    : "Choose a school"}
              </option>
              {availableSchools.length > 0
                ? availableSchools.map((school) => (
                    <option key={school.id} value={school.id}>
                      {school.display_name}
                    </option>
                  ))
                : allowed.schools.map((id) => (
                    <option key={id} value={id}>
                      School {id}
                    </option>
                  ))}
            </Select>
          )}
        </FormField>
      )}
    </>
  );
}

function RoleSelect({
  roles,
  value,
  onChange,
  error,
}: {
  roles: Role[];
  value: string;
  onChange: (value: string) => void;
  error?: string;
}) {
  return (
    <FormField label="Role" error={error}>
      {(props) => (
        <Select {...props} value={value} onChange={(event) => onChange(event.target.value)}>
          <option value="">Choose a role</option>
          {roles.map((role) => (
            <option key={role.id} value={role.id}>
              {role.display_name}
            </option>
          ))}
        </Select>
      )}
    </FormField>
  );
}

function resolveScope(scope: Scope, allowed: Allowed) {
  if (scopeType(scope, allowed) === "TENANT") {
    return allowed.tenant ? { scope_type: "TENANT" as const, school_id: null } : null;
  }
  const id = Number(scope.schoolId);
  return allowed.school && Number.isSafeInteger(id) && id > 0 &&
    (allowed.schools.length === 0 || allowed.schools.includes(id))
    ? { scope_type: "SCHOOL" as const, school_id: id }
    : null;
}

/** Invite a staff member, or (with no `staff` option) another Super Administrator. */
export function InviteDialog({
  organizationId,
  schoolId,
  staff,
  onDone,
  onClose,
}: {
  organizationId: number;
  schoolId?: number;
  staff?: { roles: Role[]; permissions: Permission[] };
  onDone: (invitation: Invitation) => void;
  onClose: () => void;
}) {
  const [email, setEmail] = useState("");
  const [by, setBy] = useState<"email" | "mobile">("email");
  const [mobile, setMobile] = useState("");
  const [days, setDays] = useState("7");
  const [roleId, setRoleId] = useState("");
  const [scope, setScope] = useState<Scope>({
    type: schoolId === undefined ? "TENANT" : "SCHOOL",
    schoolId: schoolId === undefined ? "" : String(schoolId),
  });
  const [errors, setErrors] = useState<{ email?: string; role?: string; school?: string }>({});
  const { pending, failure, run } = useAction();

  const grantScopes = useGrantScopes(organizationId, staff?.permissions ?? [], schoolId);
  // A mobile number is accepted only for school staff; the server also checks the role.
  const capabilities = useCapabilities();
  const mobileAllowed =
    capabilities.mobile && !!staff && (schoolId !== undefined || scope.type === "SCHOOL");
  const byMobile = by === "mobile" && mobileAllowed;
  const role = staff?.roles.find((item) => item.id === Number(roleId));
  const allowed = role ? grantScopes(role) : NOWHERE;

  async function submit() {
    const target = resolveScope(
      schoolId === undefined ? scope : { type: "SCHOOL", schoolId: String(schoolId) },
      allowed,
    );
    const problems = {
      email: byMobile ? mobileError(mobile) : emailError(email),
      role: staff && !role ? "Choose a role." : undefined,
      school: target ? undefined : "Choose a school.",
    };
    setErrors(problems);
    if (problems.email || problems.role || !target) return;

    const invited_email = email.trim();
    const expires_at = daysFromNow(Number(days));
    const result: ApiResult<Invitation> | null = await run(() =>
      staff
        ? inviteMember(organizationId, {
            ...(byMobile ? { invited_mobile: mobile.trim() } : { invited_email }),
            role_id: Number(roleId),
            ...target,
            expires_at,
          })
        : inviteSuperAdmin(organizationId, { invited_email, expires_at }),
    );
    if (result?.ok) onDone(result.data);
  }

  return (
    <FormDialog
      title={staff ? "Invite a staff member" : "Invite a Super Administrator"}
      submitLabel="Create invitation"
      pending={pending}
      onSubmit={() => void submit()}
      onClose={onClose}
    >
      {!staff && (
        <p className="text-sm text-secondary">
          A Super Administrator has full authority over this Trust and all its schools.
        </p>
      )}
      {mobileAllowed && (
        <FormField label="Invite by" hint="A mobile number can be used for school staff only.">
          {(props) => (
            <Select {...props} value={by} onChange={(event) => setBy(event.target.value as "email" | "mobile")}>
              <option value="email">Email address</option>
              <option value="mobile">Mobile number</option>
            </Select>
          )}
        </FormField>
      )}
      {byMobile ? (
        <FormField label="Mobile number" error={errors.email} hint="Include the country code, for example +91.">
          {(props) => (
            <Input
              {...props}
              type="tel"
              autoComplete="off"
              maxLength={20}
              value={mobile}
              onChange={(event) => setMobile(event.target.value)}
            />
          )}
        </FormField>
      ) : (
        <FormField label="Email" error={errors.email}>
          {(props) => (
            <Input
              {...props}
              type="email"
              autoComplete="off"
              maxLength={254}
              value={email}
              onChange={(event) => setEmail(event.target.value)}
            />
          )}
        </FormField>
      )}
      {staff && (
        <>
          <RoleSelect roles={staff.roles} value={roleId} onChange={setRoleId} error={errors.role} />
          <UnavailableModules
            organizationId={organizationId}
            schoolId={schoolId}
            scope={scope}
            allowed={allowed}
            role={role}
            permissions={staff.permissions}
          />
          {schoolId === undefined && (
          <ScopeFields
            organizationId={organizationId}
            scope={scope}
            onChange={setScope}
            allowed={allowed}
            error={errors.school}
          />
          )}
        </>
      )}
      <FormField label="Invitation valid for">
        {(props) => (
          <Select {...props} value={days} onChange={(event) => setDays(event.target.value)}>
            <option value="3">3 days</option>
            <option value="7">7 days</option>
            <option value="14">14 days</option>
            <option value="30">30 days</option>
          </Select>
        )}
      </FormField>
      <ActionError
        failure={failure}
        forbidden={
          staff
            ? "You don’t have permission to invite staff with this role. You cannot give permissions you do not hold yourself."
            : "Only an active Super Administrator of this Trust can invite another."
        }
      />
    </FormDialog>
  );
}

/**
 * Permissions of the chosen role that the subscription does not currently provide (RBAC-025). This is apart
 * from who may assign the role: the assignment is kept, and the server blocks use while the module is off.
 */
function UnavailableModules({
  organizationId,
  schoolId,
  scope,
  allowed,
  role,
  permissions,
}: {
  organizationId: number;
  /** The School the dialog was opened for, if any; otherwise the dialog's own choice decides. */
  schoolId?: number;
  scope: Scope;
  allowed: Allowed;
  role?: Role;
  permissions: Permission[];
}) {
  // The warning is about the School the role is being given at, not the page the dialog opened from.
  const forSchool = schoolId !== undefined || scopeType(scope, allowed) === "SCHOOL";
  const target = schoolId ?? (forSchool ? Number(scope.schoolId) || undefined : undefined);
  const { getModule } = useEntitlements(organizationId, target);
  // There is nothing to warn about until that School is chosen.
  if (!role || (forSchool && target === undefined)) return null;
  const off = permissions.filter(
    (p) => role.permissions.includes(p.code) && getModule(p.module_code)?.write_allowed === false,
  );
  if (!off.length) return null;
  const modules = [...new Set(off.map((p) => getModule(p.module_code)!.display_name || p.module_code))];
  return (
    <Notice tone="warning">
      <strong>Module not available in this subscription:</strong> {modules.join(", ")}. {off.length} permission
      {off.length > 1 ? "s" : ""} in this role cannot be used until it is. This is not about your own authority;
      the role can still be assigned.
    </Notice>
  );
}

export function AssignRoleDialog({
  organizationId,
  schoolId,
  members,
  fixed,
  roles,
  permissions,
  onDone,
  onClose,
}: {
  organizationId: number;
  schoolId?: number;
  /** One member when opened from their page; otherwise the member is chosen. */
  members: Member[];
  /** The one member in `members` is not a choice. */
  fixed?: boolean;
  roles: Role[];
  permissions: Permission[];
  onDone: (assignment: RoleAssignment) => void;
  onClose: () => void;
}) {
  const eligible = members.filter(
    (member) => member.membership_status === "ACTIVE" && member.account_status === "ACTIVE",
  );
  const [memberId, setMemberId] = useState(
    fixed ? String(members[0].membership_id) : "",
  );
  const [roleId, setRoleId] = useState("");
  const [scope, setScope] = useState<Scope>({
    type: schoolId === undefined ? "TENANT" : "SCHOOL",
    schoolId: schoolId === undefined ? "" : String(schoolId),
  });
  const [startDate, setStartDate] = useState("");
  const [endDate, setEndDate] = useState("");
  const [errors, setErrors] = useState<{
    member?: string;
    role?: string;
    school?: string;
    end?: string;
  }>({});
  const { pending, failure, run } = useAction();

  const grantScopes = useGrantScopes(organizationId, permissions, schoolId);
  const choices = assignableRoles(roles).filter((item) => {
    const where = grantScopes(item);
    return where.tenant || where.school;
  });
  const role = choices.find((item) => item.id === Number(roleId));
  const allowed = role ? grantScopes(role) : NOWHERE;

  async function submit() {
    const target = resolveScope(
      schoolId === undefined ? scope : { type: "SCHOOL", schoolId: String(schoolId) },
      allowed,
    );
    const zone = await institutionZone(organizationId, target?.school_id);
    const end = endDate ? new Date(institutionDayEnd(endDate, zone)) : null;
    const problems = {
      member: memberId ? undefined : "Choose a staff member.",
      role: role ? undefined : "Choose a role.",
      school: target ? undefined : "Choose a school.",
      end:
        end && !(end.getTime() > Date.now())
          ? "Choose today or a later date."
          : startDate && endDate && endDate < startDate
            ? "The last day must not be before the first."
            : undefined,
    };
    setErrors(problems);
    if (problems.member || problems.role || problems.end || !target) return;

    const result = await run(() =>
      assignRole(organizationId, {
        membership_id: Number(memberId),
        role_id: Number(roleId),
        ...target,
        ...(startDate ? { starts_at: institutionDayStart(startDate, zone) } : {}),
        ends_at: end ? end.toISOString() : null,
      }),
    );
    if (result?.ok) onDone(result.data);
  }

  return (
    <FormDialog
      title="Assign a role"
      submitLabel="Assign role"
      pending={pending}
      onSubmit={() => void submit()}
      onClose={onClose}
    >
      {fixed ? (
        <p className="text-sm text-secondary">
          Staff member: <strong>{members[0].login_email}</strong>
        </p>
      ) : (
        <FormField label="Staff member" error={errors.member} hint="Only active members are listed.">
          {(props) => (
            <Select {...props} value={memberId} onChange={(e) => setMemberId(e.target.value)}>
              <option value="">Choose a staff member</option>
              {eligible.map((member) => (
                <option key={member.membership_id} value={member.membership_id}>
                  {member.login_email ?? `Member ${member.membership_id}`}
                </option>
              ))}
            </Select>
          )}
        </FormField>
      )}
      <RoleSelect roles={choices} value={roleId} onChange={setRoleId} error={errors.role} />
      <UnavailableModules
        organizationId={organizationId}
        schoolId={schoolId}
        scope={scope}
        allowed={allowed}
        role={role}
        permissions={permissions}
      />
      {schoolId === undefined && (
      <ScopeFields
        organizationId={organizationId}
        scope={scope}
        onChange={setScope}
        allowed={allowed}
        error={errors.school}
      />
      )}
      <FormField label="First day" optional hint="Leave empty to start now.">
        {(props) => (
          <Input {...props} type="date" value={startDate} onChange={(e) => setStartDate(e.target.value)} />
        )}
      </FormField>
      <FormField label="Last day" optional error={errors.end} hint="Leave empty for no end date.">
        {(props) => (
          <Input {...props} type="date" value={endDate} onChange={(e) => setEndDate(e.target.value)} />
        )}
      </FormField>
      <ActionError
        failure={failure}
        forbidden="You can’t assign this role. You cannot assign a role to yourself or give permissions you do not hold, and temporary authority needs an end date no later than your own."
      />
    </FormDialog>
  );
}
