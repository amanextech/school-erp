"use client";

import { ActionError, type useAction } from "@/components/api-states";
import { Badge, Button, DataTable, EmptyState, Notice, Section } from "@/design-system";
import type { DocumentVersion } from "@/lib/api/trust-documents";

import { formatBytes, ScanBadge, scanNote } from "./document-common";
import { dayLabel } from "./legal-common";

export type VersionRow = Pick<
  DocumentVersion,
  "id" | "version_number" | "display_filename" | "media_type" | "file_size_bytes" | "scan_status" | "change_reason" | "created_at"
>;

/**
 * The file versions of an institutional document (Trust and School registers). Earlier
 * versions are never replaced; each carries its own security-scan state.
 */
export function VersionsSection({
  versions,
  currentVersionId,
  canDownload,
  download,
  onDownload,
}: {
  versions: VersionRow[];
  currentVersionId: number | null;
  canDownload: boolean;
  download: ReturnType<typeof useAction>;
  onDownload: (versionId?: number) => Promise<void>;
}) {
  const rows = [...versions].sort((a, b) => b.version_number - a.version_number);
  return (
    <Section title="File and versions">
      <div className="space-y-3">
        {!canDownload && (
          <Notice>
            You can see this document’s details but not download its files. Downloading needs a separate permission.
          </Notice>
        )}
        <ActionError failure={download.failure} forbidden="You do not have permission to download this file." />
        {rows.length === 0 ? (
          <EmptyState title="No file attached">
            This is a metadata-only record. That is valid; a file can be attached later.
          </EmptyState>
        ) : (
          <DataTable
            label="Document versions"
            rows={rows}
            rowKey={(v) => v.id}
            columns={[
              {
                header: "Version",
                cell: (v) => (
                  <span className="text-left">
                    Version {v.version_number} {v.id === currentVersionId && <Badge tone="green">Current</Badge>}
                  </span>
                ),
              },
              {
                header: "File",
                cell: (v) => (
                  <span className="text-left">
                    {v.display_filename}
                    <span className="block text-xs text-secondary">
                      {v.media_type} · {formatBytes(v.file_size_bytes)}
                    </span>
                  </span>
                ),
              },
              { header: "Uploaded", nowrap: true, cell: (v) => dayLabel(v.created_at) },
              { header: "Reason", cell: (v) => v.change_reason },
              {
                header: "Security check",
                cell: (v) => (
                  <span className="text-left">
                    <ScanBadge state={v.scan_status} />
                    <span className="block max-w-xs text-xs text-secondary">{scanNote(v.scan_status)}</span>
                  </span>
                ),
              },
              {
                header: "Actions",
                align: "right",
                cell: (v) =>
                  // A rejected file keeps its button: the server refuses it and says why.
                  canDownload ? (
                    <Button
                      disabled={download.pending}
                      onClick={() => void onDownload(v.id === currentVersionId ? undefined : v.id)}
                      aria-label={`Download version ${v.version_number}`}
                    >
                      {download.pending ? "Downloading…" : "Download"}
                    </Button>
                  ) : (
                    <span className="text-xs text-secondary">Download not permitted</span>
                  ),
              },
            ]}
          />
        )}
      </div>
    </Section>
  );
}
