"use client";

import { Suspense, type ReactNode } from "react";

import { ReauthPrompt } from "@/components/auth/reauth-prompt";
import { WorkspaceHost } from "@/components/dashboard/workspace-host";
import { SessionProvider } from "@/lib/session";
import { WorkspaceProvider } from "@/lib/workspace";

export default function WorkspaceLayout({ children }: { children: ReactNode }) {
  return (
    <SessionProvider>
      <ReauthPrompt />
      <Suspense>
        <WorkspaceProvider>
          <WorkspaceHost>{children}</WorkspaceHost>
        </WorkspaceProvider>
      </Suspense>
    </SessionProvider>
  );
}
