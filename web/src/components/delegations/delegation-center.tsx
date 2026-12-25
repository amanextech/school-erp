"use client";

/** One place for delegated authority (RBAC-029). Approval delegation keeps its own rules (SCH-014). */

import Link from "next/link";
import { useState } from "react";

import { EmptyState, FormField, Notice, PageHeader, PanelTabs, Select, TabPanel, linkClass } from "@/design-system";
import { pageSchools } from "@/lib/api/organizations";
import { useAccess } from "@/lib/session";
import { useResource } from "@/lib/use-resource";

import { useSchoolScope, useTrust } from "../trusts/trust-shell";
import { ApprovalDelegations } from "./approval-delegations";
import { DelegatedAuthority } from "./delegated-authority";

type Tab = "general" | "acting" | "approval";

/** The School being worked on: fixed in a School workspace, chosen in the Trust workspace. */
export function useChosenSchool(organizationId: number) {
  const { selectedSchool } = useTrust();
  const { canSomewhere } = useAccess(organizationId);
  const { isSchoolWorkspace, schoolId } = useSchoolScope(organizationId);
  const [chosen, setChosen] = useState("");
  const list = !isSchoolWorkspace && canSomewhere("school.view");
  const data = useResource(
    () =>
      list
        ? pageSchools(organizationId, 100, 0)
        : Promise.resolve({ ok: true as const, data: { items: [], total: 0, limit: 0, offset: 0 } }),
    `chosen-school-${organizationId}-${list}`,
  );
  const schools = data.resource.state === "ready" ? data.resource.data.items : [];
  const id = isSchoolWorkspace ? schoolId : chosen ? Number(chosen) : undefined;
  const name = isSchoolWorkspace
    ? (selectedSchool?.name ?? "This School")
    : schools.find((s) => s.id === id)?.display_name;
  const picker = !isSchoolWorkspace && schools.length > 0 && (
    <div className="max-w-sm">
      <FormField label="School">
        {(props) => (
          <Select {...props} value={chosen} onChange={(e) => setChosen(e.target.value)}>
            <option value="">Whole Trust</option>
            {schools.map((s) => (
              <option key={s.id} value={s.id}>
                {s.display_name}
              </option>
            ))}
          </Select>
        )}
      </FormField>
    </div>
  );
  const names = new Map<number, string>(schools.map((s) => [s.id, s.display_name]));
  if (id !== undefined && name) names.set(id, name);
  return { isSchoolWorkspace, schoolId: id, name, names, picker };
}

export function DelegationCenter() {
  const { trust } = useTrust();
  const { can, holds, me } = useAccess(trust.id);
  const { isSchoolWorkspace, schoolId, name, picker } = useChosenSchool(trust.id);
  const [tab, setTab] = useState<Tab>("general");

  if (isSchoolWorkspace && schoolId === undefined) {
    return <EmptyState title="School selection unavailable">A single authorized school is required.</EmptyState>;
  }

  return (
    <div className="space-y-4">
      <PageHeader title="Delegation" description="Responsibilities handed to a colleague, and what has ended." />
      {picker}
      <PanelTabs
        label="Kinds of delegated authority"
        idPrefix="delegation"
        tabs={[
          { id: "general", label: "Delegated permissions" },
          { id: "acting", label: "Acting authority" },
          { id: "approval", label: "Approval delegation" },
        ]}
        value={tab}
        onChange={setTab}
      />
      <TabPanel idPrefix="delegation" id={tab}>
        {tab !== "general" && schoolId === undefined ? (
          <Notice>Choose a School above: this kind of delegation belongs to one School.</Notice>
        ) : !can("role.view", schoolId) ? (
          <EmptyState title="Not available to your account">Your permissions do not include this.</EmptyState>
        ) : tab === "approval" ? (
          <ApprovalDelegations
            key={schoolId}
            orgId={trust.id}
            schoolId={schoolId!}
            currentUserId={me?.user.id}
            canAssign={can("role.assign", schoolId)}
            canListMembers={can("membership.view", schoolId)}
            holds={(permission) => holds([permission], schoolId)}
          />
        ) : (
          <DelegatedAuthority
            key={`${tab}-${schoolId ?? "trust"}`}
            organizationId={trust.id}
            kind={tab === "acting" ? "ACTING" : "GENERAL"}
            schoolId={schoolId}
            schoolName={name}
          />
        )}
      </TabPanel>
      <p className="text-sm text-secondary">
        To give a whole role for a period, use a{" "}
        <Link className={linkClass} href={`/trusts/${trust.id}/assignments`}>
          role assignment
        </Link>{" "}
        with a last day.
      </p>
    </div>
  );
}
