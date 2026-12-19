"use client";

import { useEffect, useId, useRef, type FormEvent, type ReactNode } from "react";

import { Button } from "./button";

/** The sections and page content around a control, read while it is still on the page. */
function landmarksAround(node: HTMLElement | null) {
  const around: HTMLElement[] = [];
  for (let at = node?.parentElement; at; at = at.parentElement) {
    if (at.matches("section, main")) around.push(at);
  }
  return around;
}

/**
 * Give the focus back to whatever opened the dialog. A confirmed action can take that control away
 * (a removed row, an "Activate" that no longer applies), at once or after a reload; the focus then
 * goes to the nearest section or the page content that is still there, never to nowhere.
 */
function returnFocus(opener: HTMLElement | null, around: HTMLElement[]) {
  if (!opener) return;
  const rescue = () => {
    if (opener.isConnected) return false;
    if (document.activeElement === null || document.activeElement === document.body) {
      const target = around.find((node) => node.isConnected) ?? document.querySelector("main");
      if (target) {
        if (!target.hasAttribute("tabindex")) target.tabIndex = -1;
        target.focus();
      }
    }
    return true;
  };
  opener.focus();
  if (rescue()) return;
  const watch = new MutationObserver(() => {
    if (rescue()) watch.disconnect();
  });
  watch.observe(document.body, { childList: true, subtree: true });
  setTimeout(() => watch.disconnect(), 10_000); // long enough for the reload that follows an action
}

/** A native modal dialog: focus is trapped and Escape closes it. One size for all. */
export function Dialog({
  title,
  onClose,
  children,
}: {
  title: string;
  onClose: () => void;
  children: ReactNode;
}) {
  const ref = useRef<HTMLDialogElement>(null);
  const titleId = useId();

  useEffect(() => {
    const dialog = ref.current;
    const opener = document.activeElement as HTMLElement | null;
    const around = landmarksAround(opener);
    if (dialog && !dialog.open) dialog.showModal();
    return () => {
      dialog?.close();
      returnFocus(opener, around);
    };
  }, []);

  return (
    <dialog
      ref={ref}
      aria-labelledby={titleId}
      onCancel={(event) => {
        event.preventDefault();
        onClose();
      }}
      className="on-surface m-auto max-h-[90dvh] w-[calc(100%-2rem)] max-w-lg overflow-y-auto rounded-card border border-line bg-surface p-5 text-left text-primary shadow-lifted backdrop:bg-scrim sm:p-6"
    >
      <h2 id={titleId} className="text-lg font-semibold text-heading">
        {title}
      </h2>
      <div className="mt-3 space-y-4">{children}</div>
    </dialog>
  );
}

/** A dialog holding a form, with the standard Cancel and submit buttons. */
export function FormDialog({
  title,
  submitLabel,
  cancelLabel = "Cancel",
  pending,
  danger,
  onSubmit,
  onClose,
  children,
}: {
  title: string;
  submitLabel: string;
  cancelLabel?: string;
  pending: boolean;
  danger?: boolean;
  onSubmit: () => void;
  onClose: () => void;
  children: ReactNode;
}) {
  return (
    <Dialog title={title} onClose={onClose}>
      <form
        noValidate
        className="space-y-4"
        onSubmit={(event: FormEvent) => {
          event.preventDefault();
          onSubmit();
        }}
      >
        {children}
        <div className="flex flex-wrap justify-end gap-2">
          <Button onClick={onClose} disabled={pending}>
            {cancelLabel}
          </Button>
          <Button type="submit" variant={danger ? "danger" : "primary"} disabled={pending}>
            {pending ? "Working…" : submitLabel}
          </Button>
        </div>
      </form>
    </Dialog>
  );
}

/** Explains a consequential action before it happens. */
export function ConfirmationDialog({
  title,
  confirmLabel,
  cancelLabel,
  danger,
  pending = false,
  error,
  onConfirm,
  onClose,
  children,
}: {
  title: string;
  confirmLabel: string;
  cancelLabel?: string;
  danger?: boolean;
  pending?: boolean;
  error?: ReactNode;
  onConfirm: () => void;
  onClose: () => void;
  children: ReactNode;
}) {
  return (
    <FormDialog
      title={title}
      submitLabel={confirmLabel}
      cancelLabel={cancelLabel}
      danger={danger}
      pending={pending}
      onSubmit={onConfirm}
      onClose={onClose}
    >
      <div className="space-y-2 text-sm leading-6 text-secondary">{children}</div>
      {error}
    </FormDialog>
  );
}
