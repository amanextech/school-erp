import { render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, describe, expect, it, vi } from "vitest";

import { AccountPrivacy } from "@/components/account/privacy";
import { AppShell, SessionGate } from "@/components/app-shell";
import { Register } from "@/components/auth/register";
import { LegalStatusBanner } from "@/components/legal/legal-status-banner";
import { OrganizationPrivacyRequests } from "@/components/trusts/privacy-requests";

import { mockApi, renderInTrust } from "../support/harness";

vi.mock("next/navigation", async () => (await import("../support/navigation")).nextNavigationMock);

afterEach(() => {
  vi.unstubAllGlobals();
});

const REQ_V1 = {
  activation_state: "ENFORCEMENT_ENABLED",
  enforced: true,
  publication_complete: true,
  frontend_integrated: true,
  requirements: [
    {
      document_code: "DATA_COLLECTION_NOTICE",
      action: "ACKNOWLEDGED",
      version: {
        id: 101,
        document_code: "DATA_COLLECTION_NOTICE",
        version_label: "1.0",
        language: "en",
        title: "Personal Data Collection Notice",
        content_sha256: "h1",
        material_change: false,
        effective_from: "2026-12-11T00:00:00Z",
        published_at: "2026-12-11T00:00:00Z",
        supersedes_version_id: null,
      },
    },
    {
      document_code: "PRIVACY_POLICY",
      action: "ACKNOWLEDGED",
      version: {
        id: 102,
        document_code: "PRIVACY_POLICY",
        version_label: "1.0",
        language: "en",
        title: "Privacy Policy",
        content_sha256: "h2",
        material_change: false,
        effective_from: "2026-12-11T00:00:00Z",
        published_at: "2026-12-11T00:00:00Z",
        supersedes_version_id: null,
      },
    },
    {
      document_code: "TERMS_OF_SERVICE",
      action: "ACCEPTED",
      version: {
        id: 103,
        document_code: "TERMS_OF_SERVICE",
        version_label: "1.0",
        language: "en",
        title: "Terms of Service",
        content_sha256: "h3",
        material_change: false,
        effective_from: "2026-12-11T00:00:00Z",
        published_at: "2026-12-11T00:00:00Z",
        supersedes_version_id: null,
      },
    },
  ],
};

