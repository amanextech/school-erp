"use client";

import { useRouter } from "next/navigation";
import { useEffect, useRef, useState } from "react";

import { ActionError, FailureState, useAction } from "@/components/api-states";
import { SignInPanel } from "@/components/sign-in";
import { BrandLogo, Button, DetailList, LoadingState, Notice, Panel } from "@/design-system";
import { acceptInvitation, checkInvitation, type InvitationDetails } from "@/lib/api/auth";
import type { ApiFailure } from "@/lib/api/client";
import { formatDateTime } from "@/lib/format";
import { useSession } from "@/lib/session";

/**
 * Sign-in opens in a new tab so that this one keeps the invitation in memory. The
 * new tab goes to the home page: the invitation is not passed to it.
 */
const AFTER_SIGN_IN = "/";

const CLOSED: Record<string, [title: string, text: string]> = {
  INVITATION_EXPIRED: ["This invitation has expired", "Ask the person who invited you for a new one."],
  INVITATION_REVOKED: ["This invitation was withdrawn", "Ask the person who invited you if this was a mistake."],
  INVITATION_ACCEPTED: ["This invitation has already been used", "If you accepted it, sign in to open the Trust."],
  ORGANIZATION_INACTIVE: ["This Trust is not active", "The invitation cannot be accepted at present."],
  NOT_FOUND: ["Invitation not recognised", "Check that you opened the complete link."],
};

type Check =
  | { state: "checking" }
  | { state: "no_token" }
  | { state: "open"; details: InvitationDetails }
  | { state: "failed"; failure: ApiFailure };

export function AcceptInvitation() {
  const router = useRouter();
  const { status, retry, signOut } = useSession();
  // Held in memory only: never in the address, storage, or a log.
  const token = useRef<string | null>(null);
  const [check, setCheck] = useState<Check>({ state: "checking" });
  const [attempt, setAttempt] = useState(0);
  const accepting = useAction();

  useEffect(() => {
    const url = new URL(window.location.href);
    const fromLink = url.searchParams.get("token");
    if (fromLink !== null) {
      token.current = fromLink.trim() || null;
      url.searchParams.delete("token");
      window.history.replaceState(null, "", `${url.pathname}${url.search}`);
    }
  }, []);

  // Checked once the sign-in state is known, because a signed-in request needs CSRF.
  const known = status.state !== "loading";
  const userId = status.state === "ready" ? status.me.user.id : null;

  useEffect(() => {
    if (!known) return;
    let wanted = true;
    void (async () => {
      const value = token.current;
      if (!value) return setCheck({ state: "no_token" });
      const result = await checkInvitation(value);
      if (!wanted) return;
      setCheck(
        result.ok
          ? { state: "open", details: result.data }
          : { state: "failed", failure: result },
      );
    })();
    return () => {
      wanted = false;
    };
  }, [known, userId, attempt]);

  function again() {
    accepting.clear();
    setCheck({ state: "checking" });
    setAttempt((value) => value + 1);
  }

  async function accept() {
    const value = token.current;
    if (!value) return;
    const result = await accepting.run(() => acceptInvitation(value));
    if (!result) return;
    if (result.ok) {
      token.current = null;
      const to = result.data.redirect_to;
      router.replace(to.startsWith("/") && !to.startsWith("//") ? to : "/trusts");
    } else if (result.kind === "conflict" || result.kind === "forbidden") {
      // The invitation may have been withdrawn or have expired in the meantime.
      const latest = await checkInvitation(value);
      if (!latest.ok && latest.code && CLOSED[latest.code]) {
        setCheck({ state: "failed", failure: latest });
      }
    }
  }

  const wrap = (content: React.ReactNode) => (
    <div className="mx-auto max-w-xl space-y-4">
      <div className="-mb-3 -mt-3 flex justify-center">
        <BrandLogo priority className="w-36 sm:w-44" />
      </div>
      {content}
    </div>
  );

  if (check.state === "checking") return wrap(<LoadingState label="Checking your invitation" />);

  if (check.state === "no_token") {
    return wrap(
      <Panel title="Open your invitation link again">
        <p>
          This page needs the complete link from your invitation. For your security the link is
          not remembered after the page is reloaded or left.
        </p>
      </Panel>,
    );
  }

  if (check.state === "failed") {
    const closed = check.failure.code ? CLOSED[check.failure.code] : undefined;
    if (closed) {
      return wrap(
        <Panel title={closed[0]}>
          <p>{closed[1]}</p>
        </Panel>,
      );
    }
    if (check.failure.kind === "unauthenticated") {
      return wrap(
        <SignInPanel
          newTab
          next={AFTER_SIGN_IN}
          onRetry={() => {
            retry();
            again();
          }}
        />,
      );
    }
    return wrap(<FailureState failure={check.failure} onRetry={again} />);
  }

  const { details } = check;
  const me = status.state === "ready" ? status.me : null;

  return wrap(
    <>
      <Panel title={`You’re invited to ${details.organization_name}`}>
        <DetailList
          items={[
            ["Trust", details.organization_name],
            ["Role", details.role_name],
            ["Applies to", details.scope_type === "SCHOOL" ? `School ${details.school_id}` : "Whole Trust"],
            ["Invited email", details.masked_email],
            ["Valid until", formatDateTime(details.expires_at)],
          ]}
        />
        {details.is_super_admin && (
          <Notice tone="warning">
            A Super Administrator has full authority over this Trust and all its schools.
          </Notice>
        )}

        {me && (
          <>
            <p>
              Signed in as <strong className="text-primary">{me.user.login_email}</strong>. You get
              no access until you accept.
            </p>
            {me.is_platform_operator ? (
              <Notice tone="warning">Platform accounts cannot join a Trust.</Notice>
            ) : !me.user.email_verified ? (
              <Notice tone="warning">
                Your email address is not verified, so you cannot accept invitations yet.
              </Notice>
            ) : (
              <>
                <ActionError
                  failure={accepting.failure}
                  forbidden={`This account cannot accept the invitation. Sign in with the invited address (${details.masked_email}).`}
                />
                <div className="flex flex-wrap gap-2">
                  <Button variant="accent" disabled={accepting.pending} onClick={() => void accept()}>
                    {accepting.pending ? "Accepting…" : "Accept invitation"}
                  </Button>
                  <Button disabled={accepting.pending} onClick={() => void signOut()}>
                    Use a different account
                  </Button>
                </div>
              </>
            )}
          </>
        )}
      </Panel>

      {!me && status.state === "signed_out" && (
        <>
          <SignInPanel
            title="Sign in to accept"
            headingLevel="h2"
            newTab
            next={AFTER_SIGN_IN}
            onRetry={() => {
              retry();
              again();
            }}
          />
          <p className="text-sm text-secondary">
            Sign in with the invited email address, then return to this tab to accept. If this tab
            is closed or reloaded, open your invitation link again.
          </p>
        </>
      )}
      {!me && status.state === "unavailable" && (
        <FailureState failure={status.failure} onRetry={retry} />
      )}
    </>,
  );
}
