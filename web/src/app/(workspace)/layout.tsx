"use client";

import { Suspense, type ReactNode } from "react";

import { WorkspaceHost } from "@/components/dashboard/workspace-host";
import { SessionProvider } from "@/lib/session";

export default function WorkspaceLayout({ children }: { children: ReactNode }) {
  return (
    <SessionProvider>
      <Suspense>
        <WorkspaceHost>{children}</WorkspaceHost>
      </Suspense>
    </SessionProvider>
  );
}
