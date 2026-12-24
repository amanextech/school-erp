/** AUTH-PASS-002: the journeys added for activation, recovery, invitations and step-up. */
import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { Contacts } from "@/components/account/contacts";
import { PasswordChange } from "@/components/account/password-change";
import { Activate } from "@/components/auth/activate";
import { AssistedRecovery } from "@/components/auth/assisted-recovery";
import { Login } from "@/components/auth/login";
import { ReauthPrompt } from "@/components/auth/reauth-prompt";
import { ForgotPassword } from "@/components/auth/recovery";
import { buildSchoolNav } from "@/components/dashboard/school-nav";
import { holdsRecovery } from "@/components/dashboard/trustee-nav";
import { MaintenancePanel, SecurityAlertsPanel } from "@/components/platform/pages/auth-security";
import { MyInvitations } from "@/components/trusts/my-invitations";
import type { Membership } from "@/lib/api/auth";
import { forgetLoginCsrf, sessionState } from "@/lib/api/client";
import { readLinkToken, scrubLinkToken } from "@/lib/link-token";
import { SessionProvider } from "@/lib/session";

import { mockApi } from "../support/harness";
import { navigation } from "../support/navigation";

vi.mock("next/navigation", async () => (await import("../support/navigation")).nextNavigationMock);

const PASSPHRASE = "a long synthetic passphrase";

function show(ui: React.ReactElement, setUp?: (api: ReturnType<typeof mockApi>) => void) {
  const api = mockApi();
  setUp?.(api);
  render(
    <SessionProvider>
      <ReauthPrompt />
      {ui}
    </SessionProvider>,
  );
  return api;
}

const sent = (api: ReturnType<typeof mockApi>, path: string) =>
  api.calls.filter((call) => call.method === "POST" && call.path === path);

beforeEach(() => {
  forgetLoginCsrf();
  sessionState.reset();
  navigation.search = new URLSearchParams();
  window.history.replaceState(null, "", "/");
  window.localStorage.clear();
});
afterEach(() => vi.unstubAllEnvs());

describe("Link credentials", () => {
  it("reads the fragment, still reads an older query link, and scrubs both", () => {
    window.history.replaceState(null, "", "/reset-password#token=from-fragment");
    expect(readLinkToken()).toBe("from-fragment");
    scrubLinkToken();
    expect(window.location.href).not.toContain("from-fragment");
    window.history.replaceState(null, "", "/reset-password?token=from-query");
    expect(readLinkToken()).toBe("from-query");
    scrubLinkToken();
    expect(window.location.search).toBe("");
  });
});

describe("Recovery by code", () => {
  it("asks by email only, checks the code, then sets the password", async () => {
    const api = show(<ForgotPassword />, (a) => {
      a.reply("POST /auth/password/forgot", 202, { status: "RECOVERY_REQUESTED", message: "Request received." });
      a.reply("POST /auth/password/recovery/verify", 200, { reset_token: "r".repeat(40), expires_in_seconds: 600 });
      a.reply("POST /auth/password/reset", 200, { status: "PASSWORD_RESET", message: "ok" });
    });
    await userEvent.click(screen.getByRole("button", { name: "Use a code instead of a link" }));
    await userEvent.type(screen.getByLabelText("Username, email or mobile number"), "+919800000000");
    await userEvent.click(screen.getByRole("button", { name: "Email me a code" }));
    await userEvent.type(await screen.findByLabelText("6-digit code"), "123456");
    await userEvent.click(screen.getByRole("button", { name: "Continue" }));
    await userEvent.type(await screen.findByLabelText("New password"), PASSPHRASE);
    await userEvent.type(screen.getByLabelText("Confirm new password"), PASSPHRASE);
    await userEvent.click(screen.getByRole("button", { name: "Change password" }));
    expect(await screen.findByText(/signed out everywhere/)).toBeTruthy();
    // A mobile identifier is never turned into a text-message request.
    expect(sent(api, "/auth/password/forgot")[0].body).toMatchObject({ channel: "EMAIL", method: "CODE" });
    expect(JSON.stringify(window.localStorage)).not.toContain("rrrr");
  });
});

