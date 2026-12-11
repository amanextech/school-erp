import type { Metadata } from "next";

import { PlatformEntry } from "@/components/auth/entry";
import { PlatformOverview } from "@/components/platform/pages/overview";

export const metadata: Metadata = { title: "Platform Administration" };

/**
 * Entry point A (AUTH-ROUTING-001-R2): Platform Administration sign-in for a signed-out
 * visitor; for a signed-in platform operator, Page 1 — Platform Overview
 * (PLATFORM-ADMIN-UI-013).
 */
export default function PlatformPage() {
  return (
    <PlatformEntry>
      <PlatformOverview />
    </PlatformEntry>
  );
}
