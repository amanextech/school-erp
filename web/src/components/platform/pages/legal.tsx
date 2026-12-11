"use client";

import Link from "next/link";
import { useState, type FormEvent } from "react";

import { ConfirmDialog, useAction } from "@/components/api-states";
import { PUBLIC_LEGAL_DOCUMENTS, type LegalFooterDocument } from "@/components/legal/legal-catalog";
import type { ApiResult } from "@/lib/api/client";
import {
  getPublicLegalDocumentVersions,
  listPublicLegalDocuments,
  type LegalVersionSummary,
} from "@/lib/api/legal";
import { SafeMarkdown } from "@/components/legal/safe-markdown";
import {
  createLegalDraft,
  discardLegalDraft,
  getAdminLegalVersion,
  legalAuthority,
  listAdminLegalDocuments,
  publishLegalVersion,
  type AdminLegalVersion,
} from "@/lib/api/platform-legal";
import { formatDate, formatDateTime } from "@/lib/format";
import { useSession } from "@/lib/session";
import { useResource } from "@/lib/use-resource";

import { Icon } from "../icons";
import { Badge, Callout, FailureCallout, Field, Loading, PageHeading, Panel, buttonProps } from "../ui";

/**
 * Page 9 — Legal Documents (/platform/legal), on the existing legal APIs.
 *
 * The active Platform Owner (GROUP-B-LEGAL-AND-UX-001) and operators holding the delegated
 * PLATFORM_LEGAL_EDITOR / PLATFORM_LEGAL_PUBLISHER roles read the library from
 * GET /platform/legal/documents (drafts included); the owner and editors draft and discard,
 * the owner and publishers publish. Anyone else sees the published editions from the public
 * legal API, read-only. The public /legal/<slug> pages remain the source shown to visitors.
 * A draft cannot be edited in place (the API has no update): it is revised as a new draft.
 */

interface Row {
  doc: LegalFooterDocument;
  current: { id: number; version_label: string; effective_from: string | null; published_at: string | null } | null;
  /** Every version (admin view) — drafts, published and discarded. */
  versions: AdminLegalVersion[] | null;
}

type Library = { admin: boolean; rows: Row[] };

const LANGUAGE = "en";

const newest = <T extends { published_at: string | null }>(items: T[]) =>
  [...items].sort((a, b) => (b.published_at ?? "").localeCompare(a.published_at ?? ""))[0] ?? null;

async function loadLibrary(admin: boolean): Promise<ApiResult<Library>> {
  if (admin) {
    const result = await listAdminLegalDocuments();
    if (!result.ok) return result;
    return {
      ok: true,
      data: {
        admin: true,
        rows: PUBLIC_LEGAL_DOCUMENTS.map((doc) => {
          const versions = result.data.items.find((d) => d.document_code === doc.code)?.versions ?? [];
          const published = versions.filter((v) => v.status === "PUBLISHED" && v.language === LANGUAGE);
          return { doc, current: newest(published), versions };
        }),
      },
    };
  }
  const result = await listPublicLegalDocuments();
  if (!result.ok) return result;
  return {
    ok: true,
    data: {
      admin: false,
      rows: PUBLIC_LEGAL_DOCUMENTS.map((doc) => {
        const found = result.data.items.find((d) => d.document_code === doc.code);
        const current =
          found?.current_versions.find((v) => v.language === LANGUAGE) ?? found?.current_versions[0] ?? null;
        return { doc, current, versions: null };
      }),
    },
  };
}

