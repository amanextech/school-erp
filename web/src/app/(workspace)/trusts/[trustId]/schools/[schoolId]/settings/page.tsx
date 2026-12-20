import type { Metadata } from "next";

import { SchoolSettings } from "@/components/school-settings/school-settings";
import { RequirePermission } from "@/components/trusts/require";

export const metadata: Metadata = { title: "School Settings" };

// TrustShell renders this page only after the server authorizes the Trust.
export const instant = false;

export default function Page() {
  return (
    <RequirePermission codes={["policy.view"]} schoolScoped>
      <SchoolSettings />
    </RequirePermission>
  );
}