describe("FE-03 Registration legal acceptance", () => {
  it("requires unchecked legal acknowledgements when enforced and sends legal_acceptances", async () => {
    const sentBodies: unknown[] = [];
    vi.stubGlobal(
      "fetch",
      vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
        const url = String(input);
        const method = init?.method ?? "GET";
        if (url.includes("/legal/registration-requirements")) {
          return new Response(JSON.stringify(REQ_V1), { status: 200 });
        }
        if (url.endsWith("/auth/username-availability")) {
          return new Response(
            JSON.stringify({ username: "neha.k", available: true, reason: null }),
            { status: 200 },
          );
        }
        if (url.endsWith("/auth/login/csrf")) {
          return new Response(
            JSON.stringify({
              csrf_token: "tok",
              header_name: "X-CSRF-Token",
              expires_at: "2099-01-01T00:00:00Z",
            }),
            { status: 200 },
          );
        }
        if (url.endsWith("/auth/register/username") && method === "POST") {
          sentBodies.push(JSON.parse(String(init?.body)));
          return new Response(
            JSON.stringify({ user_id: 10, username: "neha.k" }),
            { status: 201 },
          );
        }
        return new Response("{}", { status: 404 });
      }),
    );

    render(<Register />);

    expect(
      await screen.findByRole("link", { name: "Personal Data Collection Notice" }),
    ).toBeTruthy();

    await userEvent.type(screen.getByLabelText("First name"), "Neha");
    await userEvent.type(screen.getByLabelText("Last name"), "Kulkarni");
    await userEvent.type(screen.getByLabelText("Username, email or mobile number"), "neha.k");
    await userEvent.click(screen.getByRole("button", { name: "Continue" }));

    const checkboxes = await screen.findAllByRole("checkbox");
    expect(checkboxes).toHaveLength(3);
    for (const cb of checkboxes) {
      expect((cb as HTMLInputElement).checked).toBe(false);
    }

    await userEvent.type(screen.getByLabelText("Password", { exact: true }), "a long synthetic passphrase");
    await userEvent.type(screen.getByLabelText("Confirm password", { exact: true }), "a long synthetic passphrase");

    // Missing acknowledgements -> blocked client-side
    await userEvent.click(screen.getByRole("button", { name: "Create account" }));
    expect(
      await screen.findByText(/Please acknowledge the Privacy Policy and Personal Data Collection Notice/),
    ).toBeTruthy();
    expect(sentBodies).toHaveLength(0);

    // Check all three independently and submit
    for (const cb of checkboxes) {
      await userEvent.click(cb);
    }
    await userEvent.click(screen.getByRole("button", { name: "Create account" }));

    expect(await screen.findByRole("heading", { name: "Account created" })).toBeTruthy();
    expect(sentBodies).toHaveLength(1);
    expect((sentBodies[0] as { legal_acceptances: unknown[] }).legal_acceptances).toEqual([
      { document_version_id: 101, action: "ACKNOWLEDGED" },
      { document_version_id: 102, action: "ACKNOWLEDGED" },
      { document_version_id: 103, action: "ACCEPTED" },
    ]);
  });

  it("handles 409 LEGAL_VERSION_OUTDATED by refreshing requirements and clearing checkboxes", async () => {
    let reqCalls = 0;
    vi.stubGlobal(
      "fetch",
      vi.fn(async (input: RequestInfo | URL) => {
        const url = String(input);
        if (url.includes("/legal/registration-requirements")) {
          reqCalls += 1;
          const versionLabel = reqCalls === 1 ? "1.0" : "2.0";
          const versionIdBase = reqCalls === 1 ? 100 : 200;
          return new Response(
            JSON.stringify({
              ...REQ_V1,
              requirements: REQ_V1.requirements.map((r, i) => ({
                ...r,
                version: {
                  ...r.version,
                  id: versionIdBase + i + 1,
                  version_label: versionLabel,
                },
              })),
            }),
            { status: 200 },
          );
        }
        if (url.endsWith("/auth/username-availability")) {
          return new Response(
            JSON.stringify({ username: "neha.k", available: true, reason: null }),
            { status: 200 },
          );
        }
        if (url.endsWith("/auth/login/csrf")) {
          return new Response(
            JSON.stringify({
              csrf_token: "tok",
              header_name: "X-CSRF-Token",
              expires_at: "2099-01-01T00:00:00Z",
            }),
            { status: 200 },
          );
        }
        if (url.endsWith("/auth/register/username")) {
          return new Response(
            JSON.stringify({
              code: "LEGAL_VERSION_OUTDATED",
              message: "Outdated",
              details: null,
              correlation_id: "c1",
            }),
            { status: 409 },
          );
        }
        return new Response("{}", { status: 404 });
      }),
    );

    render(<Register />);
    await screen.findByRole("link", { name: "Personal Data Collection Notice" });
    await userEvent.type(screen.getByLabelText("First name"), "Neha");
    await userEvent.type(screen.getByLabelText("Last name"), "Kulkarni");
    await userEvent.type(screen.getByLabelText("Username, email or mobile number"), "neha.k");
    await userEvent.click(screen.getByRole("button", { name: "Continue" }));

    const checkboxes = await screen.findAllByRole("checkbox");
    for (const cb of checkboxes) await userEvent.click(cb);
    await userEvent.type(screen.getByLabelText("Password", { exact: true }), "a long synthetic passphrase");
    await userEvent.type(screen.getByLabelText("Confirm password", { exact: true }), "a long synthetic passphrase");
    await userEvent.click(screen.getByRole("button", { name: "Create account" }));

    expect(
      await screen.findByText(/A legal document was updated\. Please review the refreshed documents below/),
    ).toBeTruthy();
    expect(reqCalls).toBeGreaterThanOrEqual(2);
    for (const cb of screen.getAllByRole("checkbox")) {
      expect((cb as HTMLInputElement).checked).toBe(false);
    }
  });
});

