"use client";

import { useState } from "react";

import { ActionError, useAction } from "@/components/api-states";
import { humanize } from "@/components/trusts/legal-common";
import { FormDialog, FormField, Notice, Select } from "@/design-system";
import type { ApiResult } from "@/lib/api/client";
import { getSchoolDocument, listSchoolDocuments, type SchoolDocumentDetail } from "@/lib/api/school-documents";
import { useResource } from "@/lib/use-resource";

import { useSchoolCompliance } from "./compliance-common";
import { documentCategory } from "./document-rules";

const ROLES = ["EVIDENCE", "CERTIFICATE", "RENEWAL_PROOF", "AUTHORIZATION", "OTHER"];
/** Roles for a committee appointment: the letter that made it, and any authorization behind it. */
export const APPOINTMENT_ROLES = ["APPOINTMENT_LETTER", "AUTHORIZATION", "EVIDENCE", "OTHER"];

/**
 * Choose one of this School's active documents, and a version of it, to attach to a
 * record. The record type is the caller's (affiliations now, appointments later); the
 * server refuses another School's document, a retired one or a rejected file.
 */
export function EvidencePicker<T>({
  attach,
  onDone,
  onClose,
  roles = ROLES,
  intro = "Evidence comes from this School’s compliance documents. It can be removed later, with a reason; the history is kept.",
}: {
  roles?: string[];
  intro?: string;
  attach: (choice: { document_id: number; document_version_id: number | null; link_role: string }) => Promise<ApiResult<T>>;
  onDone: () => void;
  onClose: () => void;
}) {
  const { orgId, schoolId } = useSchoolCompliance();
  const [documentId, setDocumentId] = useState("");
  const [versionId, setVersionId] = useState("");
  const [role, setRole] = useState(roles[0]);
  const [error, setError] = useState<string>();
  const { pending, failure, run } = useAction();
  const documents = useResource(
    () => listSchoolDocuments(orgId, schoolId, { status: "ACTIVE" }),
    `evidence-documents-${orgId}-${schoolId}`,
  );
  const detail = useResource<SchoolDocumentDetail | null>(
    async () => (documentId ? getSchoolDocument(orgId, schoolId, Number(documentId)) : { ok: true as const, data: null }),
    `evidence-versions-${orgId}-${schoolId}-${documentId}`,
  );
  const items = documents.resource.state === "ready" ? documents.resource.data.items : [];
  const versions = detail.resource.state === "ready" ? (detail.resource.data?.versions ?? []) : [];

  async function submit() {
    if (!documentId) return setError("Choose a document.");
    setError(undefined);
    const result = await run(() =>
      attach({ document_id: Number(documentId), document_version_id: versionId ? Number(versionId) : null, link_role: role }),
    );
    if (result?.ok) onDone();
  }

  return (
    <FormDialog title="Attach evidence" submitLabel="Attach document" pending={pending} onSubmit={() => void submit()} onClose={onClose}>
      <p className="text-sm text-secondary">{intro}</p>
      <FormField label="Document" error={error}>
        {(props) => (
          <Select
            {...props}
            value={documentId}
            onChange={(e) => {
              setDocumentId(e.target.value);
              setVersionId("");
            }}
          >
            <option value="">{documents.resource.state === "loading" ? "Loading…" : "Choose a document"}</option>
            {items.map(({ document: d }) => (
              <option key={d.id} value={d.id}>
                {d.title} ({documentCategory(d.category)})
              </option>
            ))}
          </Select>
        )}
      </FormField>
      {documents.resource.state === "failed" && <Notice tone="error">{documents.resource.failure.message}</Notice>}
      {documents.resource.state === "ready" && items.length === 0 && (
        <Notice>There is no active document yet. Add one under Compliance documents first.</Notice>
      )}
      <div className="grid gap-4 sm:grid-cols-2">
        <FormField label="Version">
          {(props) => (
            <Select {...props} value={versionId} onChange={(e) => setVersionId(e.target.value)} disabled={!versions.length}>
              <option value="">Current version</option>
              {versions.map((v) => (
                <option key={v.id} value={v.id} disabled={v.scan_status === "REJECTED"}>
                  Version {v.version_number}
                  {v.scan_status === "REJECTED" ? " (rejected by scan)" : v.scan_status === "UNSCANNED" ? " (not scanned)" : ""}
                </option>
              ))}
            </Select>
          )}
        </FormField>
        <FormField label="Role of the document">
          {(props) => (
            <Select {...props} value={role} onChange={(e) => setRole(e.target.value)}>
              {roles.map((r) => (
                <option key={r} value={r}>{humanize(r)}</option>
              ))}
            </Select>
          )}
        </FormField>
      </div>
      <ActionError failure={failure} forbidden="You don’t have permission to attach evidence." />
    </FormDialog>
  );
}
