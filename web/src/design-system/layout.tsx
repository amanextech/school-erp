import Link from "next/link";
import { useId, type ButtonHTMLAttributes, type ReactNode } from "react";

import { BrandIdentity } from "./brand";
import { linkClass } from "./button";

export type Theme = "sky-ocean" | "raven-teal";

/**
 * The page frame: application bar and main content. Presentation only; whoever
 * uses it decides what the navigation and account areas contain.
 */
export function AppShell({
  theme = "sky-ocean",
  brandHref = "/",
  brand,
  nav,
  account,
  footer,
  children,
}: {
  theme?: Theme;
  brandHref?: string;
  /** The product identity; by default the product name alone, with no institution. */
  brand?: ReactNode;
  nav?: ReactNode;
  account?: ReactNode;
  footer?: ReactNode;
  children: ReactNode;
}) {
  return (
    <div data-theme={theme} className="flex min-h-screen flex-1 flex-col bg-canvas text-primary">
      <a
        href="#content"
        className="on-surface sr-only focus:not-sr-only focus:absolute focus:left-3 focus:top-3 focus:z-10 focus:rounded-control focus:bg-surface focus:px-3 focus:py-2 focus:shadow-soft"
      >
        Skip to content
      </a>
      <header className="on-nav bg-nav text-nav-text">
        <div className="mx-auto flex min-h-12 max-w-6xl flex-wrap items-center gap-x-6 px-4 sm:px-6">
          {brand ?? <BrandIdentity href={brandHref} />}
          {nav}
          {account && (
            <div className="ml-auto flex flex-wrap items-center justify-end gap-3 py-2 text-sm">
              {account}
            </div>
          )}
        </div>
      </header>
      <main id="content" className="mx-auto w-full max-w-6xl flex-1 px-4 py-6 sm:px-6">
        {children}
      </main>
      {footer}
    </div>
  );
}

/** The main navigation inside the application bar. */
export function MainNavigation({ items }: { items: { href: string; label: string; current: boolean }[] }) {
  return (
    <nav aria-label="Main" className="flex flex-wrap gap-x-1">
      {items.map((item) => (
        <Link
          key={item.href}
          href={item.href}
          aria-current={item.current ? "page" : undefined}
          className={`border-b-[3px] px-2.5 pb-2 pt-3 text-sm ${
            item.current
              ? "border-nav-indicator font-medium text-nav-text"
              : "border-transparent text-nav-muted hover:text-nav-text"
          }`}
        >
          {item.label}
        </Link>
      ))}
    </nav>
  );
}

export function NavButton(props: ButtonHTMLAttributes<HTMLButtonElement>) {
  return (
    <button
      type="button"
      className="rounded-control border border-nav-muted/40 px-3 py-1.5 font-medium transition-colors hover:bg-nav-hover disabled:opacity-50"
      {...props}
    />
  );
}

/** Section tabs. On phones they form a grid, so none is hidden off-screen. */
export function Tabs({
  label,
  items,
}: {
  label: string;
  items: { href: string; label: string; current: boolean }[];
}) {
  return (
    <nav
      aria-label={label}
      className="grid grid-cols-2 gap-x-1 border-b border-line min-[26rem]:grid-cols-3 sm:flex sm:flex-wrap"
    >
      {items.map((item) => (
        <Link
          key={item.href}
          href={item.href}
          aria-current={item.current ? "page" : undefined}
          className={`border-b-2 px-3 py-2.5 text-sm font-medium sm:whitespace-nowrap ${
            item.current
              ? "border-indicator text-heading"
              : "border-transparent text-secondary hover:text-heading"
          }`}
        >
          {item.label}
        </Link>
      ))}
    </nav>
  );
}

export function BackLink({ href, children }: { href: string; children: ReactNode }) {
  return (
    <Link href={href} className="inline-block text-sm text-link hover:underline">
      ← {children}
    </Link>
  );
}

const AccentRule = () => <span aria-hidden="true" className="block h-1 w-10 rounded-full bg-indicator" />;

