import type { ReactNode } from "react";

import { linkClass } from "@/design-system";

const SAFE_URL = /^(?:https?:\/\/|mailto:|\/(?!\/))/i;

function isSafeHref(raw: string): boolean {
  const trimmed = raw.trim();
  return SAFE_URL.test(trimmed);
}

/**
 * Renders inline Markdown tokens (`**bold**`, `*italic*`, `` `code` ``, `[text](url)`)
 * strictly as React nodes. Raw HTML is never parsed or injected, and unsafe schemes
 * (`javascript:`, `vbscript:`, `data:`) are rendered as plain text.
 */
function renderInline(text: string): ReactNode[] {
  const nodes: ReactNode[] = [];
  const pattern = /(\*\*[^*]+\*\*|\*[^*]+\*|`[^`]+`|\[[^\]]+\]\([^)]+\))/g;
  let lastIndex = 0;
  let key = 0;

  for (const match of text.matchAll(pattern)) {
    const index = match.index ?? 0;
    if (index > lastIndex) {
      nodes.push(text.slice(lastIndex, index));
    }
    const token = match[0];
    if (token.startsWith("**") && token.endsWith("**")) {
      nodes.push(<strong key={key++}>{token.slice(2, -2)}</strong>);
    } else if (token.startsWith("*") && token.endsWith("*")) {
      nodes.push(<em key={key++}>{token.slice(1, -1)}</em>);
    } else if (token.startsWith("`") && token.endsWith("`")) {
      nodes.push(
        <code key={key++} className="rounded bg-surface-muted px-1 py-0.5 font-mono text-sm">
          {token.slice(1, -1)}
        </code>,
      );
    } else if (token.startsWith("[")) {
      const split = token.indexOf("](");
      const label = token.slice(1, split);
      const href = token.slice(split + 2, -1).trim();
      if (isSafeHref(href)) {
        const external = /^https?:\/\//i.test(href);
        nodes.push(
          <a
            key={key++}
            href={href}
            className={linkClass}
            {...(external ? { target: "_blank", rel: "noopener noreferrer" } : {})}
          >
            {label}
          </a>,
        );
      } else {
        nodes.push(`${label} (${href})`);
      }
    }
    lastIndex = index + token.length;
  }

  if (lastIndex < text.length) {
    nodes.push(text.slice(lastIndex));
  }
  return nodes;
}

/**
 * Text-only Markdown renderer for published legal documents (`content_format: text/markdown`).
 * Never uses `dangerouslySetInnerHTML` or interprets raw HTML.
 */
export function SafeMarkdown({
  content,
  skipTitleHeading,
}: {
  content: string;
  /** Omit a top-level `# Heading` matching the page title already rendered in PageHeader. */
  skipTitleHeading?: string;
}) {
  const lines = content.replaceAll("\r\n", "\n").split("\n");
  const blocks: ReactNode[] = [];
  let key = 0;
  let i = 0;

  while (i < lines.length) {
    const line = lines[i].trimEnd();
    const trimmed = line.trim();

    if (trimmed === "") {
      i++;
      continue;
    }

    if (/^(?:-{3,}|\*{3,})$/.test(trimmed)) {
      blocks.push(<hr key={key++} />);
      i++;
      continue;
    }

    if (trimmed.startsWith(">")) {
      const quoteLines: string[] = [];
      while (i < lines.length && lines[i].trim().startsWith(">")) {
        quoteLines.push(lines[i].trim().replace(/^>\s?/, ""));
        i++;
      }
      blocks.push(
        <blockquote
          key={key++}
          className="rounded-r-control border-l-4 border-brand-gold bg-surface-muted px-4 py-2.5 text-sm leading-6 text-secondary"
        >
          {renderInline(quoteLines.join(" "))}
        </blockquote>,
      );
      continue;
    }

    const heading = /^(#{1,4})\s+(.+)$/.exec(trimmed);
    if (heading) {
      const level = heading[1].length;
      const rawTitle = heading[2].trim();
      if (
        level === 1 &&
        skipTitleHeading &&
        rawTitle.toLowerCase() === skipTitleHeading.trim().toLowerCase()
      ) {
        i++;
        continue;
      }
      const body = renderInline(rawTitle);
      if (level <= 2) {
        blocks.push(<h2 key={key++}>{body}</h2>);
      } else {
        blocks.push(<h3 key={key++}>{body}</h3>);
      }
      i++;
      continue;
    }

    if (/^[-*]\s+/.test(trimmed)) {
      const items: ReactNode[] = [];
      while (i < lines.length && /^[-*]\s+/.test(lines[i].trim())) {
        items.push(<li key={items.length}>{renderInline(lines[i].trim().replace(/^[-*]\s+/, ""))}</li>);
        i++;
      }
      blocks.push(
        <ul key={key++} className="space-y-1.5">
          {items}
        </ul>,
      );
      continue;
    }

    if (/^\d+\.\s+/.test(trimmed)) {
      const items: ReactNode[] = [];
      while (i < lines.length && /^\d+\.\s+/.test(lines[i].trim())) {
        items.push(<li key={items.length}>{renderInline(lines[i].trim().replace(/^\d+\.\s+/, ""))}</li>);
        i++;
      }
      blocks.push(
        <ol key={key++} className="space-y-1.5 [&_li]:list-decimal">
          {items}
        </ol>,
      );
      continue;
    }

    const paragraph: string[] = [];
    while (
      i < lines.length &&
      lines[i].trim() !== "" &&
      !/^(#{1,4}|[-*]|\d+\.)\s+/.test(lines[i].trim()) &&
      !/^(?:-{3,}|\*{3,})$/.test(lines[i].trim()) &&
      !lines[i].trim().startsWith(">")
    ) {
      paragraph.push(lines[i].trim());
      i++;
    }
    blocks.push(<p key={key++}>{renderInline(paragraph.join(" "))}</p>);
  }

  return <>{blocks}</>;
}
