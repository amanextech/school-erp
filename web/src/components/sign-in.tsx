"use client";

import Link from "next/link";

import { Button, Panel, buttonClass } from "@/design-system";
import { signInHref } from "@/lib/entry";

/** Signed-out state for a private screen: a way to sign in, then back to this page. */
export function SignInPanel({
  next,
  onRetry,
  title = "Sign in required",
  headingLevel,
  newTab,
}: {
  next: string;
  onRetry: () => void;
  title?: string;
  headingLevel?: "h1" | "h2";
  /** Keep this page, and anything it holds only in memory, open while signing in. */
  newTab?: boolean;
}) {
  return (
    <Panel title={title} headingLevel={headingLevel} role="alert">
      <p>
        You are not signed in, or your session has ended. It can end when you sign out, when
        you sign in somewhere else and sign out there, after a long time without activity, or
        if your account is no longer available. Records are shown only to signed-in, authorised
        users.
      </p>
      <div className="flex flex-wrap gap-2">
        <Link
          href={signInHref(next)}
          className={buttonClass("primary")}
          {...(newTab && { target: "_blank", rel: "noopener" })}
        >
          {newTab ? "Sign in (opens a new tab)" : "Sign in"}
        </Link>
        <Button onClick={onRetry}>Check again</Button>
      </div>
      <p className="text-sm">
        New to VEENAKSHARA?{" "}
        <Link href="/register" className="font-medium text-link underline-offset-2 hover:underline">
          Create an account
        </Link>
      </p>
    </Panel>
  );
}
