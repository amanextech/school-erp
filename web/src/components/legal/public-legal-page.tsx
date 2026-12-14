"use client";

import { useSearchParams } from "next/navigation";
import { useCallback, useEffect, useState } from "react";

import { Select } from "@/design-system";
import {
  getPublicLegalDocument,
  getPublicLegalDocumentVersions,
  getPublicLegalVersion,
  type LegalVersion,
  type LegalVersionSummary,
} from "@/lib/api/legal";
import { formatDate } from "@/lib/format";
import { LEGAL_ORIGIN_PARAM, legalOrigin, legalReturn } from "@/lib/legal-return";
import { useSession } from "@/lib/session";

import type { LegalFooterDocument } from "./legal-catalog";
import { LegalPageLayout } from "./legal-page-layout";
import { SafeMarkdown } from "./safe-markdown";

type LoadState =
  | { status: "loading" }
  | { status: "unavailable" }
  | { status: "error"; message: string }
  | {
      status: "ready";
      version: LegalVersion;
      history: LegalVersionSummary[];
    };

/**
 * Fetches and renders a published public legal document from the backend API.
 *
 * - 404 (`not_found`) renders a neutral unavailable state ("This document is not currently available.").
 * - Network/server errors render a retryable error state, distinct from unpublished documents.
 * - Never embeds static policy text or exposes drafts/internal documents.
 */
export function PublicLegalPage({ document }: { document: LegalFooterDocument }) {
  const [state, setState] = useState<LoadState>({ status: "loading" });
  const searchParams = useSearchParams();
  const { status: sessionStatus } = useSession();
  const me = sessionStatus.state === "ready" ? sessionStatus.me : null;
  const hideBack = searchParams.get("context") === "register";
  const claimed = legalOrigin(searchParams.get(LEGAL_ORIGIN_PARAM));
  const ret = hideBack ? null : legalReturn(me, claimed);

  const load = useCallback(async () => {
    setState({ status: "loading" });
    const [currentResult, historyResult] = await Promise.all([
      getPublicLegalDocument(document.code),
      getPublicLegalDocumentVersions(document.code),
    ]);

    if (!currentResult.ok) {
      if (currentResult.kind === "not_found") {
        setState({ status: "unavailable" });
        return;
      }
      setState({ status: "error", message: currentResult.message });
      return;
    }

    const history = historyResult.ok ? historyResult.data.items : [];
    setState({
      status: "ready",
      version: currentResult.data,
      history,
    });
  }, [document.code]);

  useEffect(() => {
    let active = true;
    void (async () => {
      const [currentResult, historyResult] = await Promise.all([
        getPublicLegalDocument(document.code),
        getPublicLegalDocumentVersions(document.code),
      ]);
      if (!active) return;
      if (!currentResult.ok) {
        if (currentResult.kind === "not_found") {
          setState({ status: "unavailable" });
          return;
        }
        setState({ status: "error", message: currentResult.message });
        return;
      }
      setState({
        status: "ready",
        version: currentResult.data,
        history: historyResult.ok ? historyResult.data.items : [],
      });
    })();
    return () => {
      active = false;
    };
  }, [document.code]);

  async function selectVersion(versionId: number) {
    if (state.status !== "ready" || versionId === state.version.id) return;
    const history = state.history;
    setState({ status: "loading" });
    const res = await getPublicLegalVersion(versionId);
    if (!res.ok) {
      if (res.kind === "not_found") {
        setState({ status: "unavailable" });
        return;
      }
      setState({ status: "error", message: res.message });
      return;
    }
    setState({ status: "ready", version: res.data, history });
  }

  if (state.status === "loading") {
    return (
      <LegalPageLayout
        title={document.title}
        state="loading"
        backHref={ret?.href}
        backLabel={ret?.label}
      />
    );
  }

  if (state.status === "unavailable") {
    return (
      <LegalPageLayout
        title={document.title}
        state="unavailable"
        backHref={ret?.href}
        backLabel={ret?.label}
        unavailableTitle="Document not currently available"
        unavailableMessage="This document is not currently available."
      />
    );
  }

  if (state.status === "error") {
    return (
      <LegalPageLayout
        title={document.title}
        state="error"
        backHref={ret?.href}
        backLabel={ret?.label}
        errorMessage={state.message}
        onRetry={() => void load()}
      />
    );
  }

  const { version, history } = state;
  const versionSelector =
    history.length > 1 ? (
      <div className="flex items-center gap-2">
        <label htmlFor="legal-version-select" className="text-xs font-medium text-secondary">
          Version
        </label>
        <Select
          id="legal-version-select"
          value={String(version.id)}
          onChange={(e) => void selectVersion(Number(e.target.value))}
          className="w-auto py-1.5 text-xs"
        >
          {history.map((item) => (
            <option key={item.id} value={item.id}>
              {item.version_label} ({formatDate(item.effective_from)})
            </option>
          ))}
        </Select>
      </div>
    ) : undefined;

  return (
    <LegalPageLayout
      title={version.title}
      version={version.version_label}
      effectiveDate={formatDate(version.effective_from)}
      language={version.language}
      status="PUBLISHED"
      backHref={ret?.href}
      backLabel={ret?.label}
      aside={versionSelector}
    >
      <SafeMarkdown content={version.content} skipTitleHeading={version.title} />
    </LegalPageLayout>
  );
}
