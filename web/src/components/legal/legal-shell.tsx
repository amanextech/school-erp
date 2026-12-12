"use client";

import type { ReactNode } from "react";

import { HeaderFrame, PlatformFooter } from "@/components/platform/shell";
import { SessionProvider } from "@/lib/session";

const SUBTITLE = "Legal Policies & Notices";

/**
 * Self-contained public frame for the seven legal document pages.
 * Uses the approved navy header and footer with same-tab legal navigation
 * (`openInNewTab={false}`) and no Back CTA or workspace redirection.
 */
export function LegalShell({ children }: { children: ReactNode }) {
  return (
    <SessionProvider>
      <div className="pa-root pa-legal-root" data-testid="legal-shell">
        <HeaderFrame subtitle={SUBTITLE} href="/legal/privacy-policy" testId="legal-header" />
        <main className="pa-main pa-legal-main" id="legal-main">
          {children}
        </main>
        <PlatformFooter subtitle={SUBTITLE} from={null} openInNewTab={false} />
      </div>
    </SessionProvider>
  );
}
