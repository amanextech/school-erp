import type { Metadata } from "next";

import { AssistedRecovery } from "@/components/auth/assisted-recovery";

export const metadata: Metadata = { title: "Assisted account recovery", referrer: "no-referrer" };

// Rendered per visitor; nothing here is shared between people.
export const instant = false;

export default function Page() {
  return <AssistedRecovery />;
}
