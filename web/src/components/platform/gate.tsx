"use client";

import Link from "next/link";
import { usePathname, useRouter } from "next/navigation";
import { Suspense, useEffect, type ReactNode } from "react";

import { FailureState } from "@/components/api-states";
import { LoadingState } from "@/design-system";
import { mayUseEntry, signInHref } from "@/lib/entry";
import { PLATFORM_OWNER, useSession } from "@/lib/session";

import { Callout, PageHeading, buttonProps } from "./ui";

/**
 * Page-level gate for every /platform/* page except the /platform entry itself
 * (PLATFORM-ADMIN-UI-013). A signed-out visitor is sent to the Platform Administration
 * sign-in at /platform and brought back afterwards; an account that is not an activated
 * platform operator is shown why, and no page content. The server still decides every
 * request: this only decides what the screen offers.
 */
export function PlatformArea({ children }: { children: ReactNode }) {
  return (
    <Suspense fallback={<LoadingState label="Checking your sign-in" />}>
      <AreaGate>{children}</AreaGate>
    </Suspense>
  );
}

function AreaGate({ children }: { children: ReactNode }) {
  const { status, retry } = useSession();
  const path = usePathname();
  const router = useRouter();
  const signedOut = status.state === "signed_out";
  const byUser = signedOut && status.byUser;

  useEffect(() => {
    // A sign-out the person chose is already on its way to /platform?signed_out=1.
    if (signedOut && !byUser) router.replace(signInHref(path));
  }, [signedOut, byUser, path, router]);

  if (status.state === "loading") return <LoadingState label="Checking your sign-in" />;
  if (status.state === "unavailable") {
    return <FailureState failure={status.failure} onRetry={retry} />;
  }
  if (status.state === "signed_out") return <LoadingState label="Returning to sign-in" />;
  if (!mayUseEntry("platform", status.me)) {
    return (
      <>
        <PageHeading title="Platform Administration" />
        <Callout tone="error" role="alert">
          Platform Administration is restricted to platform operators. Your account uses the
          institutional application.
        </Callout>
        <Link href="/" {...buttonProps("secondary")}>
          Go to the institutional application
        </Link>
      </>
    );
  }
  if (status.me.platform_activation_pending) return <ActivationPending />;
  // Keyed by user: nothing one account typed or loaded carries over to another.
  return <div key={status.me.user.id}>{children}</div>;
}

/** A platform account whose login email is not verified yet holds no platform authority. */
export function ActivationPending() {
  return (
    <>
      <PageHeading
        title="Platform Administration"
        description="Verify your platform email address before using operator capabilities."
      />
      <Callout tone="warning">
        Your platform operator account requires email verification before platform authority is
        active.
      </Callout>
      <Link href="/account/contacts" {...buttonProps("primary")}>
        Verify email address
      </Link>
    </>
  );
}

/** Owner-only actions (register a Trust, onboard a school) for any other operator. */
export function OwnerOnly({ roles, children, what }: { roles: string[]; children: ReactNode; what: string }) {
  if (roles.includes(PLATFORM_OWNER)) return <>{children}</>;
  return (
    <Callout tone="warning">
      Only a Platform Owner can {what}. Your active platform roles do not include it.
    </Callout>
  );
}
