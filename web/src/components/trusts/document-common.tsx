import { Badge } from "@/design-system";
import type { DocOptions } from "@/lib/api/trust-documents";

import { humanize } from "./legal-common";

/**
 * Wording for document states, kept apart because they are separate facts:
 * the document's validity (from its dates), whether a file is held, the file's security
 * check, and the institution's own verification. None implies another.
 * Written so SCH-029 can reuse it for School documents.
 */

type Tone = "green" | "grey" | "amber" | "red" | "blue";

const VALIDITY: Record<string, { label: string; tone: Tone }> = {
  VALID: { label: "Valid", tone: "green" },
  UPCOMING_RENEWAL: { label: "Renewal upcoming", tone: "blue" },
  RENEWAL_DUE: { label: "Renewal due", tone: "amber" },
  EXPIRED: { label: "Expired", tone: "red" },
  NO_EXPIRY: { label: "No expiry date", tone: "grey" },
  RETIRED: { label: "Retired", tone: "grey" },
};

export const validityLabel = (state: string) => VALIDITY[state]?.label ?? humanize(state);

export function ValidityBadge({ state }: { state: string }) {
  const v = VALIDITY[state];
  return <Badge tone={v?.tone ?? "grey"}>{v?.label ?? humanize(state)}</Badge>;
}

const SCAN: Record<string, { label: string; tone: Tone; note: string }> = {
  UNSCANNED: {
    label: "Not scanned",
    tone: "amber",
    note: "This file has not been checked for malware. Development scanning is a placeholder and does not provide protection.",
  },
  CLEAN: { label: "Scanned clean", tone: "green", note: "The file passed the security scan." },
  REJECTED: { label: "Rejected by scan", tone: "red", note: "The file failed the security scan and cannot be downloaded." },
};

export const scanNote = (state: string) => SCAN[state]?.note ?? "";

export function ScanBadge({ state }: { state: string }) {
  const s = SCAN[state];
  return <Badge tone={s?.tone ?? "grey"}>{`Scan: ${s?.label ?? humanize(state)}`}</Badge>;
}

export function FileBadge({ hasFile, version }: { hasFile: boolean; version: number }) {
  return hasFile ? (
    <Badge tone="blue">{`File attached (version ${version})`}</Badge>
  ) : (
    <Badge tone="grey">Metadata only, no file</Badge>
  );
}

export const CATEGORY_LABELS: Record<string, string> = {};

export const categoryLabel = (code: string, custom?: string | null) =>
  code === "CUSTOM" && custom ? custom : (CATEGORY_LABELS[code] ?? humanize(code));

export const formatBytes = (n: number) =>
  n >= 1024 * 1024 ? `${(n / (1024 * 1024)).toFixed(n % (1024 * 1024) === 0 ? 0 : 1)} MB` : `${Math.ceil(n / 1024)} KB`;

/** Short, readable names for the media types the server accepts. */
export const mediaLabel = (type: string) =>
  ({ "application/pdf": "PDF", "image/png": "PNG", "image/jpeg": "JPEG", "text/plain": "Plain text" })[type] ?? type;

/** Hands a file the server returned to the browser's own download; nothing is stored or given an address. */
export function saveFile(blob: Blob, filename: string) {
  const url = URL.createObjectURL(blob);
  const a = document.createElement("a");
  a.href = url;
  a.download = filename;
  document.body.appendChild(a);
  a.click();
  a.remove();
  setTimeout(() => URL.revokeObjectURL(url), 0);
}

export function UploadRules({ options }: { options: Pick<DocOptions, "allowed_media_types" | "max_upload_bytes"> }) {
  return (
    <p className="text-xs text-secondary">
      Accepted: {options.allowed_media_types.map(mediaLabel).join(", ")}. Largest file: {formatBytes(options.max_upload_bytes)}. The
      file is checked on the server; its type must match its contents.
    </p>
  );
}
