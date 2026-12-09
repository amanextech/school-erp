"use client";

import { useEffect, useState } from "react";

import { Button, Panel, buttonClass } from "@/design-system";
import { loginAvailability, loginPath } from "@/lib/api/auth";

/** Sign-in is done by an external identity provider; there is no password form here. */
export function SignInPanel({
  next,
  onRetry,
  title = "Sign in required",
  headingLevel,
  newTab,
}: {
  next: string;
  onRetry: () => void;
  title?: string;
  headingLevel?: "h1" | "h2";
  /** Keep this page, and anything it holds only in memory, open while signing in. */
  newTab?: boolean;
}) {
  const [login, setLogin] = useState<Awaited<ReturnType<typeof loginAvailability>>>();

  useEffect(() => {
    let wanted = true;
    void loginAvailability().then((result) => wanted && setLogin(result));
    return () => {
      wanted = false;
    };
  }, []);

  return (
    <Panel title={title} headingLevel={headingLevel} role="alert">
      <p>
        You are not signed in, your session has expired, or your account cannot currently sign
        in. Records are shown only to signed-in, authorised users.
      </p>
      {login === "not_configured" && (
        <p className="font-medium text-primary">
          Sign-in has not been set up yet. Your administrator needs to connect an identity
          provider before anyone can sign in.
        </p>
      )}
      {login === "unknown" && (
        <p className="font-medium text-primary">
          The sign-in service could not be reached. Check your connection, then check again.
        </p>
      )}
      <div className="flex flex-wrap gap-2">
        {login === "available" && (
          // A full navigation: the server redirects to the identity provider.
          <a
            href={loginPath(next)}
            className={buttonClass("primary")}
            {...(newTab && { target: "_blank", rel: "noopener" })}
          >
            {newTab ? "Sign in (opens a new tab)" : "Sign in"}
          </a>
        )}
        <Button onClick={onRetry}>Check again</Button>
      </div>
    </Panel>
  );
}