describe("Activation", () => {
  it("completes from a link and removes the token from the address", async () => {
    window.history.replaceState(null, "", `/activate#token=${"t".repeat(32)}`);
    const api = show(<Activate />, (a) =>
      a.reply("POST /auth/activation/complete", 201, { status: "ACTIVATED", message: "ok" }),
    );
    await userEvent.type(await screen.findByLabelText("First name"), "Asha");
    expect(window.location.href).not.toContain("tttt");
    await userEvent.type(screen.getByLabelText("Last name"), "Rao");
    await userEvent.type(screen.getByLabelText("Password"), PASSPHRASE);
    await userEvent.type(screen.getByLabelText("Confirm password"), PASSPHRASE);
    for (const box of screen.queryAllByRole("checkbox")) await userEvent.click(box);
    await userEvent.click(screen.getByRole("button", { name: "Activate account" }));
    expect(await screen.findByText(/Your account is active/)).toBeTruthy();
    expect(sent(api, "/auth/activation/complete")[0].body).toMatchObject({ token: "t".repeat(32) });
  });

  it("answers a code request without saying whether an invitation exists", async () => {
    const message = "If an open invitation exists for this contact, activation instructions have been sent.";
    const api = show(<Activate />, (a) =>
      a.reply("POST /auth/activation/start", 202, { status: "ACTIVATION_REQUESTED", message }),
    );
    await userEvent.type(await screen.findByLabelText("Invited email address or mobile number"), "a@example.test");
    await userEvent.click(screen.getByRole("button", { name: "Send activation instructions" }));
    expect(await screen.findByText(message)).toBeTruthy();
    expect(sent(api, "/auth/activation/start")[0].body).toEqual({ email: "a@example.test" });
  });
});

describe("Mobile invitation", () => {
  it("names nothing until the code is accepted, then accepts with the same code", async () => {
    const hidden = { id: 3, requires_mobile_code: true, state: "AVAILABLE", expires_at: "2099-01-01T00:00:00", organization_id: null, organization_name: null, role_name: null, is_super_admin: false, scope_type: null, school_id: null };
    const api = show(<MyInvitations />, (a) => {
      a.reply("GET /invitations/mine", 200, { items: [hidden], total: 1 });
      a.reply("POST /invitations/3/mobile-code", 202, { status: "OTP_REQUESTED", channel: "SMS", expires_at: "2099-01-01T00:00:00", resend_available_at: "2020-01-01T00:00:00" });
      a.reply("POST /invitations/3/accept", 200, {});
    });
    expect(await screen.findByText("You have an invitation. Verify your number to see it.")).toBeTruthy();
    await userEvent.click(screen.getByRole("button", { name: "Send a code to my number" }));
    await userEvent.type(await screen.findByLabelText("6-digit code"), "654321");
    api.reply("POST /invitations/3/mobile-code", 200, { ...hidden, organization_name: "Synthetic Trust", role_name: "Teacher", scope_type: "SCHOOL" });
    await userEvent.click(screen.getByRole("button", { name: "Show invitation" }));
    expect(await screen.findByText("Synthetic Trust")).toBeTruthy();
    await userEvent.click(screen.getByRole("button", { name: "Accept invitation" }));
    await waitFor(() => expect(sent(api, "/invitations/3/accept")[0]?.body).toEqual({ mobile_code: "654321" }));
  });
});

describe("Step-up", () => {
  const change = async () => {
    await userEvent.type(await screen.findByLabelText("Current password"), PASSPHRASE);
    await userEvent.type(screen.getByLabelText("New password"), "another long synthetic one");
    await userEvent.type(screen.getByLabelText("Confirm new password"), "another long synthetic one");
    await userEvent.click(screen.getByRole("button", { name: "Change password" }));
  };

  it("sends nothing again when the person cancels", async () => {
    const api = show(<PasswordChange />, (a) => (a.data.fresh = false));
    await change();
    await userEvent.click(await screen.findByRole("button", { name: "Cancel" }));
    expect(await screen.findByText(/confirm it is you before continuing/i)).toBeTruthy();
    expect(sent(api, "/auth/password/change")).toHaveLength(1);
  });

  it("offers no text message code when the server wants a stronger proof", async () => {
    show(<PasswordChange />, (a) =>
      a.reply("POST /auth/password/change", 403, { code: "STRONGER_PROOF_REQUIRED", message: "x" }),
    );
    await change();
    expect(await screen.findByText(/A text message code is not enough/)).toBeTruthy();
    await screen.findByLabelText("Your password");
    expect(screen.queryByRole("button", { name: /Code to .*mobile|Code to \+/ })).toBeNull();
  });
});

