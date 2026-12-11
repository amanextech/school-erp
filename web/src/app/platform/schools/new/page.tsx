import type { Metadata } from "next";

import { PlatformArea } from "@/components/platform/gate";
import { OnboardSchoolWizard } from "@/components/platform/pages/onboarding";

export const metadata: Metadata = { title: "Onboard School · Platform Administration" };

/** PLATFORM-ADMIN-UI-013 Page 7 — Onboard Standalone School (three-step wizard). Gated in the page, never in the layout. */
export default function Page() {
  return (
    <PlatformArea>
      <OnboardSchoolWizard />
    </PlatformArea>
  );
}
