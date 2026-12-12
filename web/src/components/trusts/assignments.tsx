"use client";

import { useState } from "react";

import { ResourceView } from "@/components/api-states";
import { Button, FormField, Notice, Section, Select } from "@/design-system";
import { listMembers, listRoleAssignments } from "@/lib/api/organizations";
import { useAccess } from "@/lib/session";
import { useResource } from "@/lib/use-resource";

import { AssignRoleDialog, assignableRoles, useGrantScopes } from "./access-forms";
import { AssignmentTable } from "./assignment-table";
import { loadRoleChoices } from "./staff";
import { useSchoolScope, useTrust } from "./trust-shell";

export function Assignments() {
  const { trust } = useTrust();
  const { can, membership, schoolsWith } = useAccess(trust.id);
  const { schoolId: schoolScopeId } = useSchoolScope(trust.id);
  const canAssign = can("role.assign", schoolScopeId) ||
    (schoolScopeId === undefined && schoolsWith("role.assign").length > 0);
  const data = useResource(async () => {
    const [assignments, choices, members] = await Promise.all([
      listRoleAssignments(trust.id, schoolScopeId ? { schoolId: schoolScopeId } : {}),
      loadRoleChoices(trust.id, schoolScopeId),
      listMembers(trust.id, schoolScopeId),
    ]);
    if (!assignments.ok) return assignments;
    if (!choices.ok) return choices;
    // Without access to members, assignments still show, by member number.
    return {
      ok: true,
      data: {
        assignments: assignments.data,
        ...choices.data,
        members: members.ok ? members.data : [],
        membersFailure: members.ok || members.kind === "forbidden" ? null : members.message,
      },
    };
  }, `assignments-${trust.id}-${schoolScopeId ?? "all"}`);

  const [roleId, setRoleId] = useState("");
  const [status, setStatus] = useState("ACTIVE");
  const [assigning, setAssigning] = useState(false);
  const [message, setMessage] = useState("");
  const ready = data.resource.state === "ready" ? data.resource.data : null;
  const grantScopes = useGrantScopes(trust.id, ready?.permissions ?? [], schoolScopeId);
  const eligibleMembers = (ready?.members ?? []).filter(
    (member) => member.membership_id !== membership?.membership_id &&
      member.membership_status === "ACTIVE" && member.account_status === "ACTIVE",
  );
  const canOffer = eligibleMembers.length > 0 && assignableRoles(ready?.roles ?? []).some((role) => {
    const scope = grantScopes(role);
    return scope.tenant || scope.school;
  });

  return (
    <Section
      title="Role assignments"
      description="Who holds which role, and where it applies."
      actions={
        canAssign ? (
          <Button variant="primary" disabled={!canOffer} onClick={() => setAssigning(true)}>
            Assign role
          </Button>
        ) : undefined
      }
    >
      {message && <Notice tone="success">{message}</Notice>}
      {ready?.membersFailure && (
        <Notice tone="warning">
          Staff names could not be loaded, so members are shown by number. {ready.membersFailure}
        </Notice>
      )}
      {canAssign && ready && !canOffer && (
        <Notice>Assigning needs another active staff member at the selected scope and a role you are authorized to grant.</Notice>
      )}
      <ResourceView resource={data.resource} onRetry={data.retry}>
        {(loaded) => (
          <div className="space-y-3">
            <div className="grid gap-3 sm:grid-cols-2 lg:max-w-xl">
              <FormField label="Role">
                {(props) => (
                  <Select {...props} value={roleId} onChange={(e) => setRoleId(e.target.value)}>
                    <option value="">All roles</option>
                    {loaded.roles.map((role) => (
                      <option key={role.id} value={role.id}>
                        {role.display_name}
                      </option>
                    ))}
                  </Select>
                )}
              </FormField>
              <FormField label="Status">
                {(props) => (
                  <Select {...props} value={status} onChange={(e) => setStatus(e.target.value)}>
                    <option value="">All, including history</option>
                    <option value="ACTIVE">Not withdrawn</option>
                    <option value="REVOKED">Withdrawn</option>
                  </Select>
                )}
              </FormField>
            </div>
            <AssignmentTable
              trustId={trust.id}
              assignments={loaded.assignments.filter(
                (item) =>
                  (!roleId || item.role_id === Number(roleId)) &&
                  (!status || item.status === status),
              )}
              roles={loaded.roles}
              members={loaded.members}
              onChanged={() => void data.reload()}
            />
          </div>
        )}
      </ResourceView>

      {assigning && ready && (
        <AssignRoleDialog
          organizationId={trust.id}
          schoolId={schoolScopeId}
          members={eligibleMembers}
          roles={ready.roles}
          permissions={ready.permissions}
          onClose={() => setAssigning(false)}
          onDone={() => {
            setAssigning(false);
            setMessage("Role assigned.");
            void data.reload();
          }}
        />
      )}
    </Section>
  );
}
