"use client";

import { useParams } from "next/navigation";
import { useState } from "react";

import { useTrust } from "@/components/trusts/trust-shell";
import { Notice, PageHeader, PanelTabs, TabPanel } from "@/design-system";
import { useAccess } from "@/lib/session";

import { ApprovalRulesTab } from "./approval-rules-tab";
import { PoliciesTab } from "./policies-tab";
import { SettingsTab } from "./settings-tab";

type SettingsTabId = "approvals" | "policies" | "settings";

const TABS: ReadonlyArray<{ id: SettingsTabId; label: string }> = [
  { id: "approvals", label: "Approval rules" },
  { id: "policies", label: "Institutional policies" },
  { id: "settings", label: "Operational settings" },
];

export function SchoolSettings() {
  const { trust } = useTrust();
  const { schoolId: schoolIdParam } = useParams<{ schoolId: string }>();
  const schoolId = Number(schoolIdParam);
  const { can } = useAccess(trust.id);
  const [tab, setTab] = useState<SettingsTabId>("approvals");

  if (!Number.isSafeInteger(schoolId) || schoolId <= 0) {
    return <Notice tone="error">This School address is not valid.</Notice>;
  }

  const canManageApprovalRules = can("approval_policy.manage", schoolId);
  const canManagePolicies = can("policy.manage", schoolId);

  return (
    <div className="space-y-4">
      <PageHeader
        title="School Settings"
        description={`Approval rules, institutional policies, and operational settings for School #${schoolId} under ${trust.display_name}.`}
      />

      <PanelTabs
        label="School settings sections"
        idPrefix="school-settings"
        tabs={TABS}
        value={tab}
        onChange={setTab}
      />

      <TabPanel idPrefix="school-settings" id="approvals">
        {tab === "approvals" && (
          <ApprovalRulesTab
            key={`${trust.id}-${schoolId}`}
            orgId={trust.id}
            schoolId={schoolId}
            canManage={canManageApprovalRules}
          />
        )}
      </TabPanel>

      <TabPanel idPrefix="school-settings" id="policies">
        {tab === "policies" && (
          <PoliciesTab
            key={`${trust.id}-${schoolId}`}
            orgId={trust.id}
            schoolId={schoolId}
            canManage={canManagePolicies}
          />
        )}
      </TabPanel>

      <TabPanel idPrefix="school-settings" id="settings">
        {tab === "settings" && (
          <SettingsTab
            key={`${trust.id}-${schoolId}`}
            orgId={trust.id}
            schoolId={schoolId}
            canManage={canManagePolicies}
          />
        )}
      </TabPanel>
    </div>
  );
}
