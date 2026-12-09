"use client";

import { useParams, usePathname } from "next/navigation";
import { createContext, useContext, type ReactNode } from "react";

import { ResourceView } from "@/components/api-states";
import { BackLink, PageHeader, StatusBadge, Tabs } from "@/design-system";
import { getOrganization, type Organization } from "@/lib/api/organizations";
import { useAccess } from "@/lib/session";
import { useResource } from "@/lib/use-resource";

type TrustContext = { trust: Organization; reload: () => Promise<void> };

const Context = createContext<TrustContext | null>(null);

export function useTrust(): TrustContext {
  const value = useContext(Context);
  if (!value) throw new Error("useTrust needs a TrustShell.");
  return value;
}

export const TrustProvider = Context.Provider;

/** Each section with the permissions needed to read it. */
const TABS: [path: string, label: string, needs: string[]][] = [
  ["", "Profile", []],
  ["/administrators", "Super Admins", ["role.view", "membership.view"]],
  ["/staff", "Staff", ["membership.view"]],
  ["/roles", "Roles", ["role.view"]],
  ["/assignments", "Role assignments", ["role.view"]],
];

/** Name, status and tabs for one Trust. Nothing shows until the server allows it. */
export function TrustShell({ children }: { children: ReactNode }) {
  const { trustId } = useParams<{ trustId: string }>();
  const pathname = usePathname();
  const id = Number(trustId);
  const { resource, reload, retry } = useResource(async () => {
    if (!Number.isSafeInteger(id) || id < 1) {
      return { ok: false, kind: "not_found", message: "This Trust address is not valid." };
    }
    return getOrganization(id);
  }, `trust-${trustId}`);
  const { can } = useAccess(id);
  const base = `/trusts/${trustId}`;

  return (
    <div className="space-y-5">
      <nav aria-label="Breadcrumb">
        <BackLink href="/trusts">All Trusts</BackLink>
      </nav>
      <ResourceView resource={resource} onRetry={retry} label="Loading Trust">
        {(trust) => (
          <Context.Provider key={trust.id} value={{ trust, reload }}>
            <PageHeader title={trust.display_name} badge={<StatusBadge status={trust.status} />} />
            <Tabs
              label="Trust sections"
              items={TABS.filter(([, , needs]) => needs.every((code) => can(code))).map(
                ([path, label]) => ({
                  href: `${base}${path}`,
                  label,
                  current: path ? pathname.startsWith(`${base}${path}`) : pathname === base,
                }),
              )}
            />
            {children}
          </Context.Provider>
        )}
      </ResourceView>
    </div>
  );
}
