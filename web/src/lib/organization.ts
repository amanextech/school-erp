import type { OrganizationType } from "./api/auth";

/** Plain names for the two kinds of organization. */
export const typeLabel = (type: OrganizationType | undefined) =>
  type === "STANDALONE_SCHOOL" ? "Standalone school" : "Trust";

/** A key that identifies one submission, so that sending it again cannot do it twice. */
export const newKey = () =>
  globalThis.crypto?.randomUUID?.() ?? `key-${Date.now()}-${Math.random().toString(36).slice(2)}`;
