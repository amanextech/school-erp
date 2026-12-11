"use client";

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

import type { LegalFooterDocument } from "./legal-catalog";
import { LegalPageLayout } from "./legal-page-layout";
import { useLegalReturn } from "./legal-shell";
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
  // GROUP-B-LEGAL-AND-UX-001: Back goes where this reader came from (trusted context only).
  const back = useLegalReturn();
  const nav = { backHref: back.href, backLabel: back.label };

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
    return <LegalPageLayout {...nav} title={document.title} state="loading" />;
  }

  if (state.status === "unavailable") {
    return (
      <LegalPageLayout
        {...nav}
        title={document.title}
        state="unavailable"
        unavailableTitle="Document not currently available"
        unavailableMessage="This document is not currently available."
      />
    );
  }

  if (state.status === "error") {
    return (
      <LegalPageLayout
        {...nav}
        title={document.title}
        state="error"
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
      {...nav}
      title={version.title}
      version={version.version_label}
      effectiveDate={formatDate(version.effective_from)}
      language={version.language}
      status="PUBLISHED"
      aside={versionSelector}
    >
      <SafeMarkdown content={version.content} skipTitleHeading={version.title} />
    </LegalPageLayout>
  );
}
