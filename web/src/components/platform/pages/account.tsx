"use client";

import { Contacts } from "@/components/account/contacts";
import { PasswordChange } from "@/components/account/password-change";
import { Sessions } from "@/components/account/sessions";
import { useState, type FormEvent } from "react";

import { useAction } from "@/components/api-states";
import { updateOwnName } from "@/lib/api/platform";
import { useSession } from "@/lib/session";

import { displayName } from "../shell";
import { Badge, Callout, FailureCallout, Field, PageHeading, Panel, Tabs, buttonProps } from "../ui";
import { PLATFORM_ROLES } from "./operators";

const roleLabel = (code: string) => PLATFORM_ROLES.find(([c]) => c === code)?.[1] ?? code;

/**
 * Page 13 — My Account (/platform/account). Profile from GET /auth/me; Security and
 * Sessions are the existing, approved account flows (password change with recent sign-in
 * check, verified contacts, session list and revocation), shown inside the Platform frame.
 */
export function PlatformAccount() {
  const { status } = useSession();
  if (status.state !== "ready") return null;
  const me = status.me;
  const name = displayName(me);
  const initials = name
    ? name
        .split(/\s+/)
        .slice(0, 2)
        .map((part) => part[0]?.toUpperCase())
        .join("")
    : "?";

  return (
    <>
      <PageHeading
        title="My Account"
        back={{ href: "/platform", label: "Back to Overview" }}
        description="Current operator profile, password security and session management."
      />
      <Tabs
        label="Account sections"
        tabs={[
          { key: "profile", label: "Profile" },
          { key: "security", label: "Security" },
          { key: "sessions", label: "Sessions" },
        ]}
      >
        {(tab) =>
          tab === "profile" ? (
            <Panel title="Operator Profile" icon="account">
              <div className="pa-account-hero">
                <span className="pa-avatar" aria-hidden="true">
                  {initials}
                </span>
                <div>
                  <h3>{name ?? "Display name not set"}</h3>
                  <p>{me.platform_roles.map(roleLabel).join(", ") || "No active platform role"}</p>
                  <Badge tone={me.user.account_status === "ACTIVE" ? "green" : "orange"}>
                    {me.user.account_status === "ACTIVE" ? "Active" : me.user.account_status}
                  </Badge>
                </div>
              </div>
              <dl className="pa-data-grid">
                <div>
                  <dt>Display name</dt>
                  <dd>{name ?? "Not set in your profile"}</dd>
                </div>
                <div>
                  <dt>Username</dt>
                  <dd>{me.user.username ?? "None"}</dd>
                </div>
                <div>
                  <dt>Platform roles</dt>
                  <dd>{me.platform_roles.join(", ") || "None"}</dd>
                </div>
                <div>
                  <dt>Login email</dt>
                  <dd>
                    {me.user.login_email ?? "None"}{" "}
                    {me.user.login_email && (
                      <Badge tone={me.user.email_verified ? "green" : "orange"}>
                        {me.user.email_verified ? "Verified" : "Not verified"}
                      </Badge>
                    )}
                  </dd>
                </div>
              </dl>
              <p className="pa-muted pa-tiny" style={{ marginTop: 16 }}>
                Display names come from profile data, never from usernames or email addresses.
              </p>
              <NameEditor first={me.user.first_name ?? ""} last={me.user.last_name ?? ""} />
            </Panel>
          ) : tab === "security" ? (
            <>
              <Panel title="Change Password" icon="lock">
                <div className="pa-embedded">
                  <PasswordChange />
                </div>
              </Panel>
              <Panel title="Verified Contacts & Recovery" icon="mail">
                <div className="pa-embedded">
                  <Contacts />
                </div>
              </Panel>
            </>
          ) : (
            <Panel title="Active Sessions" icon="history">
              <div className="pa-embedded">
                <Sessions showHeader={false} />
              </div>
            </Panel>
          )
        }
      </Tabs>
    </>
  );
}

/**
 * GROUP-C-PLATFORM-OPERATIONS-001: correct your own first and last name (PATCH
 * /auth/me/profile). Only these two fields change; the change is audited and the profile
 * is re-read from the server, so every screen shows the stored name.
 */
function NameEditor({ first, last }: { first: string; last: string }) {
  const [editing, setEditing] = useState(false);
  const [values, setValues] = useState({ first_name: first, last_name: last });
  const [error, setError] = useState<string>();
  const [saved, setSaved] = useState(false);
  const { pending, failure, run } = useAction();

  async function save(event: FormEvent) {
    event.preventDefault();
    const body = { first_name: values.first_name.trim(), last_name: values.last_name.trim() };
    if (!body.first_name || !body.last_name) {
      setError("Enter both your first and last name.");
      return;
    }
    setError(undefined);
    const result = await run(() => updateOwnName(body));
    if (result?.ok) {
      setSaved(true);
      setEditing(false);
    }
  }

  if (!editing) {
    return (
      <div className="pa-name-editor">
        {saved && (
          <Callout tone="success" role="status">
            Your name was updated.
          </Callout>
        )}
        <button
          type="button"
          {...buttonProps("secondary")}
          onClick={() => {
            setValues({ first_name: first, last_name: last });
            setSaved(false);
            setEditing(true);
          }}
        >
          Edit name
        </button>
      </div>
    );
  }
  return (
    <form className="pa-name-editor" onSubmit={save} noValidate aria-label="Edit your name">
      {failure && <FailureCallout failure={failure} />}
      <div className="pa-form-row">
        <Field label="First name" required error={error && !values.first_name.trim() ? error : undefined}>
          {(props) => (
            <input {...props} autoComplete="given-name" maxLength={100} value={values.first_name} onChange={(e) => setValues({ ...values, first_name: e.target.value })} />
          )}
        </Field>
        <Field label="Last name" required error={error && !values.last_name.trim() ? error : undefined}>
          {(props) => (
            <input {...props} autoComplete="family-name" maxLength={100} value={values.last_name} onChange={(e) => setValues({ ...values, last_name: e.target.value })} />
          )}
        </Field>
      </div>
      <div className="pa-form-actions">
        <button type="submit" {...buttonProps("primary")} disabled={pending}>
          {pending ? "Saving…" : "Save name"}
        </button>
        <button type="button" {...buttonProps("link")} onClick={() => setEditing(false)} disabled={pending}>
          Cancel
        </button>
      </div>
      <p className="pa-muted pa-tiny">Only your name changes. Roles, username and contacts are not affected.</p>
    </form>
  );
}
