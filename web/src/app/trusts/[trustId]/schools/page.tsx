import type { Metadata } from "next";

import { Schools } from "@/components/trusts/schools";
import { RequirePermission } from "@/components/trusts/require";

export const metadata: Metadata = { title: "Schools · School ERP" };

// TrustShell renders this page only after the server authorizes the Trust.
export const instant = false;

export default function Page() {
  return (
    <RequirePermission codes={["school.view"]}>
      <Schools />
    </RequirePermission>
  );
}
