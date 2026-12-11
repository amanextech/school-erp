/**
 * SEC-BOT-001: the Turnstile widget on public journeys, with a fake `window.turnstile`
 * (no network). The server-side verification is covered by backend tests.
 */
import { act, render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { Login } from "@/components/auth/login";
import { ForgotPassword } from "@/components/auth/recovery";
import { Register } from "@/components/auth/register";
import { forgetLoginCsrf } from "@/lib/api/client";
import { SessionProvider } from "@/lib/session";
import { resetTurnstileLoaderForTests, type TurnstileRenderOptions } from "@/lib/turnstile";

import { mockApi } from "../support/harness";
import { navigation } from "../support/navigation";

vi.mock("next/navigation", async () => (await import("../support/navigation")).nextNavigationMock);

const SITE_KEY = "1x00000000000000000000AA"; // Cloudflare's published always-pass test key
const ID = "Username, email or mobile number";
const HEADER = "X-Turnstile-Token";

type Widget = { options: TurnstileRenderOptions; resets: number; removed: boolean };

function fakeTurnstile() {
  const widgets: Widget[] = [];
  window.turnstile = {
    render: (_container, options) => {
      widgets.push({ options, resets: 0, removed: false });
      return String(widgets.length - 1);
    },
    reset: (id) => {
      widgets[Number(id)].resets += 1;
    },
    remove: (id) => {
      widgets[Number(id)].removed = true;
    },
  };
  const live = () => widgets.filter((w) => !w.removed);
  return {
    widgets,
    live,
    /** Cloudflare finished the check: hand the page a token. */
    solve(token: string, index = live().length - 1) {
      act(() => live()[index].options.callback(token));
    },
  };
}

function show(ui: React.ReactElement) {
  const api = mockApi();
  api.data.persona = "signed_out";
  render(<SessionProvider>{ui}</SessionProvider>);
  return api;
}

beforeEach(() => {
  forgetLoginCsrf();
  resetTurnstileLoaderForTests();
  navigation.replace.mockClear();
  navigation.search = new URLSearchParams();
  vi.stubEnv("NEXT_PUBLIC_TURNSTILE_SITE_KEY", SITE_KEY);
});

afterEach(() => {
  vi.unstubAllEnvs();
  delete window.turnstile;
});

describe("Bot check (Turnstile)", () => {
  it("is shown with the single-step form, after the password and before Sign in", async () => {
    // GROUP-A-UI-FIX-001: identifier, password and the check are all on the first screen.
    const cf = fakeTurnstile();
    show(<Login />);
    await screen.findByLabelText(ID);
    await waitFor(() => expect(cf.live()).toHaveLength(1));
    const check = screen.getByTestId("bot-check");
    const password = screen.getByLabelText("Password");
    const signIn = screen.getByRole("button", { name: "Sign in" });
    expect(password.compareDocumentPosition(check) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy();
    expect(check.compareDocumentPosition(signIn) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy();
    const options = cf.live()[0].options;
    expect(options.sitekey).toBe(SITE_KEY);
    expect(options.action).toBe("login");
    expect(options.size).toBe("flexible");
    expect(options["response-field"]).toBe(false);
  });

  it("blocks sign-in until the check completes, then sends the token once and refreshes", async () => {
    const cf = fakeTurnstile();
    const api = show(<Login />);
    await userEvent.type(await screen.findByLabelText(ID), "synthetic.user");
    await userEvent.type(screen.getByLabelText("Password"), "a long synthetic passphrase");
    const signIn = screen.getByRole("button", { name: "Sign in" }) as HTMLButtonElement;
    await waitFor(() => expect(cf.live()).toHaveLength(1));
    expect(signIn.disabled).toBe(true);
    expect(screen.getByRole("status").textContent).toMatch(/complete the automated-access check/i);

    cf.solve("synthetic-token-1");
    expect(signIn.disabled).toBe(false);
    expect(screen.getByRole("status").textContent).toMatch(/check complete/i);
    await userEvent.click(signIn);
    await waitFor(() => expect(navigation.replace).toHaveBeenCalled());
    const login = api.writes().find((c) => c.path === "/auth/login/password")!;
    expect(login.headers[HEADER]).toBe("synthetic-token-1");
    // The token is never put in the body, and the widget was reset for any next attempt.
    expect(JSON.stringify(login.body)).not.toContain("synthetic-token-1");
    expect(cf.live()[0].resets).toBe(1);
  });

  it("asks for a fresh check after a refused attempt and explains the refusal", async () => {
    const cf = fakeTurnstile();
    const api = show(<ForgotPassword />);
    api.fail("POST /auth/password/forgot", 403);
    await waitFor(() => expect(cf.live()).toHaveLength(1));
    expect(cf.live()[0].options.action).toBe("password_recovery");
    await userEvent.type(screen.getByLabelText(ID), "synthetic.user");
    const send = screen.getByRole("button", { name: "Send reset instructions" }) as HTMLButtonElement;
    cf.solve("first-token");
    await userEvent.click(send);
    await screen.findByText(/permission|refused|not/i);
    // The used token is gone: the button waits for a new one.
    expect(send.disabled).toBe(true);
    cf.solve("second-token");
    expect(send.disabled).toBe(false);
    api.recover();
    await userEvent.click(send);
    const sent = api.writes().filter((c) => c.path === "/auth/password/forgot");
    expect(sent.map((c) => c.headers[HEADER])).toEqual(["first-token", "second-token"]);
  });

  it("shows plain wording for the server's bot-check refusal", async () => {
    const cf = fakeTurnstile();
    show(<ForgotPassword />);
    const mocked = globalThis.fetch;
    vi.stubGlobal("fetch", async (url: string, init: RequestInit) =>
      String(url).endsWith("/auth/password/forgot")
        ? new Response(
            JSON.stringify({ code: "BOT_CHECK_FAILED", message: "raw", details: null, correlation_id: "c-1" }),
            { status: 403 },
          )
        : mocked(url, init),
    );
    await waitFor(() => expect(cf.live()).toHaveLength(1));
    await userEvent.type(screen.getByLabelText(ID), "synthetic.user");
    cf.solve("token");
    await userEvent.click(screen.getByRole("button", { name: "Send reset instructions" }));
    expect(
      await screen.findByText(/automated-access check did not succeed, so nothing was sent/i),
    ).toBeTruthy();
  });

  it("tells the person when the check fails and lets them try again", async () => {
    const cf = fakeTurnstile();
    show(<ForgotPassword />);
    await waitFor(() => expect(cf.live()).toHaveLength(1));
    act(() => {
      expect(cf.live()[0].options["error-callback"]("300030")).toBe(true);
    });
    expect(screen.getByRole("alert").textContent).toMatch(/could not be completed/i);
    await userEvent.click(screen.getByRole("button", { name: "Try the check again" }));
    await waitFor(() => expect(cf.live()).toHaveLength(1));
    expect(cf.widgets).toHaveLength(2); // the failed widget was removed and a new one rendered
  });

  it("drops an expired token until Cloudflare refreshes it", async () => {
    const cf = fakeTurnstile();
    show(<ForgotPassword />);
    await waitFor(() => expect(cf.live()).toHaveLength(1));
    await userEvent.type(screen.getByLabelText(ID), "synthetic.user");
    const send = screen.getByRole("button", { name: "Send reset instructions" }) as HTMLButtonElement;
    cf.solve("soon-expired");
    expect(send.disabled).toBe(false);
    act(() => cf.live()[0].options["expired-callback"]());
    expect(send.disabled).toBe(true);
    expect(screen.getByRole("status").textContent).toMatch(/expired/i);
  });

  it("reports when Cloudflare's script cannot load", async () => {
    // No window.turnstile and the script element errors.
    const append = vi.spyOn(document.head, "appendChild").mockImplementation((node) => {
      setTimeout(() => (node as HTMLScriptElement).onerror?.(new Event("error")), 0);
      return node;
    });
    show(<ForgotPassword />);
    expect(await screen.findByRole("alert")).toBeTruthy();
    expect(screen.getByRole("alert").textContent).toMatch(/could not load/i);
    expect((append.mock.calls[0][0] as HTMLScriptElement).src).toBe(
      "https://challenges.cloudflare.com/turnstile/v0/api.js?render=explicit",
    );
    append.mockRestore();
  });

  it("uses the registration action and challenges a code resend", async () => {
    const cf = fakeTurnstile();
    const api = show(<Register />);
    await userEvent.type(await screen.findByLabelText("First name"), "Asha");
    await userEvent.type(screen.getByLabelText("Last name"), "Rao");
    await userEvent.type(screen.getByLabelText(ID), "asha@synthetic.example");
    await waitFor(() => expect(cf.live()).toHaveLength(1));
    expect(cf.live()[0].options.action).toBe("register");
    cf.solve("register-token");
    await userEvent.click(screen.getByRole("button", { name: "Send verification code" }));
    await screen.findByLabelText("6-digit code");
    const otp = api.writes().find((c) => c.path === "/auth/register/email/otp")!;
    expect(otp.headers[HEADER]).toBe("register-token");
    // The intent itself needs no token: it sends nothing.
    const intent = api.writes().find((c) => c.path === "/auth/register/email")!;
    expect(intent.headers[HEADER]).toBeUndefined();
  });

  it("sends no token header and shows no widget when bot protection is not configured", async () => {
    vi.stubEnv("NEXT_PUBLIC_TURNSTILE_SITE_KEY", "");
    const cf = fakeTurnstile();
    const api = show(<ForgotPassword />);
    await userEvent.type(await screen.findByLabelText(ID), "synthetic.user");
    await userEvent.click(screen.getByRole("button", { name: "Send reset instructions" }));
    await waitFor(() => expect(api.writes().some((c) => c.path === "/auth/password/forgot")).toBe(true));
    expect(screen.queryByTestId("bot-check")).toBeNull();
    expect(cf.widgets).toHaveLength(0);
    const sent = api.writes().find((c) => c.path === "/auth/password/forgot")!;
    expect(sent.headers[HEADER]).toBeUndefined();
  });
});
