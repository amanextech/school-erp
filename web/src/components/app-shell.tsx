"use client";

import { usePathname } from "next/navigation";
import { Suspense, type ReactNode } from "react";

import { SignInPanel } from "@/components/sign-in";
import { FailureState, useAction } from "@/components/api-states";
import {
  AppShell as Frame,
  BrandIdentity,
  LoadingState,
  MainNavigation,
  NavButton,
  Notice,
} from "@/design-system";
import type { Me } from "@/lib/api/auth";
import { SessionProvider, useAccess, useSession } from "@/lib/session";

/** The frame every signed-in module sits in. */
export function AppShell({ children }: { children: ReactNode }) {
  return (
    <SessionProvider>
      <Frame
        brand={
          <Suspense fallback={<BrandIdentity />}>
            <ContextBrand />
          </Suspense>
        }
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

/** The organization a page works in, as the address names it. */
const ORGANIZATION_PATH = /^\/trusts\/(\d+)(?:\/|$)/;

/**
 * The institution named under the product name. Only a name the server reported for this
 * signed-in user (an active membership in GET /auth/me) is shown; the number in the address
 * alone never names anything. An activated platform operator outside their own memberships
 * is in Platform Administration. Signed out, or with no organization chosen, nothing is named.
 */
export function brandContext(
  pathname: string,
  me: Pick<Me, "is_platform_operator" | "platform_activation_pending" | "memberships"> | null,
): string | null {
  if (!me) return null;
  const match = ORGANIZATION_PATH.exec(pathname);
  if (match) {
    const id = Number(match[1]);
    const membership = me.memberships.find(
      (item) => item.organization_id === id && item.membership_status === "ACTIVE",
    );
    if (membership) return membership.display_name;
  }
  if (me.is_platform_operator && !me.platform_activation_pending) return "Platform Administration";
  return null;
}

function ContextBrand() {
  const pathname = usePathname();
  const { me } = useAccess();
  return <BrandIdentity context={brandContext(pathname, me)} />;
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
