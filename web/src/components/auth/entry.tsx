"use client";

import Link from "next/link";
import { useRouter, useSearchParams } from "next/navigation";
import { Suspense, useEffect, type ReactNode } from "react";

import { FailureState } from "@/components/api-states";
import { LoadingState, Notice, PageHeader, buttonClass } from "@/design-system";
import { safeNext } from "@/lib/api/auth";
import { mayUseEntry, PLATFORM_ENTRY, SIGNED_OUT_PARAM } from "@/lib/entry";
import { useSession } from "@/lib/session";

import { Login } from "./login";

/**
 * AUTH-ROUTING-001-R2 entry points. Each renders, in place, the one shared sign-in form for
 * a signed-out visitor, and the right workspace (or a safe route to it) for a signed-in one.
 * These are page-level gates, so the layouts above them always render their page segment.
 */

function SignIn({ context }: { context: "institutional" | "platform" }) {
  // useSearchParams (inside Login) reads the address: keep it behind its own boundary.
  return (
    <Suspense fallback={<LoadingState label="Loading sign-in" />}>
      <Login context={context} />
    </Suspense>
  );
}

/** "/": institutional sign-in; signed-in institutional users continue to their workspace. */
export function InstitutionalEntry() {
  return (
    <Suspense fallback={<LoadingState label="Checking your sign-in" />}>
      <InstitutionalGate />
    </Suspense>
  );
}

function InstitutionalGate() {
  const { status, retry } = useSession();
  const router = useRouter();
  const requested = useSearchParams().get("next");
  const next = requested ? safeNext(requested, "/dashboard") : "/dashboard";
  const eligible = status.state === "ready" && mayUseEntry("institutional", status.me);

  useEffect(() => {
    if (eligible) router.replace(next);
  }, [eligible, next, router]);

  if (status.state === "loading" || eligible) {
    return <LoadingState label="Checking your sign-in" />;
  }
  if (status.state === "unavailable") {
    return <FailureState failure={status.failure} onRetry={retry} />;
  }
  if (status.state === "signed_out") return <SignIn context="institutional" />;

  // Already signed in as a platform operator: institutional screens hold nothing for this
  // account, and nothing here grants it institutional access.
  return (
    <div className="mx-auto max-w-xl space-y-4">
      <PageHeader
        accent
        title="Institutional Sign In"
        description="You are signed in with a Platform Administration account."
      />
      <Notice>
        Platform operator accounts do not use the institutional application. Continue in
        Platform Administration.
      </Notice>
      <Link href={PLATFORM_ENTRY} className={buttonClass("primary")}>
        Open Platform Administration
      </Link>
    </div>
  );
}

/**
 * "/platform": Platform Administration sign-in; signed-in platform operators get the
 * workspace (`children`). Nothing privileged renders before the session is known.
 */
export function PlatformEntry({ children }: { children: ReactNode }) {
  return (
    <Suspense fallback={<LoadingState label="Checking your sign-in" />}>
      <PlatformGate>{children}</PlatformGate>
    </Suspense>
  );
}

function PlatformGate({ children }: { children: ReactNode }) {
  const { status, retry } = useSession();
  const confirmed = useSearchParams().get(SIGNED_OUT_PARAM) === "1";

  if (status.state === "loading") return <LoadingState label="Checking your sign-in" />;
  if (status.state === "unavailable") {
    return <FailureState failure={status.failure} onRetry={retry} />;
  }
  if (status.state === "signed_out") {
    // A sign-out chosen here is on its way to the account's own entry point, which
    // confirms it; show no sign-in form meanwhile.
    if (status.byUser && !confirmed) return <LoadingState label="Returning to sign-in" />;
    return <SignIn context="platform" />;
  }
  if (!mayUseEntry("platform", status.me)) {
    return (
      <div className="mx-auto max-w-xl space-y-4">
        <PageHeader accent title="Platform Administration" />
        <Notice tone="error">
          Platform Administration is restricted to platform operators. Your account uses the
          institutional application.
        </Notice>
        <Link href="/" className={buttonClass("secondary")}>
          Go to the institutional application
        </Link>
      </div>
    );
  }
  // Keyed by user: nothing one account typed or loaded carries over to another.
  return <div key={status.me.user.id}>{children}</div>;
}
