"use client";

import { useState, type ReactNode } from "react";

import { FormField, InputAction, InputWithAction } from "./forms";

/** A password box with a Show / Hide control inside its border, full field width. */
export function PasswordField({
  label,
  value,
  onChange,
  error,
  hint,
  autoComplete = "current-password",
  autoFocus,
}: {
  label: string;
  value: string;
  onChange: (value: string) => void;
  error?: string;
  hint?: ReactNode;
  autoComplete?: "current-password" | "new-password";
  autoFocus?: boolean;
}) {
  const [shown, setShown] = useState(false);
  return (
    <FormField label={label} error={error} hint={hint}>
      {(props) => (
        <InputWithAction
          {...props}
          type={shown ? "text" : "password"}
          autoComplete={autoComplete}
          autoFocus={autoFocus}
          maxLength={128}
          value={value}
          onChange={(event) => onChange(event.target.value)}
          action={
            <InputAction
              aria-pressed={shown}
              aria-label={`${shown ? "Hide" : "Show"} ${label.toLowerCase()}`}
              onClick={() => setShown((current) => !current)}
            >
              {shown ? "Hide" : "Show"}
            </InputAction>
          }
        />
      )}
    </FormField>
  );
}
