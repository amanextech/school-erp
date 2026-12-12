"use client";

import Link from "next/link";
import type { ReactNode } from "react";

import { LegalFooter } from "@/components/legal/legal-footer";
import { HeaderFrame } from "@/components/platform/shell";
import { buttonClass } from "@/design-system";
import { homeFor } from "@/lib/api/auth";
import { INSTITUTIONAL_ENTRY } from "@/lib/entry";
import { SessionProvider, useSession } from "@/lib/session";

/** The frame for pages a signed-out visitor can open: sign in, register, recover. */
export function PublicShell({ children }: { children: ReactNode }) {
  return (
    <SessionProvider>
      <div data-theme="sky-ocean" className="flex min-h-screen flex-1 flex-col bg-canvas text-primary">
        <a
          href="#content"
          className="on-surface sr-only focus:not-sr-only focus:absolute focus:left-3 focus:top-3 focus:z-10 focus:rounded-control focus:bg-surface focus:px-3 focus:py-2 focus:shadow-soft"
        >
          Skip to content
        </a>
        <HeaderFrame subtitle={null} href="/" testId="public-header">
          <div className="ml-auto flex flex-wrap items-center justify-end gap-3 text-sm">
            <Entry />
          </div>
        </HeaderFrame>
        <main id="content" className="mx-auto w-full max-w-6xl flex-1 px-4 py-6 sm:px-6">
          {children}
        </main>
        <LegalFooter variant="public" openInNewTab />
      </div>
    </SessionProvider>
  );
}

function Entry() {
  const { status } = useSession();
  if (status.state === "ready") {
    return (
      <Link href={homeFor(status.me)} className="font-medium text-nav-text underline-offset-2 hover:underline">
        Open VEENAKSHARA
      </Link>
    );
  }
  return (
    <>
      <Link href={INSTITUTIONAL_ENTRY} className="font-medium text-nav-text underline-offset-2 hover:underline">
        Sign in
      </Link>
      <Link href="/register" className={buttonClass("accent")}>
        Create account
      </Link>
    </>
  );
}
