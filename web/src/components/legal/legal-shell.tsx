"use client";

import { useSearchParams } from "next/navigation";
import { Suspense, type ReactNode } from "react";

import { HeaderFrame, PlatformFooter } from "@/components/platform/shell";
import { LEGAL_ORIGIN_PARAM, legalOrigin, legalReturn } from "@/lib/legal-return";
import { SessionProvider, useSession } from "@/lib/session";

const SUBTITLE = "Legal Policies & Notices";

function LegalShellFooter() {
  const searchParams = useSearchParams();
  const { status } = useSession();
  const me = status.state === "ready" ? status.me : null;
  const claimed = legalOrigin(searchParams.get(LEGAL_ORIGIN_PARAM));
  const ret = legalReturn(me, claimed);
  return <PlatformFooter subtitle={SUBTITLE} from={ret.origin} openInNewTab={false} />;
}

/**
 * Self-contained public frame for the seven legal document pages.
 * Uses the approved navy header and footer with same-tab legal navigation
 * (`openInNewTab={false}`), preserving trusted `from` context across legal tabs.
 */
export function LegalShell({ children }: { children: ReactNode }) {
  return (
    <SessionProvider>
      <div className="pa-root pa-legal-root" data-testid="legal-shell">
        <HeaderFrame subtitle={SUBTITLE} href="/legal/privacy-policy" testId="legal-header" />
        <main className="pa-main pa-legal-main" id="legal-main">
          {children}
        </main>
        <Suspense fallback={<PlatformFooter subtitle={SUBTITLE} from={null} openInNewTab={false} />}>
          <LegalShellFooter />
        </Suspense>
      </div>
    </SessionProvider>
  );
}
