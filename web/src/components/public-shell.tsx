"use client";

import Link from "next/link";
import type { ReactNode } from "react";

import { AppShell as Frame, buttonClass } from "@/design-system";
import { SessionProvider, useSession } from "@/lib/session";

/** The frame for pages a signed-out visitor can open: sign in, register, recover. */
export function PublicShell({ children }: { children: ReactNode }) {
  return (
    <SessionProvider>
      <Frame account={<Entry />}>{children}</Frame>
    </SessionProvider>
  );
}

function Entry() {
  const { status } = useSession();
  if (status.state === "ready") {
    return (
      <Link href="/trusts" className="font-medium underline-offset-2 hover:underline">
        Open VEENAKSHARA
      </Link>
    );
  }
  return (
    <>
      <Link href="/login" className="font-medium underline-offset-2 hover:underline">
        Sign in
      </Link>
      <Link href="/register" className={buttonClass("accent")}>
        Create account
      </Link>
    </>
  );
}
