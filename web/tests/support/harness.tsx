import { render } from "@testing-library/react";
import type { ReactElement } from "react";
import { vi } from "vitest";

import { TrustProvider } from "@/components/trusts/trust-shell";
import type { Organization } from "@/lib/api/organizations";
import { SessionContext } from "@/lib/session";

import { createData, handle, meFor } from "./mock-api.mjs";

export type Call = {
  method: string;
  path: string;
  body: Record<string, unknown> | undefined;
  headers: Record<string, string>;
};

/** Replace `fetch` with the synthetic API, recording what the UI sends. */
export function mockApi() {
  const data = createData();
  const calls: Call[] = [];
  const failures = new Map<string, { status: number; body: unknown } | "offline">();

  vi.stubGlobal("fetch", async (url: string, init: RequestInit) => {
    const method = init?.method ?? "GET";
    const path = url.replace(/^.*\/api\/v1/, "");
    // A file upload is multipart: record its fields (and the file) rather than parsing JSON.
    const body =
      init?.body instanceof FormData
        ? Object.fromEntries(init.body.entries())
        : init?.body
          ? JSON.parse(String(init.body))
          : undefined;
    calls.push({ method, path, body, headers: (init?.headers ?? {}) as Record<string, string> });
    const failure = failures.get(`${method} ${path.split("?")[0]}`);
    if (failure === "offline") throw new TypeError("offline");
    const result = failure ?? handle(data, method, url, body, init?.headers as Record<string, string>);
    // Serialised, as over a real network: later changes cannot alter the screen.
    return new Response(JSON.stringify(result.body), { status: result.status });
  });

  return {
    data,
    calls,
    writes: () => calls.filter((call) => call.method !== "GET"),
    /** Requests other than fetching the CSRF token. */
    sent: () => calls.filter((call) => call.path !== "/auth/csrf" && call.path !== "/auth/login/csrf"),
    /** A fixed answer for one route, for endpoints the synthetic API does not model. */
    reply(route: string, status: number, body: unknown) {
      failures.set(route, { status, body });
    },
    fail(route: string, status: number, message = "Refused.") {
      failures.set(route, { status, body: { code: "X", message, details: null } });
    },
    offline(route: string) {
      failures.set(route, "offline");
    },
    recover: () => failures.clear(),
  };
}

export type Persona = "superadmin" | "viewer" | "owner";

/** A resolved session, without going through the provider. */
export function signedInAs(ui: ReactElement, persona: Persona = "superadmin") {
  const data = createData();
  data.persona = persona;
  return (
    <SessionContext.Provider
      value={{
        status: { state: "ready", me: meFor(data) },
        retry: () => {},
        signOut: async () => ({ ok: true, data: { status: "signed_out" } }),
      }}
    >
      {ui}
    </SessionContext.Provider>
  );
}

export function renderInTrust(
  ui: ReactElement,
  trust: Organization = createData().organizations[0] as Organization,
  reload: () => Promise<void> = async () => {},
  persona: Persona = "superadmin",
) {
  return render(
    signedInAs(<TrustProvider value={{ trust, reload }}>{ui}</TrustProvider>, persona),
  );
}
