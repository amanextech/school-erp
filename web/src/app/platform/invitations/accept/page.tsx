import type { Metadata } from "next";

import { AppShell, SessionGate } from "@/components/app-shell";
import { AcceptOperatorInvitation } from "@/components/platform/pages/operators";

export const metadata: Metadata = {
  title: "Accept Platform Operator Invitation",
  referrer: "no-referrer",
};

export default function AcceptOperatorInvitationPage() {
  return (
    <AppShell>
      <SessionGate>
        <div className="pa-root" style={{ padding: "1.5rem" }}>
          <AcceptOperatorInvitation />
        </div>
      </SessionGate>
    </AppShell>
  );
}
