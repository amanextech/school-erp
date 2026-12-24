"use client";

/** The design system's states and dialogs, wired to this application's API results. */

import { useRef, useState, type ReactNode } from "react";

import { Button, ConfirmationDialog, ErrorState, LoadingState, Notice } from "@/design-system";
import type { ApiFailure, ApiResult } from "@/lib/api/client";
import { messageForCode } from "@/lib/api/messages";
import type { Resource } from "@/lib/use-resource";

const FAILURE_TITLES: Record<ApiFailure["kind"], string> = {
  unauthenticated: "Sign in required",
  forbidden: "You don’t have access to this",
  not_found: "Not found",
  conflict: "The record has changed",
  invalid: "Request not accepted",
  rate_limited: "Please wait a moment",
  unavailable: "Service unavailable",
  network: "Can’t reach the server",
  error: "Something went wrong",
};

export function FailureState({ failure, onRetry }: { failure: ApiFailure; onRetry: () => void }) {
  return (
    <ErrorState title={FAILURE_TITLES[failure.kind]} onRetry={onRetry}>
      {failure.message}
      {failure.correlationId && (
        <span className="mt-2 block text-xs">Reference: {failure.correlationId}</span>
      )}
    </ErrorState>
  );
}

export function ResourceView<T>({
  resource,
  onRetry,
  label,
  children,
}: {
  resource: Resource<T>;
  onRetry: () => void;
  label?: string;
  children: (data: T) => ReactNode;
}) {
  if (resource.state === "loading") return <LoadingState label={label} />;
  if (resource.state === "failed") {
    return <FailureState failure={resource.failure} onRetry={onRetry} />;
  }
  return <>{children(resource.data)}</>;
}

/**
 * One submission at a time. A second click while the first is in flight does
 * nothing, so a consequential action cannot be sent twice.
 */
export function useAction() {
  const [pending, setPending] = useState(false);
  const [failure, setFailure] = useState<ApiFailure | null>(null);
  const busy = useRef(false);

  async function run<T>(call: () => Promise<ApiResult<T>>): Promise<ApiResult<T> | null> {
    if (busy.current) return null;
    busy.current = true;
    setPending(true);
    setFailure(null);
    const result = await call();
    busy.current = false;
    setPending(false);
    if (!result.ok) setFailure(result);
    return result;
  }

  return { pending, failure, run, clear: () => setFailure(null) };
}

/** Refusals whose own message must not be replaced by a permission explanation. */
const SECURITY_CODES = [
  "CSRF_INVALID",
  "SESSION_CHANGED",
  "BOT_CHECK_REQUIRED",
  "BOT_CHECK_FAILED",
  "BOT_CHECK_UNAVAILABLE",
];

/** A failed action, with wording for the case where the server only says "no". */
export function ActionError({
  failure,
  forbidden,
  onReload,
}: {
  failure: ApiFailure | null;
  forbidden?: string;
  onReload?: () => void;
}) {
  if (!failure) return null;
  return (
    <Notice tone="error">
      {/* A refusal with wording of its own says more than the screen's general one. */}
      {failure.kind === "forbidden" && forbidden && !SECURITY_CODES.includes(failure.code ?? "") && !messageForCode(failure.code)
        ? forbidden
        : failure.message}
      {failure.correlationId && (
        <span className="mt-1 block text-xs">Reference: {failure.correlationId}</span>
      )}
      {failure.kind === "conflict" && onReload && (
        <Button className="mt-2 block" onClick={onReload}>
          Load the latest version
        </Button>
      )}
    </Notice>
  );
}

/** Explains a consequential action, then performs it once. */
export function ConfirmDialog<T>({
  title,
  confirmLabel,
  danger,
  children,
  action,
  forbidden,
  onDone,
  onClose,
  onConflict,
}: {
  title: string;
  confirmLabel: string;
  danger?: boolean;
  children: ReactNode;
  action: () => Promise<ApiResult<T>>;
  forbidden?: string;
  onDone: (data: T) => void;
  onClose: () => void;
  /** The record behind the dialog is out of date: refresh it. */
  onConflict?: () => void;
}) {
  const { pending, failure, run } = useAction();

  async function confirm() {
    const result = await run(action);
    if (result?.ok) onDone(result.data);
    else if (result?.kind === "conflict") onConflict?.();
  }

  return (
    <ConfirmationDialog
      title={title}
      confirmLabel={confirmLabel}
      cancelLabel={failure ? "Close" : "Cancel"}
      danger={danger}
      pending={pending}
      error={<ActionError failure={failure} forbidden={forbidden} />}
      onConfirm={() => void confirm()}
      onClose={onClose}
    >
      {children}
    </ConfirmationDialog>
  );
}
