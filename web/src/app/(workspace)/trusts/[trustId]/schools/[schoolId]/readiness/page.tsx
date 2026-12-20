import type { Metadata } from "next";

import { SchoolReadinessView } from "@/components/school-operations/school-readiness";
import { RequirePermission } from "@/components/trusts/require";

export const metadata: Metadata = { title: "School Setup Readiness" };
export const instant = false;

export default function Page() {
  return (
    <RequirePermission codes={["school.view"]} schoolScoped>
      <SchoolReadinessView />
    </RequirePermission>
  );
}
