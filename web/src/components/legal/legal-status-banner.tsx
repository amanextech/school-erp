"use client";

import Link from "next/link";
import { usePathname } from "next/navigation";
import { useState } from "react";

import { ActionError, useAction } from "@/components/api-states";
import { Button, Checkbox, Notice, linkClass } from "@/design-system";
import { confirmAccountLegalAcceptances, type LegalAcceptanceIn } from "@/lib/api/legal";
import { useSession } from "@/lib/session";
import { useLegalStatusStore, useShared } from "@/lib/shared-data";

import { findLegalDocumentByCode } from "./legal-catalog";

/**
 * Non-blocking prompt for signed-in accounts when required legal documents are
 * unconfirmed or materially updated (PRIVACY-AND-DATA-PROTECTION.md §4.2).
 */
export function LegalStatusBanner() {
  const { status } = useSession();
  // The answer belongs to one account and sign-in; another never sees it.
  const account = status.state === "ready" ? `${status.me.user.id}:${status.me.session.id}` : "";
  const store = useLegalStatusStore();
  // Moving between screens asks again only once the held answer has gone stale.
  const resource = useShared(store, account, usePathname());
  const [checked, setChecked] = useState<Record<number, boolean>>({});
  const [confirmedOnce, setConfirmedOnce] = useState(false);
  const { pending, failure, run, clear } = useAction();

  if (resource.state !== "ready") return null;
  const pendingDocs = resource.data.documents.filter(
    (doc) => doc.action_required && doc.current_version !== null,
  );
  if (!resource.data.action_required || pendingDocs.length === 0) {
    return confirmedOnce ? (
      <div className="mb-4">
        <Notice tone="success">Your legal document confirmations are up to date.</Notice>
      </div>
    ) : null;
  }

  const selected: LegalAcceptanceIn[] = pendingDocs
    .filter((doc) => doc.current_version && checked[doc.current_version.id])
    .map((doc) => ({
      document_version_id: doc.current_version!.id,
      action: doc.action,
    }));

  async function submit() {
    if (selected.length === 0) return;
    clear();
    const res = await run(() => confirmAccountLegalAcceptances(selected));
    if (res?.ok) {
      setChecked({});
      setConfirmedOnce(true);
      await store.reload(account);
    }
  }

  return (
    <div className="mb-5" data-testid="legal-status-banner">
      <Notice tone="warning">
        <div className="space-y-3">
          <p className="font-medium text-heading">
            Legal document confirmation required
          </p>
          <p className="text-sm text-secondary">
            Please review and confirm the current legal documents below. You can still sign out,
            read legal pages, or submit data-rights requests at any time.
          </p>
          <div className="space-y-1">
            {pendingDocs.map((doc) => {
              const version = doc.current_version!;
              const meta = findLegalDocumentByCode(doc.document_code);
              const title = version.title || meta?.title || doc.document_code;
              const verb =
                doc.action === "ACCEPTED"
                  ? "I accept the"
                  : "I acknowledge that I have been shown the";
              return (
                <Checkbox
                  key={version.id}
                  checked={!!checked[version.id]}
                  onChange={(e) =>
                    setChecked((prev) => ({ ...prev, [version.id]: e.target.checked }))
                  }
                  hint={
                    doc.reason === "MATERIAL_CHANGE"
                      ? "Updated since your previous confirmation."
                      : undefined
                  }
                >
                  {verb}{" "}
                  {meta ? (
                    <Link
                      href={meta.href}
                      target="_blank"
                      rel="noopener noreferrer"
                      className={linkClass}
                    >
                      {title}
                    </Link>
                  ) : (
                    title
                  )}{" "}
                  ({version.version_label})
                </Checkbox>
              );
            })}
          </div>
          <ActionError failure={failure} />
          <div>
            <Button
              variant="primary"
              disabled={pending || selected.length === 0}
              onClick={() => void submit()}
            >
              {pending ? "Confirming…" : "Confirm selected"}
            </Button>
          </div>
        </div>
      </Notice>
    </div>
  );
}
