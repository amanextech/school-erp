import { render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it, vi } from "vitest";

import Home from "@/app/page";
import { AppShell } from "@/components/app-shell";
import {
  PUBLIC_LEGAL_DOCUMENTS,
  findLegalDocumentBySlug,
} from "@/components/legal/legal-catalog";
import { LegalFooter } from "@/components/legal/legal-footer";
import { LegalPageLayout } from "@/components/legal/legal-page-layout";
import { PublicLegalPage } from "@/components/legal/public-legal-page";
import { SafeMarkdown } from "@/components/legal/safe-markdown";
import { PublicShell } from "@/components/public-shell";
import { listPublicLegalDocuments } from "@/lib/api/legal";

import { mockApi } from "../support/harness";

vi.mock("next/navigation", async () => (await import("../support/navigation")).nextNavigationMock);

describe("LegalFooter (UI-REGRESSION-001)", () => {
  it("renders approved navy footer with VEENAKSHARA logo, English/Devanagari branding, new-tab links, and copyright", () => {
    const year = new Date().getFullYear();
    render(<LegalFooter variant="public" />);

    const footer = screen.getByTestId("legal-footer");
    expect(footer.getAttribute("data-variant")).toBe("public");
    expect(footer.className).toContain("pa-footer");
    expect(footer.querySelector("img")).not.toBeNull();
    expect(footer.textContent).toContain("VEENAKSHARA");
    expect(footer.textContent).toContain("वीणाक्षर");
    expect(footer.textContent).not.toContain("Platform Administration");
    expect(footer.textContent).toContain("VEENAKSHARA is a product of AMANEX Tech Services LLP.");
    expect(footer.textContent).toContain(`© ${year} AMANEX Tech Services LLP. All rights reserved.`);

    const nav = within(footer).getByRole("navigation", { name: "Legal policies and notices" });
    const links = within(nav).getAllByRole("link");
    expect(links).toHaveLength(7);
    expect(links.map((l) => l.getAttribute("href"))).toEqual(
      PUBLIC_LEGAL_DOCUMENTS.map((doc) => doc.href),
    );
    for (const link of links) {
      expect(link.getAttribute("target")).toBe("_blank");
      expect(link.getAttribute("rel")).toBe("noopener noreferrer");
    }
  });

  it("renders compact authenticated footer with essential new-tab links and copyright without fixed positioning", () => {
    render(<LegalFooter variant="authenticated" year={2026} />);

    const footer = screen.getByTestId("legal-footer");
    expect(footer.getAttribute("data-variant")).toBe("authenticated");
    expect(footer.className).not.toContain("fixed");
    expect(footer.textContent).toContain("© 2026 AMANEX Tech Services LLP. All rights reserved.");

    const nav = within(footer).getByRole("navigation", { name: "Essential legal links" });
    const links = within(nav).getAllByRole("link");
    expect(links.map((l) => l.textContent)).toEqual([
      "Privacy Policy",
      "Terms of Service",
      "Cookie Policy",
      "Data Rights & Grievance",
    ]);
    for (const link of links) {
      expect(link.getAttribute("target")).toBe("_blank");
      expect(link.getAttribute("rel")).toBe("noopener noreferrer");
    }
  });
});

