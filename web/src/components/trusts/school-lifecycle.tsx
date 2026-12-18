"use client";

import { useState } from "react";

import { ActionError, useAction } from "@/components/api-states";
import { Button, FormDialog, FormField, Input, Notice, Textarea } from "@/design-system";
import {
  getWorkingDay,
  transitionSchool,
  type School,
  type WorkingDay,
} from "@/lib/api/organizations";
import { INSTITUTION_TIME_ZONE, INSTITUTION_TIME_ZONE_LABEL, todayAtInstitution } from "@/lib/format";
import { useWorkspace } from "@/lib/workspace";

import { TimezoneNote } from "./common";

/**
 * Re-resolving the workspace after a transition remounts the screen (the workspace epoch is part of its key, so
 * nothing from another workspace survives). The outcome is therefore handed over here, for a few seconds, so the
 * remounted screen can still confirm it.
 */
let remembered: { schoolId: number; name: string; status: School["status"]; at: number } | null = null;
export function takeLifecycleNotice(): { schoolId: number; name: string; status: School["status"] } | null {
  const found = remembered && Date.now() - remembered.at < 15_000 ? remembered : null;
  remembered = null;
  return found;
}

/**
 * Deactivate or reactivate a School (SCH-004). The server decides: it needs `school.administer`, a reason and the
 * record version, and refuses a School already in the target state. Nothing is deleted or closed permanently.
 */
export function SchoolLifecycleDialog({
  organizationId,
  school,
  onClose,
  onDone,
}: {
  organizationId: number;
  school: School;
  onClose: () => void;
  onDone: (updated: School) => void | Promise<void>;
}) {
  const deactivating = school.status === "ACTIVE";
  const [reason, setReason] = useState("");
  const [error, setError] = useState<string | undefined>();
  const { pending, failure, run } = useAction();
  const { retry } = useWorkspace();

  async function submit() {
    const text = reason.trim();
    if (!text) {
      setError("Enter the reason. It is kept in the audit record.");
      return;
    }
    setError(undefined);
    const result = await run(() =>
      transitionSchool(organizationId, school.id, {
        target_status: deactivating ? "INACTIVE" : "ACTIVE",
        reason: text,
        expected_row_version: school.row_version,
      }),
    );
    if (result?.ok) {
      remembered = { schoolId: school.id, name: result.data.display_name, status: result.data.status, at: Date.now() };
      // The workspace list and token reflect the new status: an inactive School is view-only.
      retry();
      await onDone(result.data);
    }
  }

  return (
    <FormDialog
      title={deactivating ? `Deactivate ${school.display_name}` : `Reactivate ${school.display_name}`}
      submitLabel={deactivating ? "Deactivate school" : "Reactivate school"}
      cancelLabel="Keep as it is"
      danger={deactivating}
      pending={pending}
      onSubmit={() => void submit()}
      onClose={onClose}
    >
      <p className="text-sm text-secondary">
        {deactivating
          ? "While inactive, this school’s workspace is view-only: its records stay, and nothing is deleted. People can still read them, but operational changes are refused until it is reactivated."
          : "Reactivating returns this school’s workspace to normal use. Its records were kept while it was inactive."}
      </p>
      <FormField label="Reason" error={error} hint="Recorded in the audit history.">
        {(props) => (
          <Textarea {...props} rows={3} maxLength={500} value={reason} onChange={(e) => setReason(e.target.value)} />
        )}
      </FormField>
      <ActionError failure={failure} forbidden="You do not have permission to change this school’s status." />
    </FormDialog>
  );
}

/** SCH-019: the server’s own working-day answer for a date, shown read-only in Indian Standard Time. */
export function WorkingDayCheck({
  organizationId,
  schoolId,
  zone,
}: {
  organizationId: number;
  schoolId: number;
  zone?: string | null;
}) {
  const [date, setDate] = useState(() => todayAtInstitution(new Date(), zone));
  const [answer, setAnswer] = useState<WorkingDay | null>(null);
  const { pending, failure, run } = useAction();

  async function check() {
    if (!date) return;
    const result = await run(() => getWorkingDay(organizationId, schoolId, date));
    setAnswer(result?.ok ? result.data : null);
  }

  return (
    <div className="space-y-3" data-testid="working-day-check">
      <TimezoneNote zone={zone} />
      <div className="flex flex-wrap items-end gap-3">
        <FormField label="Date">
          {(props) => <Input {...props} type="date" value={date} onChange={(e) => setDate(e.target.value)} />}
        </FormField>
        <Button variant="secondary" disabled={pending || !date} onClick={() => void check()}>
          Check working day
        </Button>
      </div>
      <ActionError failure={failure} forbidden="You do not have permission to view the school calendar." />
      {answer && (
        <Notice tone={answer.is_working_day ? "success" : "info"}>
          {answer.target_date}: {answer.is_working_day ? "a working day" : "not a working day"}
          {answer.timezone !== INSTITUTION_TIME_ZONE
            ? ` (the server resolved this school in ${answer.timezone})`
            : ` in ${INSTITUTION_TIME_ZONE_LABEL}`}
          {answer.operating_windows.length > 0 &&
            `. Hours: ${answer.operating_windows.map((w) => `${w.name} ${w.start_time_local}–${w.end_time_local}`).join(", ")}`}
          .
        </Notice>
      )}
    </div>
  );
}
