"use client";

import { useState } from "react";

import { ActionError, useAction } from "@/components/api-states";
import {
  Badge,
  Button,
  DataTable,
  EmptyState,
  FormDialog,
  FormField,
  Input,
  Notice,
  Section,
  Select,
  Textarea,
} from "@/design-system";
import {
  createGovMember,
  updateGovMember,
  type GovMember,
} from "@/lib/api/governance-register";
import { listMembers, type Organization } from "@/lib/api/organizations";
import { emailError } from "@/lib/format";
import { useResource } from "@/lib/use-resource";

import type { GovData } from "./governance-register";

type Dialog = { kind: "add" } | { kind: "edit"; row: GovMember } | null;

const NO_ACCESS_NOTE =
  "Recording a person here does not create a sign-in account, an organization membership, a role or any permission.";

export function MembersSection({
  trust,
  data,
  canManage,
  onChanged,
}: {
  trust: Organization;
  data: GovData;
  canManage: boolean;
  onChanged: (message: string) => Promise<void>;
}) {
  const [dialog, setDialog] = useState<Dialog>(null);
  const [status, setStatus] = useState("");
  const rows = data.members.filter((m) => !status || m.status === status);

  async function done(message: string) {
    setDialog(null);
    await onChanged(message);
  }

  return (
    <Section
      title="Governance members"
      actions={canManage ? <Button variant="primary" onClick={() => setDialog({ kind: "add" })}>Add member</Button> : undefined}
    >
      <div className="space-y-4">
        <Notice>{NO_ACCESS_NOTE}</Notice>
        <div className="max-w-xs">
          <FormField label="Status">
            {(props) => (
              <Select {...props} value={status} onChange={(e) => setStatus(e.target.value)}>
                <option value="">All</option>
                <option value="ACTIVE">Active</option>
                <option value="INACTIVE">Inactive</option>
              </Select>
            )}
          </FormField>
        </div>
        {rows.length === 0 ? (
          <EmptyState title="No governance members">
            {canManage ? "Add the trustees and other people who take part in governance." : "None have been recorded."}
          </EmptyState>
        ) : (
          <DataTable
            label="Governance members"
            rows={rows}
            rowKey={(r) => r.id}
            columns={[
              { header: "Name", cell: (r) => r.full_name },
              { header: "Occupation", cell: (r) => r.occupation },
              {
                header: "Contact",
                cell: (r) => (
                  <span className="text-left">
                    {r.contact_email}
                    {r.contact_phone && <span className="block">{r.contact_phone}</span>}
                  </span>
                ),
              },
              {
                header: "Application link",
                cell: (r) =>
                  r.membership_id ? (
                    <span className="text-left">
                      <Badge tone="blue">Linked</Badge>
                      <span className="block text-xs text-secondary">Link only; no access granted</span>
                    </span>
                  ) : (
                    <span className="text-secondary">None</span>
                  ),
              },
              { header: "Status", cell: (r) => <Badge tone={r.status === "ACTIVE" ? "green" : "grey"}>{r.status === "ACTIVE" ? "Active" : "Inactive"}</Badge> },
              ...(canManage
                ? [{
                    header: "Actions",
                    align: "right" as const,
                    cell: (r: GovMember) => <Button onClick={() => setDialog({ kind: "edit", row: r })}>Edit</Button>,
                  }]
                : []),
            ]}
          />
        )}
      </div>
      {dialog && (
        <MemberDialog
          trust={trust}
          row={dialog.kind === "edit" ? dialog.row : null}
          onClose={() => setDialog(null)}
          onDone={() => done(dialog.kind === "edit" ? "Member updated." : "Member recorded. No application access was created.")}
          onStale={() => void done("Reloaded the latest members.")}
        />
      )}
    </Section>
  );
}

