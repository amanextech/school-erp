"use client";

/**
 * Which verification and recovery methods this deployment offers (GET /auth/capabilities).
 * Advisory: the server enforces every restriction itself. Until an answer arrives, and if
 * none does, no code or assisted method is offered; password sign-in never depends on it.
 */

import { getCapabilities } from "./api/auth";
import { assistedRecoveryEnabled } from "./api/recovery-cases";
import { useResource } from "./use-resource";

export interface Capabilities {
  loading: boolean;
  failed: boolean;
  /** Codes and links by email. */
  email: boolean;
  /** Codes by text message. SMS recovery is never offered, whatever this says. */
  mobile: boolean;
  /** Needs both the build setting and the server's. */
  assisted: boolean;
  retry: () => void;
}

export function useCapabilities(): Capabilities {
  const { resource, retry } = useResource(getCapabilities, "auth-capabilities");
  const data = resource.state === "ready" ? resource.data : null;
  return {
    loading: resource.state === "loading",
    failed: resource.state === "failed",
    email: data?.email_codes === true,
    mobile: data?.mobile_codes === true,
    assisted: assistedRecoveryEnabled() && data?.assisted_recovery === true,
    retry,
  };
}