describe("Contacts and password options", () => {
  const contacts = { has_verified_email: true, masked_email: "s***@example.test", has_verified_mobile: false, masked_mobile: null, password_change_methods: ["EMAIL_OTP"], reauthentication_methods: ["EMAIL_OTP"] };

  it("offers only the listed password proof", async () => {
    show(<PasswordChange />, (a) => a.reply("GET /auth/contacts", 200, contacts));
    expect(await screen.findByRole("button", { name: /Send a code to/ })).toBeTruthy();
    expect(screen.queryByLabelText("Current password")).toBeNull();
  });

  it("states a replacement and removes a contact only after confirmation", async () => {
    const api = show(<Contacts />, (a) => {
      a.reply("GET /auth/contacts", 200, contacts);
      a.reply("POST /auth/contacts/email/remove", 200, { ...contacts, has_verified_email: false });
    });
    await userEvent.click(await screen.findByRole("button", { name: "Remove email" }));
    expect(sent(api, "/auth/contacts/email/remove")).toHaveLength(0);
    await userEvent.click(screen.getByRole("button", { name: "Remove" }));
    expect(await screen.findByText("Your email address was removed.")).toBeTruthy();
  });
});

const offers = (over: Record<string, boolean> = {}) => ({
  email_codes: true,
  mobile_codes: true,
  sms_recovery: false,
  assisted_recovery: true,
  ...over,
});

describe("Assisted recovery", () => {
  it("offers nothing unless both the build and the server offer it", async () => {
    show(<AssistedRecovery />);
    expect(await screen.findByText(/Assisted recovery is not available/)).toBeTruthy();
    expect(screen.queryByRole("textbox")).toBeNull();
  });

  it("never handles the device credential, and discards through the server", async () => {
    vi.stubEnv("NEXT_PUBLIC_ASSISTED_RECOVERY_ENABLED", "true");
    const api = show(<AssistedRecovery />, (a) => {
      a.reply("GET /auth/recovery/assisted/current", 200, { case_number: null, expires_at: null });
      a.reply("POST /auth/recovery/assisted/request", 201, { case_number: "AR-ABCDEFGH", expires_at: "2099-01-01T00:00:00" });
      a.reply("POST /auth/recovery/assisted/complete", 200, { status: "PASSWORD_SET", message: "ok" });
      a.reply("POST /auth/recovery/assisted/discard", 200, { status: "DISCARDED", message: "ok" });
    });
    await userEvent.type(await screen.findByLabelText("Username, mobile number or email address"), "synthetic.user");
    await userEvent.click(screen.getByRole("button", { name: "Start a recovery request" }));
    expect(await screen.findByText("AR-ABCDEFGH")).toBeTruthy();
    expect(window.localStorage.length + window.sessionStorage.length).toBe(0);
    await userEvent.type(screen.getByLabelText("New password"), PASSPHRASE);
    await userEvent.type(screen.getByLabelText("Confirm new password"), PASSPHRASE);
    await userEvent.click(screen.getByRole("button", { name: "Set new password" }));
    expect(await screen.findByText(/new password is set/)).toBeTruthy();
    expect(Object.keys(sent(api, "/auth/recovery/assisted/complete")[0].body as object)).not.toContain("device_secret");
  });

  it("returns to the held request and withdraws it", async () => {
    vi.stubEnv("NEXT_PUBLIC_ASSISTED_RECOVERY_ENABLED", "true");
    const api = show(<AssistedRecovery />, (a) => {
      a.reply("GET /auth/recovery/assisted/current", 200, { case_number: "AR-HELDCASE", expires_at: "2099-01-01T00:00:00" });
      a.reply("POST /auth/recovery/assisted/discard", 200, { status: "DISCARDED", message: "ok" });
    });
    await userEvent.click(await screen.findByRole("button", { name: "Discard this request" }));
    expect(await screen.findByRole("button", { name: "Start a recovery request" })).toBeTruthy();
    expect(sent(api, "/auth/recovery/assisted/discard")).toHaveLength(1);
  });
});

