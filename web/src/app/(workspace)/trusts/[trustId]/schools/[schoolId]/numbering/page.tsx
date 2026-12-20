import type { Metadata } from "next";

import { SchoolNumberingSchemes } from "@/components/school-operations/numbering-schemes";
import { RequirePermission } from "@/components/trusts/require";

export const metadata: Metadata = { title: "Reference Numbering Schemes" };
export const instant = false;

export default function Page() {
  return (
    <RequirePermission codes={["numbering.view"]} schoolScoped>
      <SchoolNumberingSchemes />
    </RequirePermission>
  );
}
