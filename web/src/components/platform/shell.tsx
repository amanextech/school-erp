"use client";

import "./platform.css";

import Image from "next/image";
import Link from "next/link";
import { usePathname, useRouter } from "next/navigation";
import {
  Suspense,
  useCallback,
  useEffect,
  useState,
  useSyncExternalStore,
  type ReactNode,
} from "react";

import { useAction } from "@/components/api-states";
import { LEGAL_OWNER_NAME, PUBLIC_LEGAL_DOCUMENTS } from "@/components/legal/legal-catalog";
import type { Me } from "@/lib/api/auth";
import { signedOutHref } from "@/lib/entry";
import { SessionProvider, useSession } from "@/lib/session";

import { Icon, type IconName, type IconTone } from "./icons";

/**
 * PLATFORM-ADMIN-UI-013: the one shared Platform Administration frame (header, sidebar,
 * footer) for every /platform route.
 *
 * It always renders its page segment: sign-in and access gates live in the pages
 * (PlatformEntry / PlatformArea), so instant-navigation validation sees the whole route.
 * Navigation appears only for an activated platform operator; a signed-out visitor, or an
 * account that is not a platform operator, sees the brand, the page and the footer only.
 */
export function PlatformShell({ children }: { children: ReactNode }) {
  return (
    <SessionProvider>
      <div className="pa-root" data-testid="platform-shell">
        <Suspense fallback={<HeaderFrame />}>
          <Header />
        </Suspense>
        <div className="pa-body">
          <Suspense>
            <Sidebar />
          </Suspense>
          <main className="pa-main" id="platform-main">
            {children}
          </main>
        </div>
        <PlatformFooter />
      </div>
    </SessionProvider>
  );
}

/** The name an operator gave in their profile. Never derived from a username or email. */
export function displayName(me: Pick<Me, "user">): string | null {
  const name = [me.user.first_name, me.user.last_name]
    .map((part) => part?.trim())
    .filter(Boolean)
    .join(" ");
  return name || null;
}

/** An activated platform operator: the only account that sees Platform navigation. */
function useOperator(): Me | null {
  const { status } = useSession();
  if (status.state !== "ready") return null;
  const me = status.me;
  return me.is_platform_operator && !me.platform_activation_pending ? me : null;
}

/** Sign out, then go to the account's own sign-in entry point, which confirms it. */
function useSignOut() {
  const { status, signOut } = useSession();
  const router = useRouter();
  const action = useAction();
  const me = status.state === "ready" ? status.me : null;
  const signOutHere = useCallback(() => {
    const entry = signedOutHref(me);
    return action.run(async () => {
      const result = await signOut();
      if (result.ok) router.replace(entry);
      return result;
    });
  }, [action, me, router, signOut]);
  return { pending: action.pending, failure: action.failure, signOutHere };
}

// ---------------------------------------------------------------- Brand and header

function Brand({
  footer = false,
  subtitle = "Platform Administration",
  href = "/platform",
}: {
  footer?: boolean;
  subtitle?: string;
  href?: string;
}) {
  const inner = (
    <>
      <span className="pa-logo">
        {/* The approved emblem, contained in a square tile: never stretched or cropped. */}
        <Image
          src="/brand/veenakshara-emblem.svg"
          width={778}
          height={687}
          alt={footer ? "VEENAKSHARA emblem" : ""}
          priority={!footer}
        />
      </span>
      <span className="pa-brand-text">
        <strong>VEENAKSHARA</strong>
        <span className="pa-hindi" lang="hi">
          वीणाक्षर
        </span>
        <small>{subtitle}</small>
      </span>
    </>
  );
  if (footer) return <div className="pa-footer-brand">{inner}</div>;
  return (
    <Link href={href} className="pa-brand" aria-label={`VEENAKSHARA ${subtitle} home`}>
      {inner}
    </Link>
  );
}

/**
 * The navy header band. GROUP-B-LEGAL-AND-UX-001: the public legal pages reuse it with their
 * own subtitle and home link, and never with Platform navigation.
 */
export function HeaderFrame({
  children,
  subtitle,
  href,
  testId = "platform-header",
}: {
  children?: ReactNode;
  subtitle?: string;
  href?: string;
  testId?: string;
}) {
  return (
    <header className="pa-top" data-testid={testId}>
      <Brand subtitle={subtitle} href={href} />
      {children}
    </header>
  );
}

export const TOP_NAV = [
  { href: "/platform", label: "Overview" },
  { href: "/platform/organizations", label: "Organizations" },
  { href: "/platform/schools", label: "Schools" },
  { href: "/platform/operators", label: "Operators" },
  { href: "/platform/legal", label: "Legal" },
] as const;

