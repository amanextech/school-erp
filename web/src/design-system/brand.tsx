import Image from "next/image";
import Link from "next/link";

/**
 * VEENAKSHARA product identity (docs/BRAND-GUIDELINES.md). The artwork files in
 * public/brand are the approved master and its derivatives: show them, never redraw them.
 */

export const BRAND_NAME = "VEENAKSHARA";

const LOGO = { src: "/brand/veenakshara-logo.svg", width: 1254, height: 1254 } as const;
// The emblem keeps the artwork's own proportions (viewBox 778 × 687).
const EMBLEM = { src: "/brand/veenakshara-emblem.svg", width: 778, height: 687 } as const;

/** The full approved bilingual logo, for sign-in and other brand-focused screens. */
export function BrandLogo({ className = "", priority = false }: { className?: string; priority?: boolean }) {
  return (
    <Image
      {...LOGO}
      alt="VEENAKSHARA — वीणाक्षर"
      priority={priority}
      className={`h-auto ${className}`}
    />
  );
}

/**
 * The emblem alone (veena, pen nib, open book and lotus), for compact places. Decorative
 * by default: beside the written product name it would only be announced twice.
 */
export function BrandEmblem({ className = "", label }: { className?: string; label?: string }) {
  return <Image {...EMBLEM} alt={label ?? ""} className={`h-auto ${className}`} />;
}

/**
 * Emblem, product name and, below it, the institution being worked in. `context` is
 * shown exactly as given; callers pass only a name the server reported for this user.
 */
export function BrandIdentity({ href = "/", context }: { href?: string; context?: string | null }) {
  return (
    <Link
      href={href}
      data-testid="brand-identity"
      className="flex min-w-0 max-w-full items-center gap-3 rounded-control py-2"
    >
      {/* The navy in the artwork needs a light tile to stay visible on the application bar. */}
      <span className="flex size-11 shrink-0 items-center justify-center rounded-lg bg-surface p-1 shadow-soft">
        <BrandEmblem className="w-full" />
      </span>
      <span className="flex min-w-0 flex-col leading-tight">
        <span className="text-[0.95rem] font-bold uppercase tracking-[0.08em]">
          {BRAND_NAME}
          {/* Read as "VEENAKSHARA, <institution>" by assistive technology. */}
          {context && <span className="sr-only">, </span>}
        </span>
        {context && (
          <span
            data-testid="brand-context"
            title={context}
            className="max-w-[13rem] truncate text-xs font-normal text-nav-muted min-[26rem]:max-w-[16rem] sm:max-w-[20rem]"
          >
            {context}
          </span>
        )}
      </span>
    </Link>
  );
}