function MemberDialog({
  trust, row, onClose, onDone, onStale,
}: {
  trust: Organization;
  row: GovMember | null;
  onClose: () => void;
  onDone: () => Promise<void>;
  onStale: () => void;
}) {
  const [name, setName] = useState(row?.full_name ?? "");
  const [email, setEmail] = useState(row?.contact_email ?? "");
  const [phone, setPhone] = useState(row?.contact_phone ?? "");
  const [occupation, setOccupation] = useState(row?.occupation ?? "");
  const [address, setAddress] = useState(row?.correspondence_address ?? "");
  const [notes, setNotes] = useState(row?.notes ?? "");
  const [status, setStatus] = useState(row?.status ?? "ACTIVE");
  const [link, setLink] = useState("");
  const [errors, setErrors] = useState<Record<string, string>>({});
  const { pending, failure, run } = useAction();
  // Only offered when the person may see staff memberships; otherwise no link can be chosen.
  const staff = useResource(() => (row ? Promise.resolve({ ok: true as const, data: [] }) : listMembers(trust.id)), `gov-link-${trust.id}-${row?.id ?? "new"}`);
  const linkable = staff.resource.state === "ready" ? staff.resource.data.filter((m) => m.membership_status === "ACTIVE") : [];

  async function submit() {
    const p: Record<string, string> = {};
    if (!name.trim()) p.name = "Enter the full name.";
    if (email.trim()) {
      const bad = emailError(email);
      if (bad) p.email = bad;
    }
    setErrors(p);
    if (Object.keys(p).length) return;
    const text = (v: string) => v.trim() || null;
    const result = row
      ? await run(() => {
          const body: Parameters<typeof updateGovMember>[2] = { expected_row_version: row.row_version };
          if (name.trim() !== row.full_name) body.full_name = name.trim();
          if (email.trim() !== (row.contact_email ?? "")) body.contact_email = text(email);
          if (phone.trim() !== (row.contact_phone ?? "")) body.contact_phone = text(phone);
          if (occupation.trim() !== (row.occupation ?? "")) body.occupation = text(occupation);
          if (address.trim() !== (row.correspondence_address ?? "")) body.correspondence_address = text(address);
          if (notes.trim() !== (row.notes ?? "")) body.notes = text(notes);
          if (status !== row.status) body.status = status;
          return updateGovMember(trust.id, row.id, body);
        })
      : await run(() =>
          createGovMember(trust.id, {
            full_name: name.trim(),
            contact_email: text(email),
            contact_phone: text(phone),
            occupation: text(occupation),
            correspondence_address: text(address),
            notes: text(notes),
            membership_id: link ? Number(link) : null,
          }),
        );
    if (result?.ok) await onDone();
  }

  return (
    <FormDialog title={row ? "Edit member" : "Add governance member"} submitLabel={row ? "Save changes" : "Record member"} pending={pending} onSubmit={() => void submit()} onClose={onClose}>
      <p className="text-sm text-secondary">{NO_ACCESS_NOTE} Do not enter Aadhaar, PAN or bank details.</p>
      <FormField label="Full name" error={errors.name}>
        {(props) => <Input {...props} maxLength={160} value={name} onChange={(e) => setName(e.target.value)} />}
      </FormField>
      <div className="grid gap-4 sm:grid-cols-2">
        <FormField label="Contact email" optional error={errors.email}>
          {(props) => <Input {...props} type="email" maxLength={254} value={email} onChange={(e) => setEmail(e.target.value)} />}
        </FormField>
        <FormField label="Contact phone" optional>
          {(props) => <Input {...props} type="tel" maxLength={32} value={phone} onChange={(e) => setPhone(e.target.value)} />}
        </FormField>
      </div>
      <FormField label="Occupation" optional>
        {(props) => <Input {...props} maxLength={120} value={occupation} onChange={(e) => setOccupation(e.target.value)} />}
      </FormField>
      <FormField label="Correspondence address" optional>
        {(props) => <Textarea {...props} rows={2} maxLength={300} value={address} onChange={(e) => setAddress(e.target.value)} />}
      </FormField>
      <FormField label="Notes" optional>
        {(props) => <Textarea {...props} rows={2} maxLength={300} value={notes} onChange={(e) => setNotes(e.target.value)} />}
      </FormField>
      {row && (
        <FormField label="Status" hint="A member with a current or future appointment cannot be made inactive.">
          {(props) => (
            <Select {...props} value={status} onChange={(e) => setStatus(e.target.value)}>
              <option value="ACTIVE">Active</option>
              <option value="INACTIVE">Inactive</option>
            </Select>
          )}
        </FormField>
      )}
      {!row && linkable.length > 0 && (
        <FormField label="Link to an existing application user" optional hint="Only records the link. It does not change that user’s access.">
          {(props) => (
            <Select {...props} value={link} onChange={(e) => setLink(e.target.value)}>
              <option value="">Not linked</option>
              {linkable.map((m) => (
                <option key={m.membership_id} value={m.membership_id}>{m.login_email ?? `Membership #${m.membership_id}`}</option>
              ))}
            </Select>
          )}
        </FormField>
      )}
      {row?.membership_id ? <p className="text-xs text-secondary">Linked to an application user. The link cannot be changed here.</p> : null}
      <ActionError failure={failure} forbidden="You don’t have permission to manage the governance register." onReload={onStale} />
    </FormDialog>
  );
}