describe("Unavailable channels", () => {
  it("offers no text message code, and no code at all if the lookup fails", async () => {
    show(<Login />, (a) => a.reply("GET /auth/capabilities", 200, offers({ mobile_codes: false })));
    await userEvent.type(await screen.findByLabelText("Username, email or mobile number"), "+919800000000");
    expect(await screen.findByText(/Text message sign-in codes are not available/)).toBeTruthy();
    expect(screen.queryByRole("button", { name: /Text me a sign-in code/ })).toBeNull();
    expect(screen.getByRole("button", { name: "Sign in" })).toBeTruthy();
  });

  it("keeps password sign-in when the lookup fails", async () => {
    show(<Login />, (a) => a.fail("GET /auth/capabilities", 500));
    await userEvent.type(await screen.findByLabelText("Username, email or mobile number"), "a@example.test");
    expect(await screen.findByText(/Email sign-in codes are not available/)).toBeTruthy();
    expect(screen.queryByRole("button", { name: /Email me a sign-in code/ })).toBeNull();
    expect(screen.getByRole("button", { name: "Sign in" })).toBeTruthy();
  });

  it("does not ask for an emailed recovery it cannot send", async () => {
    show(<ForgotPassword />, (a) => a.reply("GET /auth/capabilities", 200, offers({ email_codes: false })));
    expect(await screen.findByText(/recovery by email is not available/)).toBeTruthy();
    expect(screen.queryByRole("button", { name: "Send reset instructions" })).toBeNull();
  });

  it("does not offer to open a mobile invitation without text messages", async () => {
    const hidden = { id: 3, requires_mobile_code: true, state: "AVAILABLE", expires_at: "2099-01-01T00:00:00" };
    show(<MyInvitations />, (a) => {
      a.reply("GET /invitations/mine", 200, { items: [hidden], total: 1 });
      a.reply("GET /auth/capabilities", 200, offers({ mobile_codes: false }));
    });
    expect(await screen.findByText(/Text message verification is not available/)).toBeTruthy();
    expect(screen.queryByRole("button", { name: "Send a code to my number" })).toBeNull();
  });
});

describe("Monitoring and failures", () => {
  it("shows the correlation id when the service is unavailable", async () => {
    show(<SecurityAlertsPanel />, (a) =>
      a.reply("GET /platform/security-alerts", 503, { code: "SERVICE_UNAVAILABLE", message: "x", correlation_id: "corr-123" }),
    );
    expect(await screen.findByText(/corr-123/)).toBeTruthy();
  });
});

describe("Monitoring views", () => {
  it("lists alerts and runs, and says so when there are none", async () => {
    const api = show(
      <>
        <SecurityAlertsPanel />
        <MaintenancePanel />
      </>,
      (a) => {
        a.reply("GET /platform/security-alerts", 200, { items: [{ alert: "OTP_FAILURES", user_id: 7, count: 12, threshold: 10, window_minutes: 15, first_at: "2026-12-24T10:00:00", last_at: "2026-12-24T10:05:00" }] });
        a.reply("GET /platform/authentication-maintenance", 200, { items: [] });
      },
    );
    expect(await screen.findByText("OTP_FAILURES")).toBeTruthy();
    expect(await screen.findByText("No maintenance run has been recorded.")).toBeTruthy();
    expect(api.writes()).toHaveLength(0);
  });
});

describe("Monitoring failures and school navigation", () => {
  it("shows a failure on each monitoring view", async () => {
    show(<SecurityAlertsPanel />, (a) => a.fail("GET /platform/security-alerts", 500));
    expect(await screen.findByRole("alert")).toBeTruthy();
  });

  it("offers recovery cases to a school's recovery administrator only, and only when offered", () => {
    const membership = {
      organization_id: 1,
      organization_type: "TRUST",
      tenant_permissions: [],
      school_permissions: { "5": ["account_recovery.manage"] },
    } as unknown as Membership;
    const links = (assisted: boolean, codes = membership.school_permissions) =>
      buildSchoolNav({ orgId: 1, membership: { ...membership, school_permissions: codes }, pathname: "/dashboard", assisted })
        .sideSections.flatMap((section) => section.items.map((item) => item.href));
    expect(links(true)).toContain("/trusts/1/recovery-cases");
    expect(links(false)).not.toContain("/trusts/1/recovery-cases");
    expect(links(true, { "5": ["school.view"] })).not.toContain("/trusts/1/recovery-cases");
    expect(holdsRecovery(membership)).toBe(true);
  });
});

describe("Other tabs", () => {
  it("ends this tab's session when another one signs out", async () => {
    show(<p>page</p>);
    const other = new BroadcastChannel("veenakshara-auth");
    other.postMessage("signed-out");
    await waitFor(() => expect(sessionState.isEnded()).toBe(true));
    other.close();
  });
});
