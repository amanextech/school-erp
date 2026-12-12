"use client";

import { useState } from "react";

import { Callout, NotAvailable, PageHeading, Panel, buttonProps } from "@/components/platform/ui";
import { Button } from "@/design-system";

const IS_DEV = process.env.NODE_ENV === "development";

type ProfileKey = "trustee" | "principal";

/**
 * Local development shortcuts that launch isolated Microsoft Edge profiles
 * for Trustee and Principal testing at `/` without disturbing the Platform Owner session.
 * Strictly limited to local development; never exposed in production builds.
 */
export default function PlatformLinksPage() {
  const [pending, setPending] = useState<ProfileKey | null>(null);
  const [notice, setNotice] = useState<{ tone: "success" | "error"; text: string } | null>(null);

  if (!IS_DEV) {
    return (
      <NotAvailable>
        Development links are restricted to local development environments.
      </NotAvailable>
    );
  }

  async function launch(profile: ProfileKey, label: string) {
    if (pending) return;
    setPending(profile);
    setNotice(null);
    try {
      const res = await fetch("/api/dev/launch-session", {
        method: "POST",
        credentials: "include",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ profile }),
      });
      const data = (await res.json().catch(() => null)) as { message?: string } | null;
      if (!res.ok) {
        setNotice({
          tone: "error",
          text: data?.message ?? `Could not launch ${label} window (HTTP ${res.status}).`,
        });
        return;
      }
      setNotice({
        tone: "success",
        text: `Opened independent ${label} browser window at http://127.0.0.1:3000/.`,
      });
    } catch {
      setNotice({
        tone: "error",
        text: "Could not reach the local development launcher.",
      });
    } finally {
      setPending(null);
    }
  }

  return (
    <div className="space-y-6">
      <PageHeading
        title="Links"
        description="Local development shortcuts to the institutional sign-in page."
      />

      <Panel title="Institutional Sign-In">
        <p className="pa-muted">
          Each shortcut opens an independent Microsoft Edge profile window at the institutional
          sign-in page without replacing your Platform Owner session.
        </p>

        {notice && (
          <div className="mt-3">
            <Callout tone={notice.tone} role="status">
              {notice.text}
            </Callout>
          </div>
        )}

        <div className="mt-4 flex flex-wrap gap-3">
          <Button
            variant="unstyled"
            {...buttonProps("primary")}
            disabled={pending !== null}
            onClick={() => void launch("trustee", "Trustee")}
          >
            {pending === "trustee" ? "Opening Trustee…" : "Login as Trustee"}
          </Button>
          <Button
            variant="unstyled"
            {...buttonProps("secondary")}
            disabled={pending !== null}
            onClick={() => void launch("principal", "Principal")}
          >
            {pending === "principal" ? "Opening Principal…" : "Login as Principal"}
          </Button>
        </div>
      </Panel>
    </div>
  );
}
