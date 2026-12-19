import type { Metadata } from "next";

import { SchoolDocuments } from "@/components/school-compliance/school-documents";
import { RequirePermission } from "@/components/trusts/require";

export const metadata: Metadata = { title: "Compliance documents" };

// TrustShell renders this page only after the server authorizes the Trust.
export const instant = false;

export default function Page() {
  return (
    <RequirePermission codes={["document.view"]} schoolScoped>
      <SchoolDocuments />
    </RequirePermission>
  );
}
