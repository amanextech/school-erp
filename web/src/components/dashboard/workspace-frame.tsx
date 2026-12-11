import Link from "next/link";
import type { ReactNode } from "react";

import { Badge } from "@/design-system";

export interface WorkspaceNavItem {
  label: string;
  href?: string;
  current?: boolean;
  /** Non-interactive future capability label (e.g. "Planned"). */
  statusLabel?: string;
}

export interface WorkspaceNavGroup {
  heading?: string;
  items: WorkspaceNavItem[];
}

/**
 * Compact left-sidebar + main-content frame for role-based landing workspaces.
 * Collapses cleanly above the main area on tablet and mobile without horizontal overflow.
 */
export function WorkspaceFrame({
  sidebarLabel,
  groups,
  children,
}: {
  sidebarLabel: string;
  groups: WorkspaceNavGroup[];
  children: ReactNode;
}) {
  return (
    <div className="grid gap-6 lg:grid-cols-[14rem_minmax(0,1fr)] lg:items-start">
      <aside
        aria-label={sidebarLabel}
        className="on-surface rounded-card border border-line bg-surface p-3 shadow-soft"
      >
        <nav aria-label={sidebarLabel} className="space-y-4">
          {groups.map((group, idx) => (
            <div key={group.heading ?? idx} className="space-y-1">
              {group.heading && (
                <p className="px-2.5 text-[0.6875rem] font-semibold uppercase tracking-[0.06em] text-secondary">
                  {group.heading}
                </p>
              )}
              <ul className="flex flex-wrap gap-1 lg:flex-col">
                {group.items.map((item) => (
                  <li key={item.label} className="lg:w-full">
                    {item.href ? (
                      <Link
                        href={item.href}
                        aria-current={item.current ? "page" : undefined}
                        className={`flex items-center justify-between gap-2 rounded-control border-l-[3px] px-2.5 py-2 text-sm transition-colors ${
                          item.current
                            ? "border-brand-gold bg-surface-muted font-semibold text-heading"
                            : "border-transparent text-primary hover:bg-surface-muted hover:text-heading"
                        }`}
                      >
                        <span className="truncate">{item.label}</span>
                      </Link>
                    ) : (
                      <span
                        aria-disabled="true"
                        className="flex items-center justify-between gap-2 rounded-control border-l-[3px] border-transparent px-2.5 py-1.5 text-sm text-secondary"
                      >
                        <span className="truncate">{item.label}</span>
                        {item.statusLabel && <Badge tone="grey">{item.statusLabel}</Badge>}
                      </span>
                    )}
                  </li>
                ))}
              </ul>
            </div>
          ))}
        </nav>
      </aside>

      <div className="min-w-0 space-y-6">{children}</div>
    </div>
  );
}
