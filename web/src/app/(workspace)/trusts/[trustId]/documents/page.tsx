import type { Metadata } from "next";

import { RequirePermission } from "@/components/trusts/require";
import { TrustDocuments } from "@/components/trusts/trust-documents";

export const metadata: Metadata = { title: "Documents & compliance" };

// TrustShell renders this page only after the server authorizes the Trust.
export const instant = false;

export default function Page() {
  return (
    <RequirePermission codes={["trust_document.view"]}>
      <TrustDocuments />
    </RequirePermission>
  );
}
