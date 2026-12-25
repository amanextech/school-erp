"use client";

/** A School's teaching and record-access administration (RBAC-014-R2 S8). */

import { useParams } from "next/navigation";
import { useState } from "react";

import { ConfirmDialog, ResourceView } from "@/components/api-states";
import { useTrust } from "@/components/trusts/trust-shell";
import { Badge, Button, Card, Checkbox, EmptyState, Notice, Section } from "@/design-system";
import { getTeacherAccessSetting, updateTeacherAccessSetting } from "@/lib/api/teaching";
import { formatDateTime } from "@/lib/format";
import { useAccess } from "@/lib/session";
import { useResource } from "@/lib/use-resource";

import { TeachingAssignments } from "./assignments";
import { RecordAccessPanel } from "./record-access";

export function TeachingAdmin() {
  const { trust } = useTrust();
  const schoolId = Number(useParams<{ schoolId: string }>().schoolId);
  const { can } = useAccess(trust.id);
  const any = [
    "teaching_assignment.view",
    "teaching_assignment.manage",
    "role.manage",
    "student_relationship.manage",
  ].some((code) => can(code, schoolId));

  if (!any) {
    return (
      <EmptyState title="Not available to your account">
        Your permissions do not include teaching or record access administration for this School.
      </EmptyState>
    );
  }

  return (
    <div className="space-y-6">
      <TeachingAssignments organizationId={trust.id} schoolId={schoolId} />
      <RecordAccessPanel organizationId={trust.id} schoolId={schoolId} />
      {can("student_relationship.manage", schoolId) && <ContactReview organizationId={trust.id} schoolId={schoolId} />}
    </div>
  );
}

function ContactReview({ organizationId, schoolId }: { organizationId: number; schoolId: number }) {
  const setting = useResource(
    () => getTeacherAccessSetting(organizationId, schoolId),
    `teacher-setting-${organizationId}-${schoolId}`,
  );
  const [reviewed, setReviewed] = useState(false);
  const [confirming, setConfirming] = useState(false);
  const [message, setMessage] = useState("");

  return (
    <Section
      title="Guardian contacts for teachers"
      description="Teachers see guardian names. Phone numbers and email addresses appear only after the School has reviewed which contacts must be withheld."
    >
      {message && <Notice tone="success">{message}</Notice>}
      <ResourceView resource={setting.resource} onRetry={setting.retry} label="Loading contact setting">
        {(value) => (
          <Card>
            <p className="flex flex-wrap items-center gap-2 text-sm">
              <Badge tone={value.guardian_contacts_enabled ? "green" : "grey"}>
                {value.guardian_contacts_enabled ? "Contacts shown to teachers" : "Contacts hidden from teachers"}
              </Badge>
              {value.reviewed_at && <span className="text-secondary">Reviewed {formatDateTime(value.reviewed_at)}</span>}
            </p>
            {!value.guardian_contacts_enabled && (
              <Checkbox checked={reviewed} onChange={(e) => setReviewed(e.target.checked)}>
                The School has reviewed contact restrictions
              </Checkbox>
            )}
            <Button
              className="mt-3"
              variant={value.guardian_contacts_enabled ? "danger" : "primary"}
              disabled={!value.guardian_contacts_enabled && !reviewed}
              onClick={() => setConfirming(true)}
            >
              {value.guardian_contacts_enabled ? "Hide contacts" : "Show contacts to teachers"}
            </Button>
            {confirming && (
              <ConfirmDialog
                title={value.guardian_contacts_enabled ? "Hide guardian contacts?" : "Show guardian contacts to teachers?"}
                confirmLabel={value.guardian_contacts_enabled ? "Hide" : "Show contacts"}
                action={() =>
                  updateTeacherAccessSetting(organizationId, schoolId, {
                    guardian_contacts_enabled: !value.guardian_contacts_enabled,
                    restrictions_reviewed: !value.guardian_contacts_enabled,
                    expected_row_version: value.row_version,
                  })
                }
                onConflict={() => void setting.reload()}
                onClose={() => setConfirming(false)}
                onDone={() => {
                  setConfirming(false);
                  setReviewed(false);
                  setMessage("Contact setting saved.");
                  void setting.reload();
                }}
              >
                <p>This applies to every current teacher of this School. Restricted contacts stay withheld.</p>
              </ConfirmDialog>
            )}
          </Card>
        )}
      </ResourceView>
    </Section>
  );
}
