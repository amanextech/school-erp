/** Wording and local checks shared by the School document screens (SCH-029 and its users). */

import { categoryLabel, formatBytes } from "@/components/trusts/document-common";
import { SCHOOL_UPLOAD_RULES } from "@/lib/api/school-documents";

const CATEGORY: Record<string, string> = {
  COMPLIANCE_OTHER: "Other compliance record",
  CUSTOM: "Other (custom)",
};

export const documentCategory = (code: string) => CATEGORY[code] ?? categoryLabel(code);

export const needsAttention = (state: string) =>
  state === "EXPIRED" || state === "RENEWAL_DUE" || state === "UPCOMING_RENEWAL";

/** A quick refusal before sending; the server checks the contents itself. */
export function fileProblem(file: File | null): string | undefined {
  if (!file) return "Choose a file.";
  if (file.size === 0) return "This file is empty.";
  if (file.size > SCHOOL_UPLOAD_RULES.max_upload_bytes)
    return `This file is larger than the ${formatBytes(SCHOOL_UPLOAD_RULES.max_upload_bytes)} limit.`;
  if (file.type && !SCHOOL_UPLOAD_RULES.allowed_media_types.includes(file.type)) return "This file type is not accepted.";
  return undefined;
}
