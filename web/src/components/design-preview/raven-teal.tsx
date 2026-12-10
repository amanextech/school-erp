"use client";

/**
 * Theme B on the Trust overview. Every record below is invented. Nothing here may
 * import the API client or the session: the page is public.
 */

import { useState } from "react";

import { TrustRecords, type TrustSummary } from "@/components/trusts/trust-records";
import {
  AppShell,
  Button,
  Card,
  Checkbox,
  ConfirmationDialog,
  FormField,
  Input,
  MainNavigation,
  NavButton,
  Notice,
  PageHeader,
  Section,
  Select,
  StatCard,
  StatusBadge,
  Tabs,
  Textarea,
} from "@/design-system";

const HERE = "/design-preview/raven-teal";

const demo = (
  id: number,
  name: string,
  status: TrustSummary["status"],
  updated_at: string,
): TrustSummary => ({
  id,
  display_name: `Demo ${name}`,
  legal_name: `Demo ${name} (fictional record)`,
  status,
  timezone: "Asia/Kolkata",
  updated_at,
});

const RECORDS: TrustSummary[] = [
  demo(1, "Banyan Education Trust", "ACTIVE", "2026-11-28T09:30:00Z"),
  demo(2, "Lotus Schools Society", "ACTIVE", "2026-11-14T11:00:00Z"),
  demo(3, "Riverbank Public School", "ACTIVE", "2026-10-02T08:15:00Z"),
  demo(4, "Hillview Learning Foundation", "INACTIVE", "2026-08-19T16:45:00Z"),
];

export function RavenTealPreview() {
  const [confirming, setConfirming] = useState(false);
  const [message, setMessage] = useState("");
  const active = RECORDS.filter((record) => record.status === "ACTIVE").length;

  return (
    <AppShell
      theme="raven-teal"
      nav={
        <MainNavigation
          items={[
            { href: HERE, label: "Trusts", current: true },
            { href: `${HERE}#form`, label: "Register Trust", current: false },
          ]}
        />
      }
      account={
        <>
          <span className="text-nav-muted">demo.user@example.test</span>
          <NavButton disabled>Sign out</NavButton>
        </>
      }
    >
      <div className="space-y-6">
        <Notice tone="warning">
          <strong>Design preview.</strong> All names and records here are fictional demonstration
          data. Nothing is loaded from, or saved to, VEENAKSHARA.
        </Notice>

        <PageHeader
          accent
          title="Trusts"
          description="Theme B, Raven Teal / Seagrass Grey / Apricot Flare, under review."
          actions={
            <>
              <Button onClick={() => setConfirming(true)}>Deactivate a demo Trust</Button>
              <Button variant="primary" onClick={() => setMessage("Demonstration only: nothing was created.")}>
                Register Trust
              </Button>
            </>
          }
        />
        {message && <Notice tone="success">{message}</Notice>}

        <div className="grid grid-cols-3 gap-3">
          <StatCard label="Trusts" value={RECORDS.length} />
          <StatCard label="Active" value={active} />
          <StatCard label="Inactive" value={RECORDS.length - active} />
        </div>

        <Tabs
          label="Demonstration sections"
          items={["Overview", "Super Admins", "Staff", "Roles", "Role assignments"].map(
            (label, index) => ({
              href: index ? `${HERE}#tab-${index}` : HERE,
              label,
              current: index === 0,
            }),
          )}
        />

        <TrustRecords trusts={RECORDS} />

        <Section title="Status indicators">
          <div className="flex flex-wrap gap-2">
            {["ACTIVE", "INACTIVE", "PENDING", "SCHEDULED", "SUSPENDED", "WITHDRAWN"].map((status) => (
              <StatusBadge key={status} status={status} />
            ))}
          </div>
        </Section>

        <div id="form">
          <Section title="Form controls">
            <Card>
              <form
                className="space-y-4"
                noValidate
                onSubmit={(event) => {
                  event.preventDefault();
                  setMessage("Demonstration only: nothing was saved.");
                }}
              >
                <div className="grid gap-4 sm:grid-cols-2">
                  <FormField label="Display name" hint="Shown on screens.">
                    {(props) => <Input {...props} defaultValue="Demo Banyan Education Trust" />}
                  </FormField>
                  <FormField label="Contact email" error="Enter a valid email address.">
                    {(props) => <Input {...props} type="email" defaultValue="office@" />}
                  </FormField>
                  <FormField label="Time zone">
                    {(props) => (
                      <Select {...props}>
                        <option>Asia/Kolkata</option>
                        <option>UTC</option>
                      </Select>
                    )}
                  </FormField>
                  <FormField label="Record version">
                    {(props) => <Input {...props} disabled value="3" />}
                  </FormField>
                </div>
                <FormField label="Notes" optional>
                  {(props) => <Textarea {...props} rows={2} />}
                </FormField>
                <Checkbox defaultChecked>Send a summary to the demo office</Checkbox>
                <div className="flex flex-wrap gap-2">
                  <Button type="submit" variant="primary">
                    Save changes
                  </Button>
                  <Button type="reset">Reset</Button>
                  <Button variant="subtle" onClick={() => setConfirming(true)}>
                    Remove
                  </Button>
                </div>
              </form>
            </Card>
          </Section>
        </div>
      </div>

      {confirming && (
        <ConfirmationDialog
          title="Deactivate demo Trust?"
          confirmLabel="Deactivate"
          danger
          onClose={() => setConfirming(false)}
          onConfirm={() => {
            setConfirming(false);
            setMessage("Demonstration only: nothing was deactivated.");
          }}
        >
          <p>This dialog shows how a consequential action is confirmed. No record changes.</p>
        </ConfirmationDialog>
      )}
    </AppShell>
  );
}
