import type { Metadata } from "next";

import { LegalEntity } from "@/components/trusts/legal-entity";
import { RequirePermission } from "@/components/trusts/require";

export const metadata: Metadata = { title: "Legal entity & registration" };

// TrustShell renders this page only after the server authorizes the Trust.
export const instant = false;

export default function Page() {
  return (
    <RequirePermission codes={["trust_legal.view"]}>
      <LegalEntity />
    </RequirePermission>
  );
}
