import type { Metadata } from "next";

import { PlatformArea } from "@/components/platform/gate";
import { AuditLogs } from "@/components/platform/pages/governance";

export const metadata: Metadata = { title: "Audit Logs · Platform Administration" };

/** PLATFORM-ADMIN-UI-013 Page 11 — Audit Logs & Security. Gated in the page, never in the layout. */
export default function Page() {
  return (
    <PlatformArea>
      <AuditLogs />
    </PlatformArea>
  );
}
