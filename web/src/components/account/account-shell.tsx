"use client";

import { usePathname } from "next/navigation";
import type { ReactNode } from "react";

import { useInsideWorkspaceShell } from "@/components/dashboard/workspace-host";
import { PageHeading } from "@/components/platform/ui";
import { PageHeader, Tabs } from "@/design-system";

const TABS = [
  ["/account/security", "Password and security"],
  ["/account/contacts", "Email and mobile"],
  ["/account/sessions", "Sessions"],
  ["/account/privacy", "Privacy & data rights"],
] as const;

export function AccountShell({ children }: { children: ReactNode }) {
  const pathname = usePathname();
  const { inside: insideTrusteeShell } = useInsideWorkspaceShell();

  return (
    <div className={insideTrusteeShell ? "space-y-5" : "mx-auto max-w-4xl space-y-5"}>
      {insideTrusteeShell ? (
        <PageHeading
          title="My Account"
          description="Manage your password, contacts, active sessions, and privacy preferences."
        />
      ) : (
        <PageHeader title="My account" />
      )}
      <Tabs
        label="Account sections"
        items={TABS.map(([href, label]) => ({ href, label, current: pathname.startsWith(href) }))}
      />
      {children}
    </div>
  );
}
