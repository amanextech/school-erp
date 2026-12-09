"use client";

import type { ReactNode } from "react";

import { EmptyState } from "@/design-system";
import { useAccess } from "@/lib/session";

import { useTrust } from "./trust-shell";

const noAccess = (
  <EmptyState title="Not available to your account">
    Your permissions do not include this. Ask a Trust Super Administrator if you need it.
  </EmptyState>
);

/** Render only when every permission is held for the whole Trust; load nothing otherwise. */
export function RequirePermission({ codes, children }: { codes: string[]; children: ReactNode }) {
  const { trust } = useTrust();
  const { can } = useAccess(trust.id);
  return codes.every((code) => can(code)) ? <>{children}</> : noAccess;
}

export function RequirePlatformOwner({ children }: { children: ReactNode }) {
  const { isPlatformOwner } = useAccess();
  return isPlatformOwner ? (
    <>{children}</>
  ) : (
    <EmptyState title="Not available to your account">
      Only a platform owner can register Trusts or change their status.
    </EmptyState>
  );
}
