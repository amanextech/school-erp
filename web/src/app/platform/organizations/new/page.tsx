import type { Metadata } from "next";

import { PlatformArea } from "@/components/platform/gate";
import { RegisterTrustWizard } from "@/components/platform/pages/onboarding";

export const metadata: Metadata = { title: "Register Trust · Platform Administration" };

/** PLATFORM-ADMIN-UI-013 Page 4 — Register New Trust (three-step wizard). Gated in the page, never in the layout. */
export default function Page() {
  return (
    <PlatformArea>
      <RegisterTrustWizard />
    </PlatformArea>
  );
}