/** The page's one top heading. */
export function PageHeader({
  title,
  description,
  actions,
  badge,
  accent,
}: {
  title: string;
  description?: ReactNode;
  actions?: ReactNode;
  /** Shown beside the title, for example a record's status. */
  badge?: ReactNode;
  accent?: boolean;
}) {
  return (
    <div className="flex flex-wrap items-end justify-between gap-3">
      <div className="min-w-0">
        {accent && (
          <div className="mb-3">
            <AccentRule />
          </div>
        )}
        <div className="flex flex-wrap items-center gap-3">
          <h1 className="break-words text-xl font-semibold tracking-tight text-heading sm:text-2xl">
            {title}
          </h1>
          {badge}
        </div>
        {description && <p className="mt-1 max-w-2xl text-sm leading-6 text-secondary">{description}</p>}
      </div>
      {actions && <div className="flex flex-wrap items-center gap-2">{actions}</div>}
    </div>
  );
}

export function Section({
  title,
  description,
  actions,
  children,
}: {
  title: string;
  description?: ReactNode;
  actions?: ReactNode;
  children: ReactNode;
}) {
  const id = useId();
  return (
    <section aria-labelledby={id} className="space-y-3">
      <div className="flex flex-wrap items-end justify-between gap-3">
        <div className="min-w-0">
          <h2 id={id} className="break-words text-base font-semibold text-heading sm:text-lg">
            {title}
          </h2>
          {description && <p className="mt-0.5 max-w-2xl text-sm text-secondary">{description}</p>}
        </div>
        {actions && <div className="flex flex-wrap items-center gap-2">{actions}</div>}
      </div>
      {children}
    </section>
  );
}

const SURFACE = "on-surface rounded-card border border-line bg-surface shadow-soft";

export function Card({ title, children }: { title?: string; children: ReactNode }) {
  return (
    <div className={`${SURFACE} p-4 sm:p-6`}>
      {title && <h2 className="mb-3 font-semibold text-heading">{title}</h2>}
      {children}
    </div>
  );
}

/** A whole card that is one link. */
export function CardLink({ href, title, children }: { href: string; title: string; children: ReactNode }) {
  return (
    <Link href={href} className={`${SURFACE} block p-5 transition-colors hover:bg-surface-muted`}>
      <h2 className="font-semibold text-heading">{title}</h2>
      <p className="mt-1 text-sm text-secondary">{children}</p>
    </Link>
  );
}

/** A stand-alone message that is the page: sign-in, invitations. */
export function Panel({
  title,
  headingLevel: Heading = "h1",
  role,
  children,
}: {
  title: string;
  headingLevel?: "h1" | "h2";
  role?: "alert";
  children?: ReactNode;
}) {
  return (
    <div role={role} className={`${SURFACE} p-6`}>
      <AccentRule />
      <Heading className="mt-3 text-lg font-semibold text-heading">{title}</Heading>
      <div className="mt-2 space-y-4 text-sm leading-6 text-secondary">{children}</div>
    </div>
  );
}

export function StatCard({ label, value }: { label: string; value: ReactNode }) {
  return (
    <div className={`${SURFACE} px-4 py-3`}>
      <p className="text-xs font-medium text-secondary">{label}</p>
      <p className="mt-1 text-2xl font-semibold tabular-nums text-heading">{value}</p>
    </div>
  );
}

/** Labelled values, two across on wider screens. */
export function DetailList({ items }: { items: [label: string, value: ReactNode][] }) {
  return (
    <dl className="grid gap-4 text-sm sm:grid-cols-2">
      {items.map(([label, value]) => (
        <div key={label}>
          <dt className="text-xs font-medium text-secondary">{label}</dt>
          <dd className="mt-1 whitespace-pre-line break-words text-primary">
            {value || <span className="text-secondary">Not provided</span>}
          </dd>
        </div>
      ))}
    </dl>
  );
}

export function Disclosure({ summary, children }: { summary: string; children: ReactNode }) {
  return (
    <details className={`${SURFACE} p-4`}>
      <summary className={`cursor-pointer text-sm ${linkClass}`}>{summary}</summary>
      <div className="mt-3">{children}</div>
    </details>
  );
}
