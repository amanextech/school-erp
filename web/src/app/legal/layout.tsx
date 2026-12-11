import type { ReactNode } from "react";

import { LegalShell } from "@/components/legal/legal-shell";

/** Public layout for the legal policy and notice pages (GROUP-B-LEGAL-AND-UX-001). */
export default function Layout({ children }: { children: ReactNode }) {
  return <LegalShell>{children}</LegalShell>;
}