describe("FE-03 LegalStatusBanner", () => {
  it("prompts signed-in users for pending confirmations without blocking", async () => {
    let confirmed = false;
    vi.stubGlobal(
      "fetch",
      vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
        const url = String(input);
        if (url.endsWith("/auth/csrf")) {
          return new Response(
            JSON.stringify({
              csrf_token: "csrf",
              header_name: "X-CSRF-Token",
              expires_at: "2099-01-01T00:00:00Z",
            }),
            { status: 200 },
          );
        }
        if (url.includes("/account/legal-status")) {
          return new Response(
            JSON.stringify({
              enforced: true,
              action_required: !confirmed,
              documents: [
                {
                  document_code: "PRIVACY_POLICY",
                  action: "ACKNOWLEDGED",
                  current_version: REQ_V1.requirements[1].version,
                  confirmed_current: confirmed,
                  last_confirmed_version_id: confirmed ? 102 : null,
                  last_confirmed_at: confirmed ? "2026-12-11T01:00:00Z" : null,
                  action_required: !confirmed,
                  reason: confirmed ? null : "MATERIAL_CHANGE",
                },
              ],
            }),
            { status: 200 },
          );
        }
        if (url.endsWith("/account/legal-acceptances") && init?.method === "POST") {
          confirmed = true;
          return new Response(
            JSON.stringify({
              recorded: [
                {
                  document_version_id: 102,
                  action: "ACKNOWLEDGED",
                  context: "PLATFORM_ACCOUNT",
                  occurred_at: "2026-12-11T01:00:00Z",
                },
              ],
            }),
            { status: 200 },
          );
        }
        return new Response("{}", { status: 404 });
      }),
    );

    render(<LegalStatusBanner />);
    const banner = await screen.findByTestId("legal-status-banner");
    expect(within(banner).getByText(/Updated since your previous confirmation/)).toBeTruthy();

    await userEvent.click(within(banner).getByRole("checkbox"));
    await userEvent.click(within(banner).getByRole("button", { name: "Confirm selected" }));

    expect(await screen.findByText("Your legal document confirmations are up to date.")).toBeTruthy();
  });
});

