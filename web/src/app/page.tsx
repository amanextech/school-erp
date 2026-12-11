import type { Metadata } from "next";

import { InstitutionalEntry } from "@/components/auth/entry";
import { PublicShell } from "@/components/public-shell";

// The root layout's "%s · VEENAKSHARA" template does not apply to its own page segment.
export const metadata: Metadata = { title: { absolute: "Institutional Sign In · VEENAKSHARA" } };

/**
 * Entry point B (AUTH-ROUTING-001-R2): institutional sign-in. Signed-in institutional users
 * continue to /dashboard; the shared sign-in form is rendered here and at /platform only.
 */
export default function Home() {
  return (
    <PublicShell>
      <InstitutionalEntry />
    </PublicShell>
  );
}
