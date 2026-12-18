/** Small helpers shared by the legal entity screens. */

/** "PUBLIC_CHARITABLE_TRUST" -> "Public charitable trust". */
export const humanize = (code: string | null | undefined) =>
  code ? code.replaceAll("_", " ").toLowerCase().replace(/^./, (c) => c.toUpperCase()) : "";

/** A plain calendar date (YYYY-MM-DD) shown without any time-zone shift. */
export function dayLabel(value: string | null | undefined): string {
  if (!value) return "";
  const [y, m, d] = value.slice(0, 10).split("-").map(Number);
  if (!y || !m || !d) return value;
  return new Date(y, m - 1, d).toLocaleDateString("en-IN", { day: "numeric", month: "short", year: "numeric" });
}

/** Today's date in the institution's own time zone, as YYYY-MM-DD. */
export function todayIn(timeZone: string): string {
  try {
    return new Intl.DateTimeFormat("en-CA", { timeZone }).format(new Date());
  } catch {
    return new Intl.DateTimeFormat("en-CA").format(new Date());
  }
}

/** Recorded attestations, as the backend defines them. None is a live government check. */
export const VERIFICATION_STATUSES = ["INSTITUTION_PROVIDED", "INTERNALLY_REVIEWED", "EXTERNALLY_VERIFIED"] as const;

export const VERIFICATION_LABELS: Record<string, string> = {
  INSTITUTION_PROVIDED: "Provided by the institution",
  INTERNALLY_REVIEWED: "Reviewed internally",
  EXTERNALLY_VERIFIED: "Verified against an external record",
};

/** Identifier types a Trust may hold. The registration number lives in the profile instead. */
export const TRUST_IDENTIFIER_TYPES = [
  "TAX_PAN",
  "TAX_TAN",
  "TAX_GSTIN",
  "TAX_80G",
  "TAX_12A",
  "FCRA_REG_NO",
  "CSR1_REG_NO",
  "OTHER_INSTITUTIONAL",
] as const;

export const IDENTIFIER_LABELS: Record<string, string> = {
  TAX_PAN: "PAN",
  TAX_TAN: "TAN",
  TAX_GSTIN: "GSTIN",
  TAX_80G: "80G registration",
  TAX_12A: "12A registration",
  FCRA_REG_NO: "FCRA registration",
  CSR1_REG_NO: "CSR-1 registration",
  OTHER_INSTITUTIONAL: "Other identifier",
};
