"use client";

import { usePathname } from "next/navigation";
import { Suspense, type ReactNode } from "react";

import { SignInPanel } from "@/components/sign-in";
import { FailureState, useAction } from "@/components/api-states";
import { AppShell as Frame, LoadingState, MainNavigation, NavButton, Notice } from "@/design-system";
import { SessionProvider, useAccess, useSession } from "@/lib/session";

/** The frame every signed-in module sits in. */
export function AppShell({ children }: { children: ReactNode }) {
  return (
    <SessionProvider>
      <Frame
        nav={
          <Suspense>
            <MainNav />
          </Suspense>
        }
        account={<Account />}
      >
        {children}
      </Frame>
    </SessionProvider>
  );
}

/** Only the areas the signed-in account can use. Tenant and platform work are separate. */
function MainNav() {
  const pathname = usePathname();
  const { me, isPlatformOperator, isPlatformOwner } = useAccess();
  if (!me) return null;

  // A person who belongs only to a standalone school is not shown "Trusts".
  const onlySchools =
    me.memberships.length > 0 && me.memberships.every((m) => m.organization_type === "STANDALONE_SCHOOL");
  const items = [
    ...(isPlatformOperator ? [] : [["/trusts", onlySchools ? "My school" : "Organizations"]]),
    ...(isPlatformOwner
      ? [
          ["/trusts/new", "Register Trust"],
          ["/trusts/onboard-school", "Onboard school"],
          ["/trusts/platform", "Platform administration"],
        ]
      : []),
    ["/account", "My account"],
  ];
  const current = (href: string) =>
    href === "/trusts"
      ? pathname === href || /^\/trusts\/\d/.test(pathname)
      : pathname.startsWith(href);

  return (
    <MainNavigation
      items={items.map(([href, label]) => ({ href, label, current: current(href) }))}
    />
  );
}

function Account() {
  const { status, signOut } = useSession();
  const { pending, failure, run } = useAction();
  if (status.state !== "ready") return null;

  return (
    <>
      <span className="max-w-56 truncate text-nav-muted">
        {status.me.user.login_email ?? status.me.user.username ?? "Signed in"}
      </span>
      <NavButton disabled={pending} onClick={() => void run(signOut)}>
        {pending ? "Signing out…" : "Sign out"}
      </NavButton>
      {failure && (
        <span role="alert" className="basis-full text-right text-nav-muted">
          Sign-out failed: you are still signed in. {failure.message}
        </span>
      )}
    </>
  );
}

/** Reads the address only once the browser knows the visitor is signed out. */
function SignInHere({ onRetry }: { onRetry: () => void }) {
  return <SignInPanel next={usePathname()} onRetry={onRetry} />;
}

/**
 * Renders a signed-in area only for a signed-in user. When the session ends, the
 * screens and the records on them are removed.
 */
export function SessionGate({ children }: { children: ReactNode }) {
  const { status, retry } = useSession();

  if (status.state === "loading") return <LoadingState label="Checking your sign-in" />;
  if (status.state === "unavailable") {
    return <FailureState failure={status.failure} onRetry={retry} />;
  }
  if (status.state === "signed_out") {
    return (
      <div className="mx-auto max-w-xl space-y-3">
        {status.byUser && <Notice tone="success">You have signed out.</Notice>}
        <SignInHere onRetry={retry} />
      </div>
    );
  }
  // Keyed by user: nothing one account typed or loaded carries over to another.
  return <div key={status.me.user.id}>{children}</div>;
}
