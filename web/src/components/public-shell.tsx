"use client";

import Link from "next/link";
import type { ReactNode } from "react";

import { LegalFooter } from "@/components/legal/legal-footer";
import { AppShell as Frame, buttonClass } from "@/design-system";
import { homeFor } from "@/lib/api/auth";
import { INSTITUTIONAL_ENTRY } from "@/lib/entry";
import { SessionProvider, useSession } from "@/lib/session";

/** The frame for pages a signed-out visitor can open: sign in, register, recover. */
export function PublicShell({ children }: { children: ReactNode }) {
  return (
    <SessionProvider>
      <Frame account={<Entry />} footer={<LegalFooter variant="public" />}>
        {children}
      </Frame>
    </SessionProvider>
  );
}

function Entry() {
  const { status } = useSession();
  if (status.state === "ready") {
    return (
      <Link href={homeFor(status.me)} className="font-medium underline-offset-2 hover:underline">
        Open VEENAKSHARA
      </Link>
    );
  }
  return (
    <>
      <Link href={INSTITUTIONAL_ENTRY} className="font-medium underline-offset-2 hover:underline">
        Sign in
      </Link>
      <Link href="/register" className={buttonClass("accent")}>
        Create account
      </Link>
    </>
  );
}