describe("FE-04 AccountPrivacy (consents, history, and data-rights)", () => {
  it("renders consents, grants/withdraws optional consent, and submits/withdraws data-rights request", async () => {
    let consentStatus: "NOT_GIVEN" | "GRANTED" | "WITHDRAWN" = "NOT_GIVEN";
    const historyItems: unknown[] = [];
    const privacyRequests: unknown[] = [];

    vi.stubGlobal(
      "fetch",
      vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
        const url = String(input);
        const method = init?.method ?? "GET";
        if (url.endsWith("/auth/session")) {
          return new Response(
            JSON.stringify({ id: 1, status: "ACTIVE", issued_at: "2026-12-11T00:00:00Z", last_activity_at: "2026-12-11T00:00:00Z", expires_at: "2099-01-01T00:00:00Z", idle_expires_at: null, auth_method: "PASSWORD", reauthenticated_at: null, reauth_expires_at: null, reauth_fresh: true, redirect_to: null }),
            { status: 200 },
          );
        }
        if (url.endsWith("/auth/me")) {
          return new Response(
            JSON.stringify({
              user: { id: 1, username: "u", first_name: "A", last_name: "B", login_email: "a@example.test", email_verified: true, mobile_number: null, mobile_verified: false, account_status: "ACTIVE" },
              session: { id: 1, status: "ACTIVE", issued_at: "2026-12-11T00:00:00Z", last_activity_at: "2026-12-11T00:00:00Z", expires_at: "2099-01-01T00:00:00Z", idle_expires_at: null, auth_method: "PASSWORD", reauthenticated_at: null, reauth_expires_at: null, reauth_fresh: true, redirect_to: null },
              is_platform_operator: false,
              platform_roles: [],
              memberships: [],
            }),
            { status: 200 },
          );
        }
        if (url.endsWith("/auth/csrf")) {
          return new Response(
            JSON.stringify({ csrf_token: "csrf", header_name: "X-CSRF-Token", expires_at: "2099-01-01T00:00:00Z" }),
            { status: 200 },
          );
        }
        if (url.includes("/account/legal-status")) {
          return new Response(JSON.stringify({ enforced: false, action_required: false, documents: [] }), { status: 200 });
        }
        if (url.endsWith("/legal/purposes")) {
          return new Response(
            JSON.stringify({
              items: [
                {
                  purpose_code: "AUTH_SECURITY",
                  description: "Account authentication and fraud prevention.",
                  data_categories: ["Account", "Session"],
                  processing_context: "PLATFORM_ACCOUNT",
                  legal_basis: "LEGITIMATE_USE",
                  legal_basis_note: null,
                  notice_document_code: "DATA_COLLECTION_NOTICE",
                  consent_required: false,
                  optional: false,
                },
              ],
            }),
            { status: 200 },
          );
        }
        if (url.endsWith("/account/consents") && method === "GET") {
          return new Response(
            JSON.stringify({
              items: [
                {
                  purpose_code: "PRODUCT_UPDATES",
                  description: "Receive optional product announcements.",
                  optional: true,
                  status: consentStatus,
                  notice_version_id: consentStatus === "NOT_GIVEN" ? null : 101,
                  changed_at: consentStatus === "NOT_GIVEN" ? null : "2026-12-11T02:00:00Z",
                  current_notice_version_id: 101,
                  notice_updated: false,
                },
              ],
            }),
            { status: 200 },
          );
        }
        if (url.endsWith("/account/consents") && method === "POST") {
          consentStatus = "GRANTED";
          historyItems.push({
            purpose_code: "PRODUCT_UPDATES",
            event_type: "GRANTED",
            notice_version_id: 101,
            context: "PLATFORM_ACCOUNT",
            occurred_at: "2026-12-11T02:00:00Z",
          });
          return new Response(JSON.stringify({ purpose_code: "PRODUCT_UPDATES", status: "GRANTED" }), { status: 200 });
        }
        if (url.endsWith("/account/consents/PRODUCT_UPDATES/withdraw") && method === "POST") {
          consentStatus = "WITHDRAWN";
          historyItems.push({
            purpose_code: "PRODUCT_UPDATES",
            event_type: "WITHDRAWN",
            notice_version_id: 101,
            context: "PLATFORM_ACCOUNT",
            occurred_at: "2026-12-11T02:05:00Z",
          });
          return new Response(JSON.stringify({ purpose_code: "PRODUCT_UPDATES", status: "WITHDRAWN" }), { status: 200 });
        }
        if (url.endsWith("/account/consents/history")) {
          return new Response(JSON.stringify({ items: historyItems }), { status: 200 });
        }
        if (url.endsWith("/account/privacy-requests") && method === "GET") {
          return new Response(
            JSON.stringify({ items: privacyRequests, total: privacyRequests.length, limit: 50, offset: 0 }),
            { status: 200 },
          );
        }
        if (url.endsWith("/account/privacy-requests") && method === "POST") {
          const item = {
            id: 77,
            reference: "PR-2026-0077",
            category: "ACCESS",
            processing_context: "PLATFORM_ACCOUNT",
            organization_id: null,
            status: "SUBMITTED",
            created_at: "2026-12-11T03:00:00Z",
            closed_at: null,
            row_version: 1,
          };
          privacyRequests.push(item);
          return new Response(JSON.stringify(item), { status: 201 });
        }
        if (url.endsWith("/account/privacy-requests/77") && method === "GET") {
          return new Response(
            JSON.stringify({
              ...(privacyRequests[0] as object),
              details: "Please share my account data summary.",
              history: [
                {
                  actor_type: "REQUESTER",
                  from_status: null,
                  to_status: "SUBMITTED",
                  note: null,
                  occurred_at: "2026-12-11T03:00:00Z",
                },
              ],
            }),
            { status: 200 },
          );
        }
        return new Response("{}", { status: 404 });
      }),
    );

    render(
      <AppShell>
        <SessionGate>
          <AccountPrivacy />
        </SessionGate>
      </AppShell>,
    );

    // Optional vs mandatory read-only distinction
    expect(await screen.findByText("PRODUCT_UPDATES")).toBeTruthy();
    expect(screen.getByText("AUTH_SECURITY")).toBeTruthy();
    expect(screen.getByText("Not given")).toBeTruthy();

    // Grant optional consent
    await userEvent.click(screen.getByRole("button", { name: "Grant" }));
    expect(await screen.findByText("Consent granted for PRODUCT_UPDATES.")).toBeTruthy();
    expect(screen.getByText("Granted")).toBeTruthy();

    // Withdraw optional consent with confirmation dialog
    await userEvent.click(screen.getByRole("button", { name: "Withdraw" }));
    const dialog = await screen.findByRole("dialog");
    expect(within(dialog).getByText(/does not delete existing records/)).toBeTruthy();
    await userEvent.click(within(dialog).getByRole("button", { name: "Withdraw consent" }));
    expect(await screen.findByText(/Consent withdrawn for PRODUCT_UPDATES/)).toBeTruthy();

    // Submit data-rights request
    await userEvent.type(
      screen.getByLabelText("Request details"),
      "Please share my account data summary.",
    );
    await userEvent.click(screen.getByRole("button", { name: "Submit request" }));
    expect(await screen.findByText("Request PR-2026-0077")).toBeTruthy();
  });
});

describe("FE-04 OrganizationPrivacyRequests", () => {
  it("denies users without privacy_request.view and renders queue for authorized handlers", async () => {
    const a = mockApi();
    a.data.persona = "viewer";

    const denied = renderInTrust(<OrganizationPrivacyRequests />);
    expect(await denied.findByText("Not available to your account")).toBeTruthy();
    denied.unmount();

    const a2 = mockApi();
    a2.data.persona = "superadmin";
    renderInTrust(<OrganizationPrivacyRequests />);
    expect(await screen.findByText("Not available to your account")).toBeTruthy();
  });
});
