import { render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it, vi } from "vitest";

import { Contacts } from "@/components/account/contacts";
import { PasswordChange } from "@/components/account/password-change";
import { Sessions } from "@/components/account/sessions";
import { Login } from "@/components/auth/login";
import { ReauthPrompt } from "@/components/auth/reauth-prompt";
import { ForgotPassword, ResetPassword } from "@/components/auth/recovery";
import { Register } from "@/components/auth/register";
import { forgetLoginCsrf } from "@/lib/api/client";
import { SessionProvider } from "@/lib/session";

import { mockApi } from "../support/harness";
import { navigation } from "../support/navigation";

vi.mock("next/navigation", async () => (await import("../support/navigation")).nextNavigationMock);

const USER = "synthetic.user";
const PASSWORD = "a long synthetic passphrase";

function show(ui: React.ReactElement, setUp?: (api: ReturnType<typeof mockApi>) => void) {
  const api = mockApi();
  setUp?.(api);
  render(<SessionProvider>{ui}</SessionProvider>);
  return api;
}

// GROUP-B-LEGAL-AND-UX-001: the sign-out marker is removed with the history API.
const replaceState = vi.spyOn(window.history, "replaceState");

beforeEach(() => {
  replaceState.mockClear();
  forgetLoginCsrf();
  navigation.replace.mockClear();
  navigation.search = new URLSearchParams();
});

const ID = "Username, email or mobile number";

// GROUP-A-UI-FIX-001: single-step sign-in — the password field is there from the start.
async function passwordStep(user = USER) {
  await userEvent.type(await screen.findByLabelText(ID), user);
  return screen.getByLabelText("Password");
}

