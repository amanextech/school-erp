"use client";

import { useSearchParams } from "next/navigation";
import { Suspense, type ReactNode } from "react";

import { HeaderFrame, PlatformFooter } from "@/components/platform/shell";
import { LEGAL_ORIGIN_PARAM, legalOrigin, legalReturn, type LegalReturn } from "@/lib/legal-return";
import { SessionProvider, useSession } from "@/lib/session";

const SUBTITLE = "Legal Policies & Notices";

/**
 * GROUP-B-LEGAL-AND-UX-001: the frame of the seven public legal pages. It shares the
 * VEENAKSHARA identity (navy header and footer, emblem, English and Hindi names, orange
 * accents, full seven-link footer) but no application navigation: no sidebar, no operator
 * menu, no privileged action. The pages stay public; the session is read only to choose
 * where "Back" goes.
 */
export function LegalShell({ children }: { children: ReactNode }) {
  return (
    <SessionProvider>
      <div className="pa-root pa-legal-root" data-testid="legal-shell">
        <Suspense fallback={<HeaderFrame subtitle={SUBTITLE} href="/" testId="legal-header" />}>
          <LegalHeader />
        </Suspense>
        <main className="pa-main pa-legal-main" id="legal-main">
          {children}
        </main>
        <Suspense fallback={<PlatformFooter subtitle={SUBTITLE} from={null} />}>
          <LegalFooterBand />
        </Suspense>
      </div>
    </SessionProvider>
  );
}

/** The return destination for this reader, from the session and a validated origin. */
export function useLegalReturn(): LegalReturn {
  const params = useSearchParams();
  const { status } = useSession();
  return legalReturn(
    status.state === "ready" ? status.me : null,
    legalOrigin(params.get(LEGAL_ORIGIN_PARAM)),
  );
}

function LegalHeader() {
  const back = useLegalReturn();
  return <HeaderFrame subtitle={SUBTITLE} href={back.href} testId="legal-header" />;
}

function LegalFooterBand() {
  const back = useLegalReturn();
  return <PlatformFooter subtitle={SUBTITLE} from={back.origin} />;
}
