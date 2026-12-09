"use client";

import { useSearchParams } from "next/navigation";
import { useState, type FormEvent } from "react";

import { ConfirmDialog } from "@/components/api-states";
import { Button, Card, FormField, Input, Notice, PageHeader, Section, Select, Textarea } from "@/design-system";
import { setOrganizationActive, type Organization } from "@/lib/api/organizations";

import { FirstAdminForm } from "./common";

const positive = (value: string) => (/^[1-9]\d*$/.test(value.trim()) ? Number(value) : null);

/**
 * Platform-owner actions. The platform owner gets no view of a Trust's records, so
 * these work from the Trust ID and show only what the action itself returns.
 */
export function PlatformAdmin() {
  const query = useSearchParams();

  return (
    <div className="mx-auto max-w-2xl space-y-8">
      <PageHeader
        title="Platform administration"
        description="For platform owners. These actions do not open a Trust’s private records."
      />
      <LifecycleForm
        initialId={query.get("trust") ?? ""}
        initialVersion={query.get("version") ?? ""}
      />
      <FirstAdminSection />
    </div>
  );
}

function LifecycleForm({ initialId, initialVersion }: { initialId: string; initialVersion: string }) {
  const [trustId, setTrustId] = useState(initialId);
  const [version, setVersion] = useState(initialVersion);
  const [active, setActive] = useState(false);
  const [reason, setReason] = useState("");
  const [errors, setErrors] = useState<{ trustId?: string; version?: string; reason?: string }>({});
  const [confirming, setConfirming] = useState(false);
  const [done, setDone] = useState<Organization | null>(null);

  const verb = active ? "Reactivate" : "Deactivate";

  function review(event: FormEvent) {
    event.preventDefault();
    const problems = {
      trustId: positive(trustId) ? undefined : "Enter the Trust ID as a number.",
      version: positive(version) ? undefined : "Enter the record version as a number.",
      reason: reason.trim() ? undefined : "Give a reason. It is kept in the audit history.",
    };
    setErrors(problems);
    if (!problems.trustId && !problems.version && !problems.reason) {
      setDone(null);
      setConfirming(true);
    }
  }

  return (
    <Section title="Activate or deactivate a Trust">
      {done && (
        <Notice tone="success">
          <strong>{done.display_name}</strong> is now{" "}
          {done.status === "ACTIVE" ? "active" : "inactive"}. Its record version is{" "}
          <strong>{done.row_version}</strong> — keep it with Trust ID <strong>{done.id}</strong>,
          because it is needed to change the status again.
        </Notice>
      )}
      <Card>
        <form onSubmit={review} noValidate className="space-y-4">
          <div className="grid gap-4 sm:grid-cols-2">
            <FormField label="Trust ID" error={errors.trustId}>
              {(props) => (
                <Input
                  {...props}
                  inputMode="numeric"
                  value={trustId}
                  onChange={(event) => setTrustId(event.target.value)}
                />
              )}
            </FormField>
            <FormField
              label="Record version"
              error={errors.version}
              hint="Stops you overwriting a newer change."
            >
              {(props) => (
                <Input
                  {...props}
                  inputMode="numeric"
                  value={version}
                  onChange={(event) => setVersion(event.target.value)}
                />
              )}
            </FormField>
          </div>
          <FormField label="Action">
            {(props) => (
              <Select
                {...props}
                value={active ? "activate" : "deactivate"}
                onChange={(event) => setActive(event.target.value === "activate")}
              >
                <option value="deactivate">Deactivate</option>
                <option value="activate">Reactivate</option>
              </Select>
            )}
          </FormField>
          <FormField label="Reason" error={errors.reason}>
            {(props) => (
              <Textarea
                {...props}
                rows={3}
                maxLength={500}
                value={reason}
                onChange={(event) => setReason(event.target.value)}
              />
            )}
          </FormField>
          <Button type="submit" variant={active ? "primary" : "danger"}>
            {verb} Trust…
          </Button>
        </form>
      </Card>

      {confirming && (
        <ConfirmDialog
          title={`${verb} Trust ${trustId.trim()}?`}
          confirmLabel={`${verb} Trust`}
          danger={!active}
          forbidden="Only a platform owner can change a Trust’s status."
          action={() =>
            setOrganizationActive(Number(trustId), active, {
              expected_row_version: Number(version),
              reason: reason.trim(),
            })
          }
          onClose={() => setConfirming(false)}
          onDone={(trust) => {
            setConfirming(false);
            setDone(trust);
            setVersion(String(trust.row_version));
            setActive(trust.status !== "ACTIVE");
            setReason("");
          }}
        >
          <p>
            {active
              ? "People with current access will be able to work in this Trust again. Access that was removed or has expired is not restored."
              : "Everyone in this Trust loses access to its records until it is reactivated. No records are deleted."}
          </p>
          <p>
            <strong>Reason:</strong> {reason.trim()}
          </p>
        </ConfirmDialog>
      )}
    </Section>
  );
}

function FirstAdminSection() {
  const [trustId, setTrustId] = useState("");

  return (
    <Section
      title="Appoint a first Super Administrator"
      description="Only for a Trust that has never had one."
    >
      <Card>
        <div className="space-y-4">
          <FormField label="Trust ID for the appointment">
            {(props) => (
              <Input
                {...props}
                inputMode="numeric"
                value={trustId}
                onChange={(event) => setTrustId(event.target.value)}
              />
            )}
          </FormField>
          <FirstAdminForm key={trustId} organizationId={positive(trustId)} />
        </div>
      </Card>
    </Section>
  );
}
