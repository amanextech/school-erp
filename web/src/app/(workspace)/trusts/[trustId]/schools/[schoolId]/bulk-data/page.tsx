import type { Metadata } from "next";

import { BulkMasterData } from "@/components/school-operations/bulk-master-data";
import { RequirePermission } from "@/components/trusts/require";

export const metadata: Metadata = { title: "Bulk Master Data Import & Export" };
export const instant = false;

export default function Page() {
  return (
    <RequirePermission codes={["academic.view", "campus.view"]} schoolScoped>
      <BulkMasterData />
    </RequirePermission>
  );
}
