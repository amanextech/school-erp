"use client";

import { useState, type FormEvent } from "react";

import { ActionError, useAction } from "@/components/api-states";
import { Button, Card, FormField, Input, Notice } from "@/design-system";
import { updateOwnName } from "@/lib/api/platform";
import { useSession } from "@/lib/session";

/**
 * Allows an authenticated user to update their own first and last name in My Account
 * via PATCH /api/v1/auth/me/profile without altering username, contacts or roles.
 */
export function ProfileNameCard() {
  const { status } = useSession();
  const me = status.state === "ready" ? status.me : null;
  const [editing, setEditing] = useState(false);
  const [firstName, setFirstName] = useState("");
  const [lastName, setLastName] = useState("");
  const [errors, setErrors] = useState<{ first?: string; last?: string }>({});
  const [saved, setSaved] = useState(false);
  const { pending, failure, run } = useAction();

  if (!me) return null;

  const currentFirst = me.user.first_name ?? "";
  const currentLast = me.user.last_name ?? "";
  const fullName = [currentFirst, currentLast].filter(Boolean).join(" ") || "Not set";

  function startEdit() {
    setFirstName(currentFirst);
    setLastName(currentLast);
    setErrors({});
    setSaved(false);
    setEditing(true);
  }

  async function save(event: FormEvent) {
    event.preventDefault();
    const first = firstName.trim();
    const last = lastName.trim();
    const nextErrors = {
      first: first ? undefined : "Enter your first name.",
      last: last ? undefined : "Enter your last name.",
    };
    setErrors(nextErrors);
    if (nextErrors.first || nextErrors.last) return;

    const result = await run(() => updateOwnName({ first_name: first, last_name: last }));
    if (result?.ok) {
      setSaved(true);
      setEditing(false);
    }
  }

  return (
    <Card title="Profile details">
      {!editing ? (
        <div className="space-y-3">
          <div className="text-sm">
            <span className="text-secondary">Full name: </span>
            <strong data-testid="account-profile-name">{fullName}</strong>
          </div>
          {saved && (
            <Notice tone="success">
              Your profile name was updated.
            </Notice>
          )}
          <Button type="button" variant="secondary" onClick={startEdit}>
            Edit name
          </Button>
        </div>
      ) : (
        <form onSubmit={save} noValidate className="space-y-4">
          <div className="grid gap-4 sm:grid-cols-2">
            <FormField label="First name" error={errors.first}>
              {(props) => (
                <Input
                  {...props}
                  autoComplete="given-name"
                  maxLength={100}
                  value={firstName}
                  onChange={(e) => setFirstName(e.target.value)}
                />
              )}
            </FormField>
            <FormField label="Last name" error={errors.last}>
              {(props) => (
                <Input
                  {...props}
                  autoComplete="family-name"
                  maxLength={100}
                  value={lastName}
                  onChange={(e) => setLastName(e.target.value)}
                />
              )}
            </FormField>
          </div>
          <ActionError failure={failure} />
          <div className="flex flex-wrap gap-2">
            <Button type="submit" variant="primary" disabled={pending}>
              {pending ? "Saving…" : "Save name"}
            </Button>
            <Button type="button" variant="secondary" onClick={() => setEditing(false)} disabled={pending}>
              Cancel
            </Button>
          </div>
        </form>
      )}
    </Card>
  );
}