export function LegalDocuments() {
  const { status } = useSession();
  const roles = status.state === "ready" ? status.me.platform_roles : [];
  const { editor, publisher } = legalAuthority(roles);
  const admin = editor || publisher;
  const { resource, reload, retry } = useResource(() => loadLibrary(admin), admin ? "legal-admin" : "legal-public");
  const [selected, setSelected] = useState(PUBLIC_LEGAL_DOCUMENTS[0].code);
  const [search, setSearch] = useState("");

  return (
    <>
      <PageHeading
        title="Legal Documents"
        back={{ href: "/platform", label: "Back to Overview" }}
        description="Manage seven published documents, drafts, versions and publication controls."
      />
      {!admin && (
        <Callout tone="warning">
          Your platform roles do not include legal administration (Platform Owner, Legal Editor
          or Legal Publisher), so drafting and publishing are not offered here. The published
          editions below come from the public legal API.
        </Callout>
      )}
      {resource.state === "loading" && <Loading label="Loading legal documents" />}
      {resource.state === "failed" && <FailureCallout failure={resource.failure} onRetry={retry} />}
      {resource.state === "ready" && (
        <div className="pa-legal-grid">
          <Panel title="Legal Document Library" icon="legal">
            <Field label="Search documents">
              {(props) => (
                <input
                  {...props}
                  type="search"
                  placeholder="Filter by title"
                  value={search}
                  onChange={(event) => setSearch(event.target.value)}
                />
              )}
            </Field>
            <div role="list" aria-label="Legal documents">
              {resource.data.rows
                .filter((row) => row.doc.title.toLowerCase().includes(search.trim().toLowerCase()) || row.doc.label.toLowerCase().includes(search.trim().toLowerCase()))
                .map((row) => (
                  <div role="listitem" key={row.doc.code}>
                    <button
                      type="button"
                      className="pa-legal-row"
                      aria-pressed={row.doc.code === selected}
                      onClick={() => setSelected(row.doc.code)}
                    >
                      <Icon name="legal" tone="brown" />
                      <span>
                        <strong>{row.doc.label}</strong>
                        <small>{row.current ? `Version ${row.current.version_label}` : "No published version"}</small>
                      </span>
                      <DocBadge row={row} />
                    </button>
                  </div>
                ))}
            </div>
          </Panel>
          <SelectedDocument
            key={selected}
            row={resource.data.rows.find((row) => row.doc.code === selected) ?? resource.data.rows[0]}
            admin={resource.data.admin}
            editor={editor}
            publisher={publisher}
            onChanged={reload}
          />
        </div>
      )}
    </>
  );
}

function DocBadge({ row }: { row: Row }) {
  const drafts = row.versions?.filter((v) => v.status === "DRAFT").length ?? 0;
  if (drafts > 0) return <Badge tone="orange">Draft pending</Badge>;
  return row.current ? <Badge tone="green">Published</Badge> : <Badge tone="grey">Not published</Badge>;
}

type Mode = "summary" | "history" | "draft" | "publish";

function SelectedDocument({
  row,
  admin,
  editor,
  publisher,
  onChanged,
}: {
  row: Row;
  admin: boolean;
  editor: boolean;
  publisher: boolean;
  onChanged: () => void;
}) {
  const [mode, setMode] = useState<Mode>("summary");
  const drafts = row.versions?.filter((v) => v.status === "DRAFT") ?? [];

  return (
    <Panel title="Selected Document" icon="checklist" testId="legal-selected">
      <h3 style={{ margin: "0 0 8px", fontSize: 18 }}>{row.doc.title}</h3>
      <DocBadge row={row} />
      <dl className="pa-data-rows">
        <div>
          <dt>Current version</dt>
          <dd>{row.current?.version_label ?? "None published"}</dd>
        </div>
        <div>
          <dt>Effective from</dt>
          <dd>{row.current?.effective_from ? formatDate(row.current.effective_from) : "—"}</dd>
        </div>
        <div>
          <dt>Review process</dt>
          <dd>Draft → Review → Publish</dd>
        </div>
        <div>
          <dt>Audit history</dt>
          <dd>Versioned and preserved</dd>
        </div>
      </dl>
      <div className="pa-button-row">
        <button type="button" {...buttonProps("secondary")} onClick={() => setMode(mode === "history" ? "summary" : "history")} aria-expanded={mode === "history"}>
          <Icon name="history" size={16} />
          View History
        </button>
        <Link href={row.doc.href} {...buttonProps("secondary")}>
          Public page
        </Link>
        <button
          type="button"
          {...buttonProps("secondary")}
          disabled={!editor}
          title={editor ? undefined : "Requires Platform Owner or Legal Editor authority"}
          onClick={() => setMode("draft")}
        >
          <Icon name="pencil" size={16} />
          New Draft
        </button>
        <button
          type="button"
          {...buttonProps("primary")}
          disabled={!(admin && drafts.length > 0)}
          title={!admin ? "Requires legal administration authority" : drafts.length === 0 ? "No draft to review" : undefined}
          onClick={() => setMode("publish")}
        >
          <Icon name="check" size={16} />
          Review & Publish
        </button>
      </div>
      {!editor && !publisher && (
        <p className="pa-muted pa-tiny" style={{ marginTop: 10 }}>
          New Draft and Review & Publish require Platform Owner, Legal Editor or Legal Publisher
          authority.
        </p>
      )}
      {mode === "history" && <History row={row} />}
      {mode === "draft" && editor && (
        <DraftForm row={row} onCancel={() => setMode("summary")} onDone={() => { setMode("publish"); onChanged(); }} />
      )}
      {mode === "publish" && (
        <Drafts row={row} drafts={drafts} editor={editor} publisher={publisher} onChanged={onChanged} />
      )}
    </Panel>
  );
}

