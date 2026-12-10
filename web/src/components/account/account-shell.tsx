"use client";

import { usePathname } from "next/navigation";
import type { ReactNode } from "react";

import { PageHeader, Tabs } from "@/design-system";

const TABS = [
  ["/account/security", "Password and security"],
  ["/account/contacts", "Email and mobile"],
  ["/account/sessions", "Sessions"],
] as const;

export function AccountShell({ children }: { children: ReactNode }) {
  const pathname = usePathname();
  return (
    <div className="mx-auto max-w-4xl space-y-5">
      <PageHeader title="My account" />
      <Tabs
        label="Account sections"
        items={TABS.map(([href, label]) => ({ href, label, current: pathname.startsWith(href) }))}
      />
      {children}
    </div>
  );
}
