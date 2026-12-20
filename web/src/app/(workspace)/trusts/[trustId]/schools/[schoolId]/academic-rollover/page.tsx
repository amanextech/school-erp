import type { Metadata } from "next";

import { AcademicRollover } from "@/components/school-operations/academic-rollover";
import { RequirePermission } from "@/components/trusts/require";

export const metadata: Metadata = { title: "Academic Year Rollover" };
export const instant = false;

export default function Page() {
  return (
    <RequirePermission codes={["academic.view"]} schoolScoped>
      <AcademicRollover />
    </RequirePermission>
  );
}