/** Whether `pathname` is in the section `href` names. Overview is the exact root only. */
export function inSection(pathname: string, href: string) {
  return href === "/platform"
    ? pathname === href
    : pathname === href || pathname.startsWith(`${href}/`);
}

function Header() {
  const pathname = usePathname();
  const me = useOperator();
  const { pending, failure, signOutHere } = useSignOut();
  if (!me) return <HeaderFrame />;
  const name = displayName(me);

  return (
    <HeaderFrame>
      <nav className="pa-topnav" aria-label="Platform shortcuts">
        {TOP_NAV.map((item) => (
          <Link
            key={item.href}
            href={item.href}
            aria-current={inSection(pathname, item.href) ? "page" : undefined}
          >
            {item.label}
          </Link>
        ))}
      </nav>
      <div className="pa-profile">
        <span className="pa-profile-icon">
          <Icon name="account" size={20} />
        </span>
        {/* Profile display name only; the login email or username is never shown here. */}
        <strong data-testid="operator-display-name" title={name ?? undefined}>
          {name ?? "Platform Operator"}
        </strong>
        <button
          type="button"
          className="pa-signout"
          disabled={pending}
          onClick={() => void signOutHere()}
        >
          <Icon name="signOut" size={16} />
          <span className="pa-signout-label">{pending ? "Signing out…" : "Sign Out"}</span>
        </button>
      </div>
      {failure && (
        <p role="alert" className="pa-signout-error">
          Sign-out failed: you are still signed in. {failure.message}
        </p>
      )}
    </HeaderFrame>
  );
}

// ---------------------------------------------------------------- Sidebar

interface SideItem {
  href: string;
  label: string;
  icon: IconName;
  tone: IconTone;
}

export const SIDE_NAV: { heading: string; items: SideItem[] }[] = [
  {
    heading: "PLATFORM",
    items: [
      { href: "/platform", label: "Overview", icon: "overview", tone: "orange" },
      { href: "/platform/organizations", label: "Organizations", icon: "organizations", tone: "purple" },
      { href: "/platform/schools", label: "Schools", icon: "schools", tone: "blue" },
      { href: "/platform/operators", label: "Platform Operators", icon: "operators", tone: "teal" },
    ],
  },
  {
    heading: "GOVERNANCE",
    items: [
      { href: "/platform/legal", label: "Legal Documents", icon: "legal", tone: "brown" },
      { href: "/platform/support", label: "Support Access", icon: "support", tone: "green" },
      { href: "/platform/audit", label: "Audit Logs", icon: "audit", tone: "indigo" },
    ],
  },
  {
    heading: "SYSTEM",
    items: [
      { href: "/platform/settings", label: "Configuration", icon: "settings", tone: "purple" },
      { href: "/platform/account", label: "My Account", icon: "account", tone: "cyan" },
    ],
  },
];

/**
 * Collapsed or expanded, kept for this browser session only (sessionStorage): no
 * server or database state. Shared by every Platform page through this store.
 */
const SIDEBAR_KEY = "veenakshara-platform-sidebar-collapsed";
const sidebarListeners = new Set<() => void>();
const sidebarStore = {
  read(): boolean {
    try {
      return window.sessionStorage.getItem(SIDEBAR_KEY) === "true";
    } catch {
      return false; // Storage can be refused; collapsing still works for this page.
    }
  },
  write(collapsed: boolean) {
    try {
      window.sessionStorage.setItem(SIDEBAR_KEY, String(collapsed));
    } catch {
      /* Collapse still works without persistence. */
    }
    memory = collapsed;
    sidebarListeners.forEach((listener) => listener());
  },
  subscribe(listener: () => void) {
    sidebarListeners.add(listener);
    return () => sidebarListeners.delete(listener);
  },
};
let memory: boolean | null = null;
const readCollapsed = () => memory ?? (memory = sidebarStore.read());

const NARROW = "(max-width: 840px)";

/** Whether the sidebar is an icon rail whose toggle opens a drawer (narrow screens). */
function useNarrow() {
  return useSyncExternalStore(
    (listener) => {
      const query = window.matchMedia?.(NARROW);
      query?.addEventListener("change", listener);
      return () => query?.removeEventListener("change", listener);
    },
    () => window.matchMedia?.(NARROW).matches ?? false,
    () => false,
  );
}

