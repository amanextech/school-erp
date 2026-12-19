"use client";

import { useState } from "react";

import { ActionError, useAction } from "@/components/api-states";
import { FormDialog, FormField, Textarea } from "@/design-system";
import type { ApiResult } from "@/lib/api/client";

/** End an evidence association, with the reason the server keeps. Nothing is deleted. */
export function RemoveEvidenceDialog<T>({
  action,
  onDone,
  onClose,
  onStale,
}: {
  action: (reason: string) => Promise<ApiResult<T>>;
  onDone: () => void;
  onClose: () => void;
  onStale: () => void;
}) {
  const [reason, setReason] = useState("");
  const [error, setError] = useState<string>();
  const { pending, failure, run } = useAction();

  async function submit() {
    if (!reason.trim()) return setError("Say why this evidence is being removed.");
    setError(undefined);
    const result = await run(() => action(reason.trim()));
    if (result?.ok) onDone();
  }

  return (
    <FormDialog title="Remove evidence" submitLabel="Remove evidence" danger pending={pending} onSubmit={() => void submit()} onClose={onClose}>
      <p className="text-sm text-secondary">
        This ends the link only. The document and its files are not changed, and the history keeps the link, your name,
        the time and this reason.
      </p>
      <FormField label="Reason" error={error}>
        {(props) => <Textarea {...props} rows={2} maxLength={500} value={reason} onChange={(e) => setReason(e.target.value)} />}
      </FormField>
      <ActionError failure={failure} forbidden="You don’t have permission to remove evidence." onReload={onStale} />
    </FormDialog>
  );
}