describe("LegalPageLayout & SafeMarkdown", () => {
  it("renders published document metadata, semantic content in pa-legal-body, and orange Back CTA", () => {
    render(
      <LegalPageLayout
        title="Privacy Policy"
        version="v1.0"
        effectiveDate="2026-12-15"
        language="en"
        backHref="/"
        backLabel="Back to sign in"
      >
        <h2>Data Fiduciary</h2>
        <p>Sample structured policy content.</p>
        <ul>
          <li>First bullet</li>
        </ul>
      </LegalPageLayout>,
    );

    const layout = screen.getByTestId("legal-page-layout");
    expect(within(layout).getByRole("heading", { level: 1, name: "Privacy Policy" })).toBeTruthy();
    expect(within(layout).getByText("Published")).toBeTruthy();
    expect(within(layout).getByText("v1.0")).toBeTruthy();
    expect(within(layout).getByText("2026-12-15")).toBeTruthy();
    expect(within(layout).getByText("en")).toBeTruthy();
    expect(layout.querySelector(".pa-legal-body h2")?.textContent).toBe("Data Fiduciary");
    expect(layout.querySelector(".pa-legal-body p")?.textContent).toBe("Sample structured policy content.");
    expect(layout.querySelector(".pa-legal-body ul li")?.textContent).toBe("First bullet");

    const back = within(layout).getByTestId("page-back");
    expect(back.getAttribute("href")).toBe("/");
    expect(back.getAttribute("data-variant")).toBe("primary");
    expect(back.textContent).toContain("Back to sign in");
  });

  it("renders Markdown safely without raw HTML, duplicate H1, stray blockquote >, or unsafe link schemes", () => {
    const md = [
      "> Demonstration edition — synthetic data only.",
      "",
      "# Privacy Policy",
      "",
      "## Section One",
      "",
      "Plain **bold** text and <script>alert(1)</script>.",
      "",
      "- Safe [link](https://example.test/policy)",
      "- Unsafe [bad](javascript:alert(1))",
    ].join("\n");

    const { container } = render(<SafeMarkdown content={md} skipTitleHeading="Privacy Policy" />);
    expect(container.querySelector("script")).toBeNull();
    expect(container.querySelector("blockquote")?.textContent).toBe(
      "Demonstration edition — synthetic data only.",
    );
    expect(container.textContent).not.toContain("> Demonstration");
    expect(screen.queryByRole("heading", { name: "Privacy Policy" })).toBeNull();
    expect(container.textContent).toContain("<script>alert(1)</script>");
    expect(screen.getByRole("link", { name: "link" }).getAttribute("href")).toBe(
      "https://example.test/policy",
    );
    expect(screen.queryByRole("link", { name: "bad" })).toBeNull();
    expect(container.textContent).toContain("bad (javascript:alert(1))");
  });

  it("supports draft, unpublished, loading, unavailable and error states", async () => {
    const retry = vi.fn();
    const { rerender } = render(
      <LegalPageLayout title="Cookie Policy" status="DRAFT">
        <p>Draft text</p>
      </LegalPageLayout>,
    );
    expect(screen.getByText("Draft — Not Published")).toBeTruthy();

    rerender(<LegalPageLayout title="Terms of Service" state="loading" />);
    expect(screen.getByRole("status", { name: "Loading Terms of Service" })).toBeTruthy();

    rerender(
      <LegalPageLayout
        title="Terms of Service"
        state="unavailable"
        unavailableMessage="This document is not currently available."
      />,
    );
    expect(screen.getByText("This document is not currently available.")).toBeTruthy();

    rerender(<LegalPageLayout title="Terms of Service" state="error" onRetry={retry} />);
    await userEvent.click(screen.getByRole("button", { name: "Try again" }));
    expect(retry).toHaveBeenCalledTimes(1);
  });
});

