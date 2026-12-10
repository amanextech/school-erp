"use client";

import type { ReactNode } from "react";

import Link from "next/link";

import { EmptyState, linkClass } from "@/design-system";
import { useAccess } from "@/lib/session";

import { useTrust } from "./trust-shell";

const noAccess = (
  <EmptyState title="Not available to your account">
    Your permissions do not include this. Ask a Trust Super Administrator if you need it.
  </EmptyState>
);

/**
 * Render only when every permission is held for the whole Trust (or, with `anySchool`, for
 * the whole Trust or at least one school: the server then limits the records to those
 * schools); load nothing otherwise.
 */
export function RequirePermission({
  codes,
  anySchool = false,
  children,
}: {
  codes: string[];
  anySchool?: boolean;
  children: ReactNode;
}) {
  const { trust } = useTrust();
  const { can, canSomewhere } = useAccess(trust.id);
  const held = anySchool ? canSomewhere : (code: string) => can(code);
  return codes.every(held) ? <>{children}</> : noAccess;
}

export function RequirePlatformOwner({ children }: { children: ReactNode }) {
  const { isPlatformOwner, me } = useAccess();
  if (me?.platform_activation_pending) return <PlatformActivationPending />;
  return isPlatformOwner ? (
    <>{children}</>
  ) : (
    <EmptyState title="Not available to your account">
      Only a platform owner can register Trusts or change their status.
    </EmptyState>
  );
}

/** A platform account whose login email is not verified yet holds no platform authority. */
export function PlatformActivationPending() {
  return (
    <EmptyState title="Verify your email to activate platform access">
      Your platform account is signed in, but platform actions stay unavailable until you verify
      your login email.{" "}
      <Link href="/account/contacts" className={linkClass}>
        Verify your email
      </Link>
      .
    </EmptyState>
  );
}
