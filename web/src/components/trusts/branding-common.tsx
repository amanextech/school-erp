"use client";

import { useEffect, useState } from "react";

import { LoadingState } from "@/design-system";
import { Badge } from "@/design-system";
import type { ApiResult } from "@/lib/api/client";
import type { LogoImage } from "@/lib/api/trust-branding";

import { dayLabel } from "./legal-common";

/** What the server accepts for a Trust logo (docs/FOUNDATION-API-REFERENCE.md, TRUST-019). */
export const LOGO_TYPES = ["image/png", "image/jpeg"] as const;
export const LOGO_TYPE_NAMES = "PNG or JPEG";
export const LOGO_MAX_BYTES = 5 * 1024 * 1024;
export const LOGO_RULES = `Accepted: ${LOGO_TYPE_NAMES}. Largest file: 5 MB. The file is checked on the server and its content must match its type.`;

export const formatSize = (n: number) => (n >= 1024 * 1024 ? `${(n / (1024 * 1024)).toFixed(1)} MB` : `${Math.max(1, Math.ceil(n / 1024))} KB`);
export const typeName = (media: string) => ({ "image/png": "PNG", "image/jpeg": "JPEG" })[media] ?? media;

/**
 * The state of one version, relative to the date the server reported. "In effect" is whichever
 * version the server's own effective-branding answer names; nothing is recalculated here.
 */
export type VersionState = "IN_EFFECT" | "SCHEDULED" | "ENDED" | "DRAFT" | "RETIRED";

export function versionState(p: { id: number; status: string; effective_from: string }, inEffectId: number | null, asOf: string | null): VersionState {
  if (p.status === "DRAFT") return "DRAFT";
  if (p.status === "RETIRED") return "RETIRED";
  if (p.id === inEffectId) return "IN_EFFECT";
  if (asOf && p.effective_from > asOf) return "SCHEDULED";
  return "ENDED";
}

const STATE: Record<VersionState, { label: string; tone: "green" | "blue" | "grey" | "amber" }> = {
  IN_EFFECT: { label: "In effect", tone: "green" },
  SCHEDULED: { label: "Scheduled", tone: "blue" },
  ENDED: { label: "Superseded", tone: "grey" },
  DRAFT: { label: "Draft", tone: "amber" },
  RETIRED: { label: "Retired", tone: "grey" },
};

export const stateLabel = (s: VersionState) => STATE[s].label;

export function StateBadge({ state }: { state: VersionState }) {
  return <Badge tone={STATE[state].tone}>{STATE[state].label}</Badge>;
}

export const period = (p: { effective_from: string; effective_to: string | null }) =>
  `${dayLabel(p.effective_from)} to ${p.effective_to ? dayLabel(p.effective_to) : "no end date"}`;

/** A colour chip with its code written beside it, so the colour is never the only signal. */
export function Swatch({ label, hex }: { label: string; hex: string | null }) {
  return (
    <span className="inline-flex items-center gap-2 text-sm">
      <span
        aria-hidden="true"
        className="inline-block size-5 rounded border border-line"
        style={hex ? { backgroundColor: hex } : undefined}
      />
      <span className="text-secondary">{label}:</span>
      <span className="font-medium text-heading">{hex ?? "Not set"}</span>
    </span>
  );
}

/**
 * A logo the server returned, shown from the downloaded bytes (never from a stored address).
 * A missing logo is an ordinary answer, not an error.
 */
export function LogoPreview({
  load,
  loadKey,
  alt,
  empty = "No logo is set.",
}: {
  load: () => Promise<ApiResult<LogoImage>>;
  loadKey: string;
  alt: string;
  empty?: string;
}) {
  const [state, setState] = useState<{ key: string; url: string | null; message: string | null } | null>(null);
  useEffect(() => {
    let cancelled = false;
    let created: string | null = null;
    void load().then((r) => {
      if (cancelled) return;
      if (r.ok) {
        created = URL.createObjectURL(r.data.blob);
        setState({ key: loadKey, url: created, message: null });
      } else {
        setState({ key: loadKey, url: null, message: r.kind === "not_found" ? empty : r.message });
      }
    });
    return () => {
      cancelled = true;
      if (created) URL.revokeObjectURL(created);
    };
    // The loader is replaced on every render; loadKey says when the logo to show has changed.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [loadKey]);

  if (!state || state.key !== loadKey) return <LoadingState label="Loading logo" />;
  if (!state.url) return <p className="text-sm text-secondary">{state.message}</p>;
  // eslint-disable-next-line @next/next/no-img-element
  return <img src={state.url} alt={alt} className="max-h-28 max-w-full object-contain" />;
}
