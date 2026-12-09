"use client"; // Error boundaries must be Client Components

import { AppShell, ErrorState } from "@/design-system";

/** The last resort for a screen that fails to draw. Shows no error details. */
export default function PageError({ retry }: { retry: () => void }) {
  return (
    <AppShell>
      <div className="mx-auto max-w-xl">
        <ErrorState title="Something went wrong" onRetry={() => retry()}>
          This page could not be shown. Nothing was changed by this message.
        </ErrorState>
      </div>
    </AppShell>
  );
}