function Sidebar() {
  const pathname = usePathname();
  const me = useOperator();
  const collapsed = useSyncExternalStore(sidebarStore.subscribe, readCollapsed, () => false);
  const [drawer, setDrawer] = useState(false);
  const narrow = useNarrow();
  const { pending, signOutHere } = useSignOut();

  // The drawer closes on navigation and with Escape.
  const [shownFor, setShownFor] = useState(pathname);
  if (shownFor !== pathname) {
    setShownFor(pathname);
    setDrawer(false);
  }
  useEffect(() => {
    if (!drawer) return;
    const onKey = (event: KeyboardEvent) => {
      if (event.key === "Escape") setDrawer(false);
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [drawer]);

  if (!me) return null;

  function toggle() {
    if (narrow) setDrawer((open) => !open);
    else sidebarStore.write(!collapsed);
  }

  const expandedLabel = narrow
    ? drawer
      ? "Close navigation"
      : "Open navigation"
    : collapsed
      ? "Expand sidebar"
      : "Collapse sidebar";

  return (
    <>
      <button
        type="button"
        className="pa-backdrop"
        data-open={drawer}
        aria-hidden={!drawer}
        tabIndex={-1}
        onClick={() => setDrawer(false)}
      />
      <aside
        className="pa-sidebar"
        data-testid="platform-sidebar"
        data-collapsed={collapsed}
        data-drawer={drawer ? "open" : "closed"}
        aria-label="Platform navigation"
      >
        <div className="pa-side-top">
          <strong className="pa-side-label">NAVIGATION</strong>
          <button
            type="button"
            className="pa-collapse"
            aria-label={expandedLabel}
            aria-expanded={narrow ? drawer : !collapsed}
            title={expandedLabel}
            onClick={toggle}
          >
            <Icon name={(narrow ? !drawer : collapsed) ? "expand" : "collapse"} size={20} tone="orange" />
          </button>
        </div>
        {SIDE_NAV.map((section) => (
          <nav key={section.heading} className="pa-nav-section" aria-label={section.heading.toLowerCase()}>
            <h2 className="pa-nav-heading">{section.heading}</h2>
            <ul className="pa-nav-list">
              {section.items.map((item) => (
                <li key={item.href}>
                  <Link
                    href={item.href}
                    className="pa-nav-link"
                    data-tip={item.label}
                    aria-label={item.label}
                    aria-current={inSection(pathname, item.href) ? "page" : undefined}
                  >
                    <Icon name={item.icon} tone={item.tone} />
                    <span className="pa-nav-label">{item.label}</span>
                  </Link>
                </li>
              ))}
              {section.heading === "SYSTEM" && (
                <li>
                  <button
                    type="button"
                    className="pa-nav-link"
                    data-tip="Sign Out"
                    aria-label="Sign Out"
                    disabled={pending}
                    onClick={() => void signOutHere()}
                  >
                    <Icon name="signOut" tone="red" />
                    <span className="pa-nav-label">{pending ? "Signing out…" : "Sign Out"}</span>
                  </button>
                </li>
              )}
            </ul>
          </nav>
        ))}
      </aside>
    </>
  );
}

// ---------------------------------------------------------------- Footer

const FALLBACK_YEAR = 2026;
const noSubscription = () => () => {};

/**
 * The one canonical Platform footer: brand left; seven legal links and attribution right.
 * `from` tells a legal page which application the reader came from (GROUP-B-LEGAL-AND-UX-001);
 * it is only ever one of the fixed values in lib/legal-return, never an address.
 */
export function PlatformFooter({
  subtitle,
  from = "platform",
}: {
  subtitle?: string;
  from?: string | null;
}) {
  const year = useSyncExternalStore(
    noSubscription,
    () => new Date().getFullYear(),
    () => FALLBACK_YEAR,
  );
  return (
    <footer className="pa-footer" data-testid="legal-footer" data-variant="platform">
      <Brand footer subtitle={subtitle} />
      <div className="pa-footer-content">
        <nav aria-label="Legal policies and notices" className="pa-footer-nav">
          <ul className="pa-legal-links" data-testid="platform-legal-links">
            {PUBLIC_LEGAL_DOCUMENTS.map((doc) => (
              <li key={doc.code}>
                <Link href={from ? `${doc.href}?from=${from}` : doc.href}>{doc.label}</Link>
              </li>
            ))}
          </ul>
        </nav>
        <p className="pa-footer-byline">VEENAKSHARA is a product of {LEGAL_OWNER_NAME}.</p>
        <p className="pa-footer-byline">
          © {year} {LEGAL_OWNER_NAME}. All rights reserved.
        </p>
      </div>
    </footer>
  );
}