describe("Sign in", () => {
  it("confirms a sign-out once and takes the marker out of the address (GROUP-B-LEGAL-AND-UX-001)", async () => {
    navigation.pathname = "/platform";
    navigation.search = new URLSearchParams({ signed_out: "1" });
    show(<Login context="platform" />, (a) => (a.data.persona = "signed_out"));
    expect(await screen.findByText("You have signed out.")).toBeTruthy();
    // Removed at once, so a refresh or a later visit does not repeat it, and without a
    // route navigation (which would re-render the form and lose the confirmation).
    await waitFor(() => expect(replaceState).toHaveBeenCalledWith(window.history.state, "", "/platform"));
    expect(navigation.replace).not.toHaveBeenCalled();
    expect(screen.getByText("You have signed out.")).toBeTruthy();
  });

  it("keeps a safe next while removing the sign-out marker", async () => {
    navigation.pathname = "/";
    navigation.search = new URLSearchParams({ signed_out: "1", next: "/dashboard" });
    show(<Login />, (a) => (a.data.persona = "signed_out"));
    await waitFor(() =>
      expect(replaceState).toHaveBeenCalledWith(window.history.state, "", "/?next=%2Fdashboard"),
    );
  });

  it("confirms a sign-out whose marker reaches a form already on screen", async () => {
    navigation.pathname = "/";
    navigation.search = new URLSearchParams({ next: "/dashboard" });
    const api = mockApi();
    api.data.persona = "signed_out";
    const view = render(<SessionProvider><Login /></SessionProvider>);
    await screen.findByLabelText("Password");
    navigation.search = new URLSearchParams({ signed_out: "1" });
    view.rerender(<SessionProvider><Login /></SessionProvider>);
    expect(await screen.findByText("You have signed out.")).toBeTruthy();
  });

  it("shows no sign-out confirmation on an ordinary visit", async () => {
    navigation.pathname = "/platform";
    show(<Login context="platform" />, (a) => (a.data.persona = "signed_out"));
    expect(await screen.findByLabelText("Password")).toBeTruthy();
    expect(screen.queryByText("You have signed out.")).toBeNull();
    expect(replaceState).not.toHaveBeenCalled();
  });

  it("no longer announces a separate password step", async () => {
    show(<Login />, (a) => (a.data.persona = "signed_out"));
    await userEvent.type(await screen.findByLabelText(ID), USER);
    expect(screen.queryByText(/password next/)).toBeNull();
  });

  it("shows one form with no sign-in method tabs", async () => {
    show(<Login />, (a) => (a.data.persona = "signed_out"));
    await screen.findByLabelText(ID);
    expect(screen.queryByRole("group", { name: /method/i })).toBeNull();
    for (const name of ["Password", "Email code", "Mobile code"]) {
      expect(screen.queryByRole("button", { name })).toBeNull();
    }
    // Identifier, password, show/hide, Sign in and Forgot password all on first load.
    expect(screen.getByLabelText("Password")).toBeTruthy();
    expect(screen.getByRole("button", { name: "Show password" })).toBeTruthy();
    expect(screen.getByRole("button", { name: "Sign in" })).toBeTruthy();
    expect(screen.queryByRole("button", { name: "Continue" })).toBeNull();
    expect(screen.getByRole("link", { name: "Forgot your password?" })).toBeTruthy();
    expect(
      screen.getByText("Sign in with your username, verified email address or mobile number and your password."),
    ).toBeTruthy();
  });

  it("offers registration only at the institutional entry", async () => {
    show(<Login />, (a) => (a.data.persona = "signed_out"));
    expect((await screen.findByRole("link", { name: "Create an account" })).getAttribute("href")).toBe("/register");
  });

  it("offers no public registration at the platform entry", async () => {
    show(<Login context="platform" />, (a) => (a.data.persona = "signed_out"));
    await screen.findByRole("heading", { name: "Platform Administration Sign In" });
    expect(screen.queryByRole("link", { name: "Create an account" })).toBeNull();
    expect(screen.queryByText(/New here\?/)).toBeNull();
    expect(screen.getByRole("link", { name: "Forgot your password?" })).toBeTruthy();
  });

  it("signs in with a username and password, using the pre-sign-in CSRF token", async () => {
    const api = show(<Login />, (a) => (a.data.persona = "signed_out"));
    await userEvent.type(await passwordStep(), PASSWORD);
    await userEvent.click(screen.getByRole("button", { name: "Sign in" }));
    await waitFor(() => expect(navigation.replace).toHaveBeenCalledWith("/dashboard"));
    const login = api.writes().find((call) => call.path === "/auth/login/password")!;
    expect(login.headers["X-CSRF-Token"]).toBe(api.data.loginCsrf);
    expect(login.body).toEqual({ identifier_type: "username", identifier: USER, password: PASSWORD });
    expect(JSON.stringify([{ ...localStorage }, { ...sessionStorage }])).not.toContain(PASSWORD);
    // Nothing was sent to decide the method: the first call is the sign-in itself.
    expect(api.writes().filter((c) => c.path.startsWith("/auth/login"))).toHaveLength(1);
  });

  it("keeps the identifier for password managers and lets it be edited", async () => {
    show(<Login />, (a) => (a.data.persona = "signed_out"));
    const password = (await passwordStep()) as HTMLInputElement;
    const id = screen.getByLabelText(ID) as HTMLInputElement;
    expect(id.readOnly).toBe(false);
    expect(id.autocomplete).toBe("username");
    expect(password.autocomplete).toBe("current-password");
    await userEvent.type(id, "2");
    expect(id.value).toBe(`${USER}2`);
  });

  it("asks for the password without calling the server", async () => {
    const api = show(<Login />, (a) => (a.data.persona = "signed_out"));
    await passwordStep();
    await userEvent.click(screen.getByRole("button", { name: "Sign in" }));
    expect(screen.getByText("Enter your password.")).toBeTruthy();
    expect(api.writes().filter((c) => c.path.startsWith("/auth/login"))).toHaveLength(0);
  });

  it("shows and hides the password", async () => {
    show(<Login />, (a) => (a.data.persona = "signed_out"));
    const input = (await passwordStep()) as HTMLInputElement;
    expect(input.type).toBe("password");
    await userEvent.click(screen.getByRole("button", { name: "Show password" }));
    expect(input.type).toBe("text");
    await userEvent.click(screen.getByRole("button", { name: "Hide password" }));
    expect(input.type).toBe("password");
  });

  it("goes only to a same-site address after signing in", async () => {
    navigation.search = new URLSearchParams({ next: "https://evil.example/x" });
    show(<Login />, (a) => (a.data.persona = "signed_out"));
    await userEvent.type(await passwordStep(), PASSWORD);
    await userEvent.click(screen.getByRole("button", { name: "Sign in" }));
    await waitFor(() => expect(navigation.replace).toHaveBeenCalledWith("/dashboard"));
  });

  it("says details did not match without saying why, and does not end a session", async () => {
    const api = show(<Login />, (a) => (a.data.persona = "signed_out"));
    await userEvent.type(await passwordStep(), "wrong wrong wrong");
    await userEvent.click(screen.getByRole("button", { name: "Sign in" }));
    expect(await screen.findByText(/did not match|invalid|not correct|incorrect/i)).toBeTruthy();
    expect(screen.queryByText(/session has ended/i)).toBeNull();
    expect(navigation.replace).not.toHaveBeenCalled();
    expect(api.writes().filter((c) => c.path === "/auth/login/password")).toHaveLength(1);
  });

  it("explains rate limiting", async () => {
    const api = show(<Login />, (a) => (a.data.persona = "signed_out"));
    api.fail("POST /auth/login/password", 429, "Too many attempts.");
    await userEvent.type(await passwordStep(), PASSWORD);
    await userEvent.click(screen.getByRole("button", { name: "Sign in" }));
    expect(await screen.findByText(/too many|try again later|wait/i)).toBeTruthy();
  });

  it("signs in with a verified email and password by default", async () => {
    const api = show(<Login />, (a) => (a.data.persona = "signed_out"));
    await userEvent.type(await passwordStep("N@Example.test"), PASSWORD);
    await userEvent.click(screen.getByRole("button", { name: "Sign in" }));
    await waitFor(() => expect(navigation.replace).toHaveBeenCalledWith("/dashboard"));
    expect(api.writes().find((c) => c.path === "/auth/login/password")!.body).toEqual({
      identifier_type: "email",
      identifier: "N@Example.test",
      password: PASSWORD,
    });
    expect(api.writes().filter((c) => c.path.includes("/otp"))).toHaveLength(0);
  });

  it("signs in with a verified mobile and password", async () => {
    const api = show(<Login />, (a) => (a.data.persona = "signed_out"));
    await userEvent.type(await passwordStep("+91 98000 00000"), PASSWORD);
    await userEvent.click(screen.getByRole("button", { name: "Sign in" }));
    await waitFor(() => expect(navigation.replace).toHaveBeenCalledWith("/dashboard"));
    expect(api.writes().find((c) => c.path === "/auth/login/password")!.body).toEqual({
      identifier_type: "mobile",
      identifier: "+91 98000 00000",
      password: PASSWORD,
    });
  });

  it("sends a platform owner to platform administration after signing in at /platform", async () => {
    show(<Login context="platform" />, (a) => {
      a.data.persona = "signed_out";
      a.data.loginPersona = "owner";
    });
    await userEvent.type(await passwordStep(), PASSWORD);
    await userEvent.click(screen.getByRole("button", { name: "Sign in" }));
    await waitFor(() => expect(navigation.replace).toHaveBeenCalledWith("/platform"));
  });

  it("sends an owner whose email is not verified to verify it", async () => {
    show(<Login context="platform" />, (a) => {
      a.data.persona = "signed_out";
      a.data.loginPersona = "owner_pending";
    });
    await userEvent.type(await passwordStep(), PASSWORD);
    await userEvent.click(screen.getByRole("button", { name: "Sign in" }));
    await waitFor(() => expect(navigation.replace).toHaveBeenCalledWith("/account/contacts"));
  });

  it("still honours a requested same-site destination", async () => {
    navigation.search = new URLSearchParams({ next: "/account/sessions" });
    show(<Login context="platform" />, (a) => {
      a.data.persona = "signed_out";
      a.data.loginPersona = "owner";
    });
    await userEvent.type(await passwordStep(), PASSWORD);
    await userEvent.click(screen.getByRole("button", { name: "Sign in" }));
    await waitFor(() => expect(navigation.replace).toHaveBeenCalledWith("/account/sessions"));
  });

  it("titles the two entry points but renders one shared form", async () => {
    show(<Login />, (a) => (a.data.persona = "signed_out"));
    expect(await screen.findByRole("heading", { name: "Institutional Sign In" })).toBeTruthy();
    expect(screen.getByLabelText(ID)).toBeTruthy();
  });

  it("refuses a platform operator at the institutional entry without leaving a session", async () => {
    const api = show(<Login />, (a) => {
      a.data.persona = "signed_out";
      a.data.loginPersona = "owner";
    });
    await userEvent.type(await passwordStep(), PASSWORD);
    await userEvent.click(screen.getByRole("button", { name: "Sign in" }));
    const link = await screen.findByRole("link", { name: "Go to Platform Administration sign-in" });
    expect(link.getAttribute("href")).toBe("/platform");
    expect(api.writes().some((call) => call.path === "/auth/logout")).toBe(true);
    expect(api.data.persona).toBe("signed_out");
    expect(navigation.replace).not.toHaveBeenCalled();
  });

  it("refuses an institutional account at the platform entry without leaving a session", async () => {
    const api = show(<Login context="platform" />, (a) => (a.data.persona = "signed_out"));
    expect(await screen.findByRole("heading", { name: "Platform Administration Sign In" })).toBeTruthy();
    await userEvent.type(await passwordStep(), PASSWORD);
    await userEvent.click(screen.getByRole("button", { name: "Sign in" }));
    const link = await screen.findByRole("link", { name: "institutional sign-in page" });
    expect(link.getAttribute("href")).toBe("/");
    expect(api.writes().some((call) => call.path === "/auth/logout")).toBe(true);
    expect(api.data.persona).toBe("signed_out");
    expect(navigation.replace).not.toHaveBeenCalled();
  });

  it("requests an email code without claiming it was delivered, then signs in", async () => {
    const api = show(<Login />, (a) => (a.data.persona = "signed_out"));
    await passwordStep("n@example.test");
    await userEvent.click(screen.getByRole("button", { name: "Email me a sign-in code instead" }));
    expect(await screen.findByText(/asked for a 6-digit code/)).toBeTruthy();
    expect(screen.queryByText(/code was sent/)).toBeNull();
    expect(screen.queryByLabelText("Password")).toBeNull();
    await userEvent.type(screen.getByLabelText("6-digit code"), "123456");
    await userEvent.click(screen.getByRole("button", { name: "Sign in" }));
    await waitFor(() => expect(navigation.replace).toHaveBeenCalledWith("/dashboard"));
    const otp = api.writes().find((c) => c.path === "/auth/login/email/otp")!;
    expect(otp.body).toEqual({ email: "n@example.test" });
    expect(otp.headers["X-CSRF-Token"]).toBe(api.data.loginCsrf);
  });

  it("signs in with a mobile code", async () => {
    const api = show(<Login />, (a) => (a.data.persona = "signed_out"));
    await passwordStep("+919800000000");
    await userEvent.click(screen.getByRole("button", { name: "Text me a sign-in code instead" }));
    await userEvent.type(await screen.findByLabelText("6-digit code"), "123456");
    await userEvent.click(screen.getByRole("button", { name: "Sign in" }));
    await waitFor(() => expect(navigation.replace).toHaveBeenCalledWith("/dashboard"));
    expect(api.writes().find((c) => c.path === "/auth/login/mobile/otp")!.body).toEqual({
      mobile_number: "+919800000000",
    });
  });

  it("reads an all-digit value as a mobile number, or as a username when asked", async () => {
    const api = show(<Login />, (a) => (a.data.persona = "signed_out"));
    await userEvent.type(await screen.findByLabelText(ID), "9800000000");
    expect(screen.getByText("Is this your username, not a mobile number?")).toBeTruthy();
    await userEvent.click(screen.getByRole("button", { name: "Use it as a username" }));
    await userEvent.type(screen.getByLabelText("Password"), PASSWORD);
    await userEvent.click(screen.getByRole("button", { name: "Sign in" }));
    await waitFor(() =>
      expect(api.writes().find((c) => c.path === "/auth/login/password")!.body).toEqual({
        identifier_type: "username",
        identifier: "9800000000",
        password: PASSWORD,
      }),
    );
  });

  it("offers a compact resend action beside Start again on the code step", async () => {
    show(<Login />, (a) => (a.data.persona = "signed_out"));
    await passwordStep("n@example.test");
    await userEvent.click(screen.getByRole("button", { name: "Email me a sign-in code instead" }));
    const resend = await screen.findByRole("button", { name: /^Resend (code|in \d+s)$/ });
    const back = screen.getByRole("button", { name: "Start again" });
    expect(resend.parentElement).toBe(back.parentElement);
    expect(resend.className).toContain("whitespace-nowrap");
  });

  it("rejects a wrong mobile code", async () => {
    show(<Login />, (a) => (a.data.persona = "signed_out"));
    await passwordStep("+919800000000");
    await userEvent.click(screen.getByRole("button", { name: "Text me a sign-in code instead" }));
    await userEvent.type(await screen.findByLabelText("6-digit code"), "000000");
    await userEvent.click(screen.getByRole("button", { name: "Sign in" }));
    expect(await screen.findByText(/That code is not correct, or it has expired/)).toBeTruthy();
    expect(screen.queryByText(/username or password/i)).toBeNull();
    expect(navigation.replace).not.toHaveBeenCalled();
  });

  it("shows provider unavailability plainly", async () => {
    const api = show(<Login />, (a) => (a.data.persona = "signed_out"));
    api.fail("POST /auth/login/mobile/otp", 503, "Not configured.");
    await passwordStep("+919800000000");
    await userEvent.click(screen.getByRole("button", { name: "Text me a sign-in code instead" }));
    expect(await screen.findByText(/temporarily unavailable|not available|unavailable/i)).toBeTruthy();
  });

  it("refuses an identifier it cannot recognise without calling the server", async () => {
    const api = show(<Login />, (a) => (a.data.persona = "signed_out"));
    await userEvent.type(await screen.findByLabelText("Password"), PASSWORD);
    await userEvent.click(screen.getByRole("button", { name: "Sign in" }));
    expect(screen.getByText("Enter your username, email address or mobile number.")).toBeTruthy();
    await userEvent.type(screen.getByLabelText(ID), "not valid!");
    await userEvent.click(screen.getByRole("button", { name: "Sign in" }));
    expect(screen.getByText(/Enter a username \(letters, digits/)).toBeTruthy();
    expect((screen.getByLabelText(ID) as HTMLInputElement).getAttribute("aria-invalid")).toBe("true");
    await userEvent.clear(screen.getByLabelText(ID));
    await userEvent.type(screen.getByLabelText(ID), "+12");
    await userEvent.click(screen.getByRole("button", { name: "Sign in" }));
    expect(screen.getByText("Enter a valid mobile number.")).toBeTruthy();
    expect(api.writes().filter((c) => c.path.startsWith("/auth/login"))).toHaveLength(0);
  });

  it("offers no multi-factor or authenticator step", async () => {
    show(<Login />, (a) => (a.data.persona = "signed_out"));
    await screen.findByLabelText(ID);
    expect(document.body.textContent).not.toMatch(/authenticator|TOTP|MFA|two-factor/i);
    await passwordStep();
    expect(document.body.textContent).not.toMatch(/authenticator|TOTP|MFA|two-factor/i);
  });
});

async function names() {
  await userEvent.type(await screen.findByLabelText("First name"), "N");
  await userEvent.type(screen.getByLabelText("Last name"), "U");
}

describe("Registration", () => {
  it("shows one form with no registration method tabs", async () => {
    show(<Register />, (a) => (a.data.persona = "signed_out"));
    await screen.findByLabelText(ID);
    expect(screen.queryByRole("group", { name: /method/i })).toBeNull();
    for (const name of ["Username", "Email", "Mobile"]) {
      expect(screen.queryByRole("button", { name })).toBeNull();
    }
    expect(screen.queryByLabelText("Password")).toBeNull();
  });

  it("checks a username and refuses one that is taken", async () => {
    const api = show(<Register />, (a) => (a.data.persona = "signed_out"));
    await names();
    await userEvent.type(screen.getByLabelText(ID), "taken");
    await userEvent.click(screen.getByRole("button", { name: "Continue" }));
    expect(await screen.findByText("Already in use.")).toBeTruthy();
    expect(screen.queryByLabelText("Password")).toBeNull();
    expect(api.writes().filter((c) => c.path === "/auth/register/username")).toHaveLength(0);
  });

  it("registers with a username and password once the username is available", async () => {
    const api = show(<Register />, (a) => (a.data.persona = "signed_out"));
    await names();
    await userEvent.type(screen.getByLabelText(ID), "new.person");
    await userEvent.click(screen.getByRole("button", { name: "Continue" }));
    expect(await screen.findByText("This username is available.")).toBeTruthy();
    await userEvent.type(screen.getByLabelText("Password"), "short");
    await userEvent.type(screen.getByLabelText("Confirm password"), "different");
    await userEvent.click(screen.getByRole("button", { name: "Create account" }));
    expect(screen.getByText("Use at least 12 characters.")).toBeTruthy();
    expect(screen.getByText("The two passwords do not match.")).toBeTruthy();
    await userEvent.clear(screen.getByLabelText("Password"));
    await userEvent.clear(screen.getByLabelText("Confirm password"));
    await userEvent.type(screen.getByLabelText("Password"), PASSWORD);
    await userEvent.type(screen.getByLabelText("Confirm password"), PASSWORD);
    await userEvent.click(screen.getByRole("button", { name: "Create account" }));
    expect(await screen.findByText(/does not give access/i)).toBeTruthy();
    const call = api.writes().find((c) => c.path === "/auth/register/username")!;
    expect(call.body).toEqual({
      first_name: "N",
      last_name: "U",
      username: "new.person",
      password: PASSWORD,
      password_confirmation: PASSWORD,
    });
    expect(call.headers["X-CSRF-Token"]).toBe(api.data.loginCsrf);
  });

  it("refuses a malformed username before asking the server", async () => {
    const api = show(<Register />, (a) => (a.data.persona = "signed_out"));
    await names();
    await userEvent.type(screen.getByLabelText(ID), "ab");
    await userEvent.click(screen.getByRole("button", { name: "Continue" }));
    expect(screen.getByText("A username has 3 to 32 characters.")).toBeTruthy();
    expect(api.calls.filter((c) => c.path === "/auth/username-availability")).toHaveLength(0);
  });

  it("registers by email code, asks for no password, and states that no access is granted", async () => {
    const api = show(<Register />, (a) => (a.data.persona = "signed_out"));
    await names();
    await userEvent.type(screen.getByLabelText(ID), "n@example.test");
    expect(screen.queryByLabelText("Password")).toBeNull();
    await userEvent.click(screen.getByRole("button", { name: "Send verification code" }));
    expect(screen.queryByLabelText("Password")).toBeNull();
    await userEvent.type(await screen.findByLabelText("6-digit code"), "123456");
    await userEvent.click(screen.getByRole("button", { name: /verify|create|finish|register/i }));
    expect(await screen.findByText(/no access|does not give|not been given access|not.*access/i)).toBeTruthy();
    // One intent, however many times the code is asked for.
    expect(api.writes().filter((c) => c.path === "/auth/register/email")).toHaveLength(1);
  });

  it("registers by mobile code with a single registration intent", async () => {
    const api = show(<Register />, (a) => (a.data.persona = "signed_out"));
    await names();
    await userEvent.type(screen.getByLabelText(ID), "+91 98000 00000");
    await userEvent.click(screen.getByRole("button", { name: "Send verification code" }));
    await userEvent.type(await screen.findByLabelText("6-digit code"), "123456");
    await userEvent.click(screen.getByRole("button", { name: /verify|create/i }));
    expect(await screen.findByText(/does not give access/i)).toBeTruthy();
    expect(api.writes().filter((c) => c.path === "/auth/register/mobile")).toHaveLength(1);
    expect(api.writes().find((c) => c.path === "/auth/register/mobile")!.body).toMatchObject({
      mobile_number: "+91 98000 00000",
    });
  });

  it("asks for names before anything is sent", async () => {
    const api = show(<Register />, (a) => (a.data.persona = "signed_out"));
    await userEvent.type(await screen.findByLabelText(ID), "n@example.test");
    await userEvent.click(screen.getByRole("button", { name: "Send verification code" }));
    expect(screen.getByText("Enter your first name.")).toBeTruthy();
    expect(screen.getByText("Enter your last name.")).toBeTruthy();
    expect(api.writes().filter((c) => c.path.startsWith("/auth/register"))).toHaveLength(0);
  });

  it("offers no multi-factor or authenticator step", async () => {
    show(<Register />, (a) => (a.data.persona = "signed_out"));
    await screen.findByLabelText(ID);
    expect(document.body.textContent).not.toMatch(/authenticator|TOTP|MFA|two-factor/i);
  });
});

describe("Password recovery", () => {
  it("gives the same answer whatever the account", async () => {
    show(<ForgotPassword />, (a) => (a.data.persona = "signed_out"));
    await userEvent.type(await screen.findByLabelText(/username|email|mobile/i), "anyone@example.test");
    await userEvent.click(screen.getByRole("button", { name: /send|reset|continue/i }));
    expect(await screen.findByText(/if .*match/i)).toBeTruthy();
  });

  it("removes the token from the address and never puts it on screen", async () => {
    window.history.replaceState(null, "", "/reset-password?token=good-recovery-token");
    show(<ResetPassword />, (a) => (a.data.persona = "signed_out"));
    await screen.findByLabelText("New password");
    expect(window.location.search).toBe("");
    expect(document.body.innerHTML).not.toContain("good-recovery-token");
  });
});

describe("Account: contacts, sessions and password", () => {
  it("lists verified contacts masked", async () => {
    show(<Contacts />);
    expect(await screen.findByText("t***@example.test")).toBeTruthy();
    expect(screen.getByText("None verified")).toBeTruthy();
  });

  it("asks to confirm identity, then repeats the password change", async () => {
    const api = show(
      <>
        <ReauthPrompt />
        <PasswordChange />
      </>,
      (a) => (a.data.fresh = false),
    );
    await userEvent.type(await screen.findByLabelText("Current password"), PASSWORD);
    await userEvent.type(screen.getByLabelText("New password"), "another long synthetic one");
    await userEvent.type(screen.getByLabelText("Confirm new password"), "another long synthetic one");
    await userEvent.click(screen.getByRole("button", { name: "Change password" }));
    expect(await screen.findByText("Confirm it is you")).toBeTruthy();
    await userEvent.type(await screen.findByLabelText("Your password"), PASSWORD);
    await userEvent.click(screen.getByRole("button", { name: "Confirm with password" }));
    expect(await screen.findByText(/password was changed/i)).toBeTruthy();
    expect(api.writes().filter((c) => c.path === "/auth/password/change")).toHaveLength(2);
  });

  it("revokes another session and keeps this one", async () => {
    const api = show(<Sessions />);
    const table = await screen.findByRole("table", { name: "Active sessions" });
    const rows = within(table).getAllByRole("row");
    expect(within(table).getByText("This device")).toBeTruthy();
    await userEvent.click(within(rows[2]).getByRole("button", { name: "Sign out" }));
    await userEvent.click(within(screen.getByRole("dialog")).getByRole("button", { name: "Sign out" }));
    await waitFor(() => expect(api.data.sessions).toHaveLength(1));
    expect(navigation.replace).not.toHaveBeenCalled();
  });

  it("signs out this device and leaves for the sign-in page", async () => {
    show(<Sessions />);
    await userEvent.click(await screen.findByRole("button", { name: "Sign out here" }));
    await userEvent.click(within(screen.getByRole("dialog")).getByRole("button", { name: "Sign out" }));
    await waitFor(() => expect(navigation.replace).toHaveBeenCalledWith("/"));
  });
});