describe("PublicLegalPage & legal API integration (FE-02)", () => {
  it("resolves all seven public legal slugs", () => {
    expect(findLegalDocumentBySlug("privacy-policy")?.code).toBe("PRIVACY_POLICY");
    expect(findLegalDocumentBySlug("terms-of-service")?.code).toBe("TERMS_OF_SERVICE");
    expect(findLegalDocumentBySlug("cookie-policy")?.code).toBe("COOKIE_POLICY");
    expect(findLegalDocumentBySlug("data-collection-notice")?.code).toBe("DATA_COLLECTION_NOTICE");
    expect(findLegalDocumentBySlug("data-rights-and-grievance")?.code).toBe(
      "DATA_RIGHTS_GRIEVANCE_POLICY",
    );
    expect(findLegalDocumentBySlug("security-and-privacy")?.code).toBe(
      "SECURITY_PRIVACY_STATEMENT",
    );
    expect(findLegalDocumentBySlug("acceptable-use-policy")?.code).toBe("ACCEPTABLE_USE_POLICY");
    expect(findLegalDocumentBySlug("internal-dpa")).toBeUndefined();
  });

  it("renders published document from API and switches historical versions", async () => {
    const fetchMock = vi.fn(async (input: RequestInfo | URL) => {
      const url = String(input);
      if (url.endsWith("/legal/documents/PRIVACY_POLICY?language=en")) {
        return new Response(
          JSON.stringify({
            id: 2,
            document_code: "PRIVACY_POLICY",
            version_label: "v2.0",
            language: "en",
            title: "Privacy Policy",
            content_sha256: "abc",
            material_change: true,
            effective_from: "2026-12-15T00:00:00Z",
            published_at: "2026-12-11T00:00:00Z",
            supersedes_version_id: 1,
            content: "## Overview\n\nCurrent published policy.",
            content_format: "text/markdown",
          }),
          { status: 200, headers: { "Content-Type": "application/json" } },
        );
      }
      if (url.endsWith("/legal/documents/PRIVACY_POLICY/versions")) {
        return new Response(
          JSON.stringify({
            document_code: "PRIVACY_POLICY",
            items: [
              {
                id: 2,
                document_code: "PRIVACY_POLICY",
                version_label: "v2.0",
                language: "en",
                title: "Privacy Policy",
                content_sha256: "abc",
                material_change: true,
                effective_from: "2026-12-15T00:00:00Z",
                published_at: "2026-12-11T00:00:00Z",
                supersedes_version_id: 1,
              },
              {
                id: 1,
                document_code: "PRIVACY_POLICY",
                version_label: "v1.0",
                language: "en",
                title: "Privacy Policy",
                content_sha256: "def",
                material_change: false,
                effective_from: "2026-11-01T00:00:00Z",
                published_at: "2026-10-25T00:00:00Z",
                supersedes_version_id: null,
              },
            ],
          }),
          { status: 200, headers: { "Content-Type": "application/json" } },
        );
      }
      if (url.endsWith("/legal/versions/1")) {
        return new Response(
          JSON.stringify({
            id: 1,
            document_code: "PRIVACY_POLICY",
            version_label: "v1.0",
            language: "en",
            title: "Privacy Policy",
            content_sha256: "def",
            material_change: false,
            effective_from: "2026-11-01T00:00:00Z",
            published_at: "2026-10-25T00:00:00Z",
            supersedes_version_id: null,
            content: "Initial policy version.",
            content_format: "text/markdown",
          }),
          { status: 200, headers: { "Content-Type": "application/json" } },
        );
      }
      if (url.endsWith("/legal/documents")) {
        return new Response(JSON.stringify({ items: [] }), {
          status: 200,
          headers: { "Content-Type": "application/json" },
        });
      }
      return new Response("{}", { status: 404 });
    });
    vi.stubGlobal("fetch", fetchMock);

    const listRes = await listPublicLegalDocuments();
    expect(listRes.ok).toBe(true);

    const doc = findLegalDocumentBySlug("privacy-policy")!;
    render(<PublicLegalPage document={doc} />);

    expect(await screen.findByText("Current published policy.")).toBeTruthy();
    expect(screen.getByText("v2.0")).toBeTruthy();

    await userEvent.selectOptions(screen.getByLabelText("Version"), "1");
    expect(await screen.findByText("Initial policy version.")).toBeTruthy();
    expect(screen.getByText("v1.0")).toBeTruthy();
  });

  it("shows neutral unavailable message on 404 and distinct error state on 500", async () => {
    const doc = findLegalDocumentBySlug("cookie-policy")!;
    vi.stubGlobal(
      "fetch",
      vi.fn(async () => new Response(JSON.stringify({ code: "NOT_FOUND" }), { status: 404 })),
    );

    const { unmount } = render(<PublicLegalPage document={doc} />);
    expect(await screen.findByText("This document is not currently available.")).toBeTruthy();
    unmount();

    vi.stubGlobal(
      "fetch",
      vi.fn(async () => new Response(JSON.stringify({ code: "SERVER_ERROR" }), { status: 500 })),
    );
    render(<PublicLegalPage document={doc} />);
    expect(await screen.findByRole("alert")).toBeTruthy();
    expect(screen.queryByText("This document is not currently available.")).toBeNull();
  });
});

describe("LegalFooter shell integration", () => {
  it("renders public footer on Home and PublicShell, and authenticated footer on AppShell", () => {
    mockApi();

    const home = render(<Home />);
    expect(home.getByTestId("legal-footer").getAttribute("data-variant")).toBe("public");
    home.unmount();

    const pub = render(
      <PublicShell>
        <p>Public page</p>
      </PublicShell>,
    );
    expect(pub.getByTestId("legal-footer").getAttribute("data-variant")).toBe("public");
    pub.unmount();

    const authed = render(
      <AppShell>
        <p>Authenticated page</p>
      </AppShell>,
    );
    expect(authed.getByTestId("legal-footer").getAttribute("data-variant")).toBe("authenticated");
  });
});