function History({ row }: { row: Row }) {
  // The admin library already holds every version; others read the public history.
  const { resource, retry } = useResource<LegalVersionSummary[] | AdminLegalVersion[]>(
    async () => {
      if (row.versions) return { ok: true, data: row.versions };
      const result = await getPublicLegalDocumentVersions(row.doc.code);
      return result.ok ? { ok: true, data: result.data.items } : result;
    },
    `history-${row.doc.code}`,
  );
  return (
    <div style={{ marginTop: 16 }} data-testid="legal-history">
      <h4 style={{ margin: "0 0 8px" }}>Version history</h4>
      {resource.state === "loading" && <Loading label="Loading history" />}
      {resource.state === "failed" && <FailureCallout failure={resource.failure} onRetry={retry} />}
      {resource.state === "ready" &&
        (resource.data.length === 0 ? (
          <p className="pa-muted">No versions yet.</p>
        ) : (
          <div className="pa-table-wrap">
            <table className="pa-table">
              <thead>
                <tr>
                  <th scope="col">Version</th>
                  <th scope="col">Status</th>
                  <th scope="col">Published</th>
                </tr>
              </thead>
              <tbody>
                {resource.data.map((version) => (
                  <tr key={version.id}>
                    <td>
                      {version.version_label}
                      <small>{version.language}{version.material_change ? " · material change" : ""}</small>
                    </td>
                    <td>{"status" in version ? version.status : "PUBLISHED"}</td>
                    <td>{version.published_at ? formatDateTime(version.published_at) : "—"}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        ))}
    </div>
  );
}

function DraftForm({
  row,
  onCancel,
  onDone,
  from,
}: {
  row: Row;
  onCancel: () => void;
  onDone: () => void;
  /** Revising an existing draft: its title and text start the new one. */
  from?: { title: string; content: string; material_change: boolean; version_label: string };
}) {
  const [values, setValues] = useState({
    version_label: "",
    title: from?.title ?? row.doc.title,
    content: from?.content ?? "",
    material_change: from?.material_change ?? false,
  });
  const [errors, setErrors] = useState<{ version_label?: string; title?: string; content?: string }>({});
  const { pending, failure, run } = useAction();

  async function submit(event: FormEvent) {
    event.preventDefault();
    const body = {
      version_label: values.version_label.trim(),
      title: values.title.trim(),
      content: values.content,
      language: LANGUAGE,
      material_change: values.material_change,
    };
    const problems = {
      version_label: body.version_label ? undefined : "Enter a version label, for example 1.1.",
      title: body.title ? undefined : "Enter the title.",
      content: body.content.trim() ? undefined : "Enter the document text (plain text or Markdown).",
    };
    setErrors(problems);
    if (problems.version_label || problems.title || problems.content) return;
    const result = await run(() => createLegalDraft(row.doc.code, body));
    if (result?.ok) onDone();
  }

  return (
    <form onSubmit={submit} noValidate style={{ marginTop: 16 }} data-testid="legal-draft-form">
      <h4 style={{ margin: "0 0 8px" }}>{from ? `Revise draft ${from.version_label}` : "New draft"}</h4>
      {from && (
        <p className="pa-muted pa-tiny">
          Saved as a new draft with its own version label. Draft {from.version_label} stays as it
          is until you discard it; nothing published is changed.
        </p>
      )}
      <Field label="Version label" required error={errors.version_label}>
        {(props) => <input {...props} maxLength={40} value={values.version_label} onChange={(e) => setValues({ ...values, version_label: e.target.value })} />}
      </Field>
      <Field label="Title" required error={errors.title}>
        {(props) => <input {...props} maxLength={200} value={values.title} onChange={(e) => setValues({ ...values, title: e.target.value })} />}
      </Field>
      <Field label="Text" required error={errors.content} hint="Plain text or Markdown. HTML is refused by the server.">
        {(props) => <textarea {...props} rows={8} value={values.content} onChange={(e) => setValues({ ...values, content: e.target.value })} />}
      </Field>
      <label className="pa-tiny" style={{ display: "flex", gap: 8, alignItems: "center", marginBottom: 12 }}>
        <input type="checkbox" checked={values.material_change} onChange={(e) => setValues({ ...values, material_change: e.target.checked })} />
        Material change (people are asked to accept it again)
      </label>
      {failure && <FailureCallout failure={failure} />}
      <div className="pa-button-row">
        <button type="submit" {...buttonProps("primary")} disabled={pending}>
          {pending ? "Saving…" : "Save draft"}
        </button>
        <button type="button" {...buttonProps("secondary")} onClick={onCancel}>
          Cancel
        </button>
      </div>
    </form>
  );
}

function Drafts({
  row,
  drafts,
  editor,
  publisher,
  onChanged,
}: {
  row: Row;
  drafts: AdminLegalVersion[];
  editor: boolean;
  publisher: boolean;
  onChanged: () => void;
}) {
  const [target, setTarget] = useState<{ version: AdminLegalVersion; action: "publish" | "discard" } | null>(null);
  const [reviewing, setReviewing] = useState<number | null>(null);
  const [revising, setRevising] = useState<(AdminLegalVersion & { content: string }) | null>(null);
  if (revising) {
    return (
      <DraftForm
        row={row}
        from={revising}
        onCancel={() => setRevising(null)}
        onDone={() => {
          setRevising(null);
          onChanged();
        }}
      />
    );
  }
  if (drafts.length === 0) return <p className="pa-muted" style={{ marginTop: 16 }}>No draft to review.</p>;
  return (
    <div style={{ marginTop: 16 }} className="pa-legal-drafts" data-testid="legal-drafts">
      <h4 style={{ margin: "0 0 8px" }}>Drafts awaiting review</h4>
      <ul className="pa-settings-list">
        {drafts.map((draft) => (
          <li key={draft.id}>
            <span>
              <strong>
                {draft.title} · {draft.version_label}
              </strong>
              <small>
                Created {formatDateTime(draft.created_at)}
                {draft.material_change ? " · material change" : ""}
              </small>
            </span>
            <button
              type="button"
              {...buttonProps("secondary")}
              aria-expanded={reviewing === draft.id}
              onClick={() => setReviewing(reviewing === draft.id ? null : draft.id)}
            >
              {reviewing === draft.id ? "Hide text" : "Review text"}
            </button>
            {publisher && (
              <button type="button" {...buttonProps("primary")} onClick={() => setTarget({ version: draft, action: "publish" })}>
                Publish
              </button>
            )}
            {editor && (
              <button type="button" {...buttonProps("danger")} onClick={() => setTarget({ version: draft, action: "discard" })}>
                Discard
              </button>
            )}
            {reviewing === draft.id && (
              <DraftReview
                version={draft}
                editor={editor}
                onRevise={(full) => {
                  setReviewing(null);
                  setRevising(full);
                }}
              />
            )}
          </li>
        ))}
      </ul>
      {target && (
        <ConfirmDialog
          title={target.action === "publish" ? `Publish ${target.version.version_label}?` : `Discard draft ${target.version.version_label}?`}
          confirmLabel={target.action === "publish" ? "Publish now" : "Discard draft"}
          danger={target.action === "discard"}
          forbidden={
            target.action === "publish"
              ? "Publishing requires Platform Owner or Legal Publisher authority."
              : "Discarding requires Platform Owner or Legal Editor authority."
          }
          // The version comes from the library just read; a newer change is reported, not overwritten.
          action={() =>
            target.action === "publish"
              ? publishLegalVersion(target.version.id, { expected_row_version: target.version.row_version, effective_from: null })
              : discardLegalDraft(target.version.id, target.version.row_version)
          }
          onClose={() => setTarget(null)}
          onConflict={onChanged}
          onDone={() => {
            setTarget(null);
            onChanged();
          }}
        >
          {target.action === "publish" ? (
            <p>
              Publication is final and takes effect now. The previous edition stays in the
              version history; nothing is rewritten.
            </p>
          ) : (
            <p>The draft is marked discarded. Published editions are not affected.</p>
          )}
        </ConfirmDialog>
      )}
    </div>
  );
}

/** The full text of a draft, read from the server and shown as visitors would see it. */
function DraftReview({
  version,
  editor,
  onRevise,
}: {
  version: AdminLegalVersion;
  editor: boolean;
  onRevise: (full: AdminLegalVersion & { content: string }) => void;
}) {
  const { resource, retry } = useResource(() => getAdminLegalVersion(version.id), `legal-review-${version.id}-${version.row_version}`);
  return (
    <div className="pa-legal-review" data-testid="legal-draft-review">
      {resource.state === "loading" && <Loading label="Loading draft text" />}
      {resource.state === "failed" && <FailureCallout failure={resource.failure} onRetry={retry} />}
      {resource.state === "ready" && (
        <>
          <p className="pa-muted pa-tiny">
            Draft {resource.data.version_label} · {resource.data.title} · SHA-256{" "}
            {resource.data.content_sha256.slice(0, 12)}…
          </p>
          <div className="pa-legal-body pa-legal-review-text">
            <SafeMarkdown content={resource.data.content} skipTitleHeading={resource.data.title} />
          </div>
          {editor && (
            <button type="button" {...buttonProps("secondary")} onClick={() => onRevise(resource.data)}>
              <Icon name="pencil" size={16} />
              Revise as new draft
            </button>
          )}
        </>
      )}
    </div>
  );
}
