/**
 * The regulatory and compliance areas of one School. Their addresses are stable so that
 * other screens (for example the readiness checklist) can link straight to them.
 */
export function complianceLinks(organizationId: number, schoolId: number, can: (code: string) => boolean) {
  const base = `/trusts/${organizationId}/schools/${schoolId}`;
  return [
    { href: `${base}/regulatory-profile`, label: "Regulatory profile", permission: "school_regulatory.view" },
    { href: `${base}/affiliations`, label: "Affiliations and recognition", permission: "school_regulatory.view" },
    { href: `${base}/documents`, label: "Compliance documents", permission: "document.view" },
    { href: `${base}/requirements`, label: "Required documents", permission: "document.view" },
  ].filter((link) => can(link.permission));
}
