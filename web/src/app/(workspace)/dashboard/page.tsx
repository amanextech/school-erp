import type { Metadata } from "next";

import { SessionGate } from "@/components/app-shell";
import { InstitutionalWorkspace } from "@/components/dashboard/institutional-workspace";

export const metadata: Metadata = { title: "Dashboard" };

export default function DashboardPage() {
  return (
    <SessionGate>
      <InstitutionalWorkspace />
    </SessionGate>
  );
}
