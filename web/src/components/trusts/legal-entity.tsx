"use client";

import Link from "next/link";
import { useState } from "react";

import { ActionError, ResourceView, useAction } from "@/components/api-states";
import {
  Badge,
  Button,
  Card,
  DataTable,
  DetailList,
  Disclosure,
  EmptyState,
  FormDialog,
  FormField,
  Input,
  Notice,
  Section,
  Select,
  PanelTabs,
  TabPanel,
  Textarea,
  linkClass,
} from "@/design-system";
import {
  CONTENT_FIELDS,
  getLegalOptions,
  getLegalOverview,
  listLegalRevisions,
  recordLegalRevision,
  verifyLegalProfile,
  type ContentField,
  type LegalOptions,
  type LegalProfile,
  type RevisionInput,
} from "@/lib/api/legal-entity";
import type { Organization } from "@/lib/api/organizations";
import { useAccess } from "@/lib/session";
import { useResource } from "@/lib/use-resource";

import { IdentifiersSection } from "./legal-identifiers";
import { dayLabel, humanize, todayIn, VERIFICATION_LABELS, VERIFICATION_STATUSES } from "./legal-common";
import { useTrust } from "./trust-shell";

type TabId = "profile" | "identifiers" | "history";

const TABS: { id: TabId; label: string }[] = [
  { id: "profile", label: "Legal Profile" },
  { id: "identifiers", label: "Registration & Identifiers" },
  { id: "history", label: "Amendment History" },
];

/** Legal entity, registration, identifiers and amendment history for one Trust. */
export function LegalEntity() {
  const { trust, reload: reloadTrust } = useTrust();
  const { can } = useAccess(trust.id);
  const [tab, setTab] = useState<TabId>("profile");
  const [notice, setNotice] = useState<string | null>(null);
  const overview = useResource(() => getLegalOverview(trust.id), `legal-${trust.id}`);
  const options = useResource(() => getLegalOptions(trust.id), `legal-options-${trust.id}`);
  const history = useResource(() => listLegalRevisions(trust.id), `legal-history-${trust.id}`);

  const canManage = can("trust_legal.manage");
  const canVerify = can("trust_legal.verify");

  /** After a profile change the organization's legal name may have changed too. */
  async function refreshAll(message: string) {
    setNotice(message);
    await Promise.all([overview.reload(), history.reload(), reloadTrust()]);
  }


  return (
    <div className="space-y-5">
      <PanelTabs label="Legal entity sections" idPrefix="legal" tabs={TABS} value={tab} onChange={setTab} />
      {!canManage && (
        <Notice>You can view the legal profile. Changing it needs the legal entity management permission.</Notice>
      )}
      {notice && <Notice tone="success">{notice}</Notice>}
      {can("trust_governance.view") && (
        <p className="text-sm text-secondary">
          Authorized institutional representatives are recorded in the{" "}
          <Link href={`/trusts/${trust.id}/governance-register`} className={linkClass}>
            Governance Register
          </Link>
          .
        </p>
      )}

      <TabPanel idPrefix="legal" id={tab}>
        {tab === "profile" && (
          <ResourceView resource={overview.resource} onRetry={overview.retry} label="Loading legal profile">
            {(data) => (
              <ProfileSection
                trust={trust}
                current={data.current}
                options={options.resource.state === "ready" ? options.resource.data : null}
                canManage={canManage}
                canVerify={canVerify}
                onSaved={refreshAll}
              />
            )}
          </ResourceView>
        )}
        {tab === "identifiers" && (
          <IdentifiersSection
            trust={trust}
            profile={overview.resource.state === "ready" ? overview.resource.data.current : null}
            options={options.resource.state === "ready" ? options.resource.data : null}
            canManage={canManage}
            canVerify={canVerify}
          />
        )}
        {tab === "history" && (
          <ResourceView resource={history.resource} onRetry={history.retry} label="Loading amendment history">
            {(data) => <HistorySection items={data.items} />}
          </ResourceView>
        )}
      </TabPanel>
    </div>
  );
}

function RegistrationBadge({ profile }: { profile: LegalProfile }) {
  const state = profile.registration_state ?? profile.registration_status;
  const tone = state === "REGISTERED" ? "green" : state === "EXPIRED" || state === "LAPSED" || state === "CANCELLED" ? "red" : "grey";
  return <Badge tone={tone}>{humanize(state)}</Badge>;
}

function ProfileSection({
  trust,
  current,
  options,
  canManage,
  canVerify,
  onSaved,
}: {
  trust: Organization;
  current: LegalProfile | null;
  options: LegalOptions | null;
  canManage: boolean;
  canVerify: boolean;
  onSaved: (message: string) => Promise<void>;
}) {
  const [dialog, setDialog] = useState<"record" | "verify" | null>(null);

  if (!current) {
    return (
      <>
        <EmptyState title="No legal profile has been recorded yet">
          The legal profile holds this institution’s legal name, entity type, registration details and
          registered office. It has not been established for this Trust.
          {canManage ? (
            <span className="mt-3 block">
              <Button variant="primary" onClick={() => setDialog("record")} disabled={!options}>
                Set up legal profile
              </Button>
            </span>
          ) : (
            <span className="mt-2 block">A user who manages the legal profile needs to set it up.</span>
          )}
        </EmptyState>
        {dialog === "record" && options && (
          <ProfileDialog
            trust={trust}
            current={null}
            options={options}
            onClose={() => setDialog(null)}
            onDone={async () => {
              setDialog(null);
              await onSaved("Legal profile recorded.");
            }}
          />
        )}
      </>
    );
  }

  const office = [current.office_line1, current.office_line2, current.office_city, current.office_state, current.office_postal_code, current.office_country_code]
    .filter(Boolean)
    .join(", ");

  return (
    <div className="space-y-6">
      <Section
        title="Legal profile"
        actions={
          <div className="flex flex-wrap gap-2">
            {canVerify && (
              <Button onClick={() => setDialog("verify")}>Record verification</Button>
            )}
            {canManage && (
              <Button variant="primary" onClick={() => setDialog("record")} disabled={!options}>
                Amend profile
              </Button>
            )}
          </div>
        }
      >
        <Card>
          <DetailList
            items={[
              ["Legal name", current.legal_name],
              ["Entity type", current.entity_type === "OTHER" ? `Other: ${current.entity_type_other ?? ""}` : humanize(current.entity_type)],
              ["Registered office", office],
              ["Effective from", dayLabel(current.effective_from)],
              ["Revision", `${current.revision_no}`],
              ["Verification", VERIFICATION_LABELS[current.verification_status] ?? humanize(current.verification_status)],
            ]}
          />
        </Card>
      </Section>
      <Section title="Registration">
        <Card>
          <div className="mb-3 flex flex-wrap items-center gap-2 text-sm">
            <RegistrationBadge profile={current} />
            {current.registration_state === "EXPIRED" && (
              <span className="text-secondary">The registration is past its recorded validity date.</span>
            )}
          </div>
          <DetailList
            items={[
              ["Registration status", humanize(current.registration_status)],
              ["Registration number", current.registration_number],
              ["Registration date", dayLabel(current.registration_date)],
              ["Valid until", dayLabel(current.registration_valid_until)],
              ["Registering authority", current.registering_authority],
              ["Jurisdiction", current.jurisdiction],
            ]}
          />
          <p className="mt-3 text-xs text-secondary">
            These details are recorded by the institution. VEENAKSHARA does not check them against a
            government register.
          </p>
        </Card>
      </Section>
      {dialog === "record" && options && (
        <ProfileDialog
          trust={trust}
          current={current}
          options={options}
          onClose={() => setDialog(null)}
          onDone={async () => {
            setDialog(null);
            await onSaved("Amendment recorded. The previous version is kept in the amendment history.");
          }}
        />
      )}
      {dialog === "verify" && (
        <VerifyProfileDialog
          trustId={trust.id}
          current={current}
          onClose={() => setDialog(null)}
          onDone={async () => {
            setDialog(null);
            await onSaved("Verification recorded.");
          }}
        />
      )}
    </div>
  );
}

type Values = Record<ContentField, string>;

const toValues = (profile: LegalProfile | null): Values =>
  Object.fromEntries(CONTENT_FIELDS.map((name) => [name, profile?.[name] ?? ""])) as Values;

const AMEND_KINDS_HELP: Record<string, string> = {
  NAME_CHANGE: "Changes the legal name. The organization’s legal name follows the new name.",
  ENTITY_TYPE_CHANGE: "Changes the entity type.",
  ADDRESS_CHANGE: "Changes the registered office address.",
  REGISTRATION_UPDATE: "Changes registration status, number, dates, authority or jurisdiction.",
  RENEWAL: "Renews registration validity.",
  CORRECTION: "Corrects a recording error.",
  OTHER_AMENDMENT: "Any other change.",
};

function ProfileDialog({
  trust,
  current,
  options,
  onClose,
  onDone,
}: {
  trust: Organization;
  current: LegalProfile | null;
  options: LegalOptions;
  onClose: () => void;
  onDone: () => Promise<void>;
}) {
  const initial = current === null;
  const today = todayIn(trust.timezone);
  const [values, setValues] = useState(() => toValues(current));
  const [kind, setKind] = useState(initial ? "INITIAL" : "NAME_CHANGE");
  const [effectiveFrom, setEffectiveFrom] = useState(today);
  const [amendmentDate, setAmendmentDate] = useState("");
  const [reference, setReference] = useState("");
  const [reason, setReason] = useState("");
  const [errors, setErrors] = useState<Record<string, string>>({});
  const { pending, failure, run } = useAction();

  const set = (name: ContentField, value: string) => setValues((v) => ({ ...v, [name]: value }));
  const field = (name: ContentField) => ({
    value: values[name],
    onChange: (event: { target: { value: string } }) => set(name, event.target.value),
  });

  async function submit() {
    const problems: Record<string, string> = {};
    if (!values.legal_name.trim()) problems.legal_name = "Enter the legal name.";
    if (!values.entity_type) problems.entity_type = "Choose the entity type.";
    if (values.entity_type === "OTHER" && !values.entity_type_other.trim()) {
      problems.entity_type_other = "Describe the entity type.";
    }
    if (!values.registration_status) problems.registration_status = "Choose the registration status.";
    if (values.registration_status === "REGISTERED") {
      if (!values.registration_number.trim()) problems.registration_number = "A registered entity needs its registration number.";
      if (!values.registering_authority.trim()) problems.registering_authority = "A registered entity needs its registering authority.";
    }
    if (values.office_country_code.trim() && !/^[A-Za-z]{2}$/.test(values.office_country_code.trim())) {
      problems.office_country_code = "Use a two-letter country code, such as IN.";
    }
    if (!effectiveFrom) problems.effective_from = "Enter the date the change takes effect.";
    else if (effectiveFrom > today) problems.effective_from = "A future date cannot be recorded. Record the change on the day it takes effect.";
    else if (current && effectiveFrom < current.effective_from) problems.effective_from = "The change cannot take effect before the version it amends.";
    if (amendmentDate && amendmentDate > today) problems.amendment_date = "The amendment date cannot be in the future.";
    if (!reason.trim()) problems.reason = initial ? "Say why this is being recorded." : "Say why the profile is being changed.";
    setErrors(problems);
    if (Object.keys(problems).length) return;

    const changes: Partial<Record<ContentField, string | null>> = {};
    for (const name of CONTENT_FIELDS) {
      const next = values[name].trim();
      const before = current?.[name] ?? "";
      if (initial) {
        if (next) changes[name] = name === "office_country_code" ? next.toUpperCase() : next;
      } else if ((name === "office_country_code" ? next.toUpperCase() : next) !== before) {
        changes[name] = next ? (name === "office_country_code" ? next.toUpperCase() : next) : null;
      }
    }
    if (!initial && !Object.keys(changes).length) {
      setErrors({ form: "Change at least one detail before saving." });
      return;
    }
    const body: RevisionInput = {
      amendment_kind: kind,
      effective_from: effectiveFrom,
      change_reason: reason.trim(),
      ...(current ? { expected_revision_no: current.revision_no } : {}),
      ...(amendmentDate ? { amendment_date: amendmentDate } : {}),
      ...(reference.trim() ? { amendment_reference: reference.trim() } : {}),
      ...changes,
    };
    const result = await run(() => recordLegalRevision(trust.id, body));
    if (result?.ok) await onDone();
  }

  const nameChanging = !initial && values.legal_name.trim() !== current.legal_name;

  return (
    <FormDialog
      title={initial ? "Set up legal profile" : "Amend legal profile"}
      submitLabel={initial ? "Record profile" : "Record amendment"}
      pending={pending}
      onSubmit={() => void submit()}
      onClose={onClose}
    >
      <p className="text-sm text-secondary">
        {initial
          ? "This records the institution’s first legal profile. Later changes are recorded as amendments."
          : "An amendment creates a new version. The version it replaces stays in the amendment history and cannot be edited."}
      </p>
      {errors.form && <Notice tone="error">{errors.form}</Notice>}
      {!initial && (
        <FormField label="Type of amendment" hint={AMEND_KINDS_HELP[kind]}>
          {(props) => (
            <Select {...props} value={kind} onChange={(event) => setKind(event.target.value)}>
              {options.amendment_kinds.filter((k) => k !== "INITIAL").map((k) => (
                <option key={k} value={k}>{humanize(k)}</option>
              ))}
            </Select>
          )}
        </FormField>
      )}
      <FormField label="Legal name" error={errors.legal_name}>
        {(props) => <Input {...props} maxLength={240} {...field("legal_name")} />}
      </FormField>
      {nameChanging && (
        <Notice tone="warning">
          Changing the legal name also changes the legal name shown for this institution everywhere.
          The previous name stays in the amendment history.
        </Notice>
      )}
      <FormField label="Entity type" error={errors.entity_type}>
        {(props) => (
          <Select {...props} {...field("entity_type")}>
            <option value="">Choose…</option>
            {options.items.map((item) => (
              <option key={item.code} value={item.code}>{humanize(item.code)}</option>
            ))}
          </Select>
        )}
      </FormField>
      {values.entity_type === "OTHER" && (
        <FormField label="Describe the entity type" error={errors.entity_type_other}>
          {(props) => <Input {...props} maxLength={120} {...field("entity_type_other")} />}
        </FormField>
      )}
      <FormField label="Registration status" error={errors.registration_status}>
        {(props) => (
          <Select {...props} {...field("registration_status")}>
            <option value="">Choose…</option>
            {options.registration_statuses.map((s) => (
              <option key={s} value={s}>{humanize(s)}</option>
            ))}
          </Select>
        )}
      </FormField>
      <div className="grid gap-4 sm:grid-cols-2">
        <FormField label="Registration number" optional={values.registration_status !== "REGISTERED"} error={errors.registration_number}>
          {(props) => <Input {...props} maxLength={120} autoComplete="off" {...field("registration_number")} />}
        </FormField>
        <FormField label="Registering authority" optional={values.registration_status !== "REGISTERED"} error={errors.registering_authority}>
          {(props) => <Input {...props} maxLength={160} {...field("registering_authority")} />}
        </FormField>
        <FormField label="Registration date" optional>
          {(props) => <Input {...props} type="date" max={today} {...field("registration_date")} />}
        </FormField>
        <FormField label="Registration valid until" optional>
          {(props) => <Input {...props} type="date" {...field("registration_valid_until")} />}
        </FormField>
        <FormField label="Jurisdiction" optional>
          {(props) => <Input {...props} maxLength={120} {...field("jurisdiction")} />}
        </FormField>
      </div>
      <fieldset className="space-y-3 rounded-control border border-line p-3">
        <legend className="px-1 text-xs font-semibold uppercase tracking-wide text-secondary">Registered office</legend>
        <FormField label="Address line 1" optional>
          {(props) => <Input {...props} maxLength={200} {...field("office_line1")} />}
        </FormField>
        <FormField label="Address line 2" optional>
          {(props) => <Input {...props} maxLength={200} {...field("office_line2")} />}
        </FormField>
        <div className="grid gap-3 sm:grid-cols-2">
          <FormField label="City" optional>
            {(props) => <Input {...props} maxLength={100} {...field("office_city")} />}
          </FormField>
          <FormField label="State" optional>
            {(props) => <Input {...props} maxLength={100} {...field("office_state")} />}
          </FormField>
          <FormField label="Postal code" optional>
            {(props) => <Input {...props} maxLength={16} {...field("office_postal_code")} />}
          </FormField>
          <FormField label="Country code" optional error={errors.office_country_code} hint="Two letters, such as IN.">
            {(props) => <Input {...props} maxLength={2} {...field("office_country_code")} />}
          </FormField>
        </div>
      </fieldset>
      <div className="grid gap-4 sm:grid-cols-2">
        <FormField
          label="Effective from"
          error={errors.effective_from}
          hint="Today or an earlier date. A future-dated change cannot be recorded."
        >
          {(props) => (
            <Input {...props} type="date" max={today} value={effectiveFrom} onChange={(e) => setEffectiveFrom(e.target.value)} />
          )}
        </FormField>
        <FormField label="Date of the legal document" optional error={errors.amendment_date}>
          {(props) => (
            <Input {...props} type="date" max={today} value={amendmentDate} onChange={(e) => setAmendmentDate(e.target.value)} />
          )}
        </FormField>
      </div>
      <FormField label="Document reference" optional>
        {(props) => <Input {...props} maxLength={160} value={reference} onChange={(e) => setReference(e.target.value)} />}
      </FormField>
      <FormField label={initial ? "Reason for recording" : "Reason for the change"} error={errors.reason}>
        {(props) => <Textarea {...props} rows={2} maxLength={500} value={reason} onChange={(e) => setReason(e.target.value)} />}
      </FormField>
      <ActionError
        failure={failure}
        forbidden="You don’t have permission to change the legal profile."
        onReload={() => void onDone()}
      />
    </FormDialog>
  );
}

function VerifyProfileDialog({
  trustId,
  current,
  onClose,
  onDone,
}: {
  trustId: number;
  current: LegalProfile;
  onClose: () => void;
  onDone: () => Promise<void>;
}) {
  const [status, setStatus] = useState(current.verification_status);
  const [notes, setNotes] = useState("");
  const { pending, failure, run } = useAction();

  async function submit() {
    const result = await run(() =>
      verifyLegalProfile(trustId, {
        expected_row_version: current.row_version,
        verification_status: status,
        verification_notes: notes.trim() || null,
      }),
    );
    if (result?.ok) await onDone();
  }

  return (
    <FormDialog
      title="Record verification"
      submitLabel="Record verification"
      pending={pending}
      onSubmit={() => void submit()}
      onClose={onClose}
    >
      <p className="text-sm text-secondary">
        This records how the current profile was checked. It does not change the profile’s content, and
        VEENAKSHARA does not check it against any government register.
      </p>
      <FormField label="Verification status">
        {(props) => (
          <Select {...props} value={status} onChange={(event) => setStatus(event.target.value)}>
            {VERIFICATION_STATUSES.map((s) => (
              <option key={s} value={s}>{VERIFICATION_LABELS[s]}</option>
            ))}
          </Select>
        )}
      </FormField>
      <FormField label="Notes" optional>
        {(props) => <Textarea {...props} rows={2} maxLength={500} value={notes} onChange={(e) => setNotes(e.target.value)} />}
      </FormField>
      <ActionError failure={failure} forbidden="You don’t have permission to verify the legal profile." onReload={() => void onDone()} />
    </FormDialog>
  );
}

function HistorySection({ items }: { items: LegalProfile[] }) {
  if (!items.length) {
    return <EmptyState title="No amendments recorded">History appears once a legal profile has been set up.</EmptyState>;
  }
  return (
    <Section title="Amendment history">
      <p className="mb-3 text-sm text-secondary">
        Every version is kept exactly as recorded. Newest first. Past versions are read-only.
      </p>
      <DataTable
        label="Legal profile versions"
        rows={items}
        rowKey={(row) => row.id}
        columns={[
          { header: "Version", cell: (r) => `v${r.revision_no}`, nowrap: true },
          { header: "Status", cell: (r) => <Badge tone={r.status === "CURRENT" ? "green" : "grey"}>{r.status === "CURRENT" ? "Current" : "Superseded"}</Badge> },
          {
            header: "Effective",
            cell: (r) => `${dayLabel(r.effective_from)} – ${r.effective_to ? dayLabel(r.effective_to) : "now"}`,
          },
          { header: "Legal name", cell: (r) => r.legal_name },
          {
            header: "Amendment",
            cell: (r) => (
              <div className="space-y-1 text-left">
                <div className="font-medium">{humanize(r.amendment_kind)}</div>
                <div>{r.change_reason}</div>
                {r.amendment_reference && <div className="text-xs text-secondary">Ref: {r.amendment_reference}</div>}
                <Disclosure summary="Recorded details">
                  <DetailList
                    items={[
                      ["Entity type", r.entity_type === "OTHER" ? `Other: ${r.entity_type_other ?? ""}` : humanize(r.entity_type)],
                      ["Registration", `${humanize(r.registration_status)}${r.registration_number ? ` · ${r.registration_number}` : ""}`],
                      ["Authority", r.registering_authority],
                      ["Recorded", dayLabel(r.created_at.slice(0, 10))],
                    ]}
                  />
                </Disclosure>
              </div>
            ),
          },
          { header: "Verification", cell: (r) => VERIFICATION_LABELS[r.verification_status] ?? humanize(r.verification_status) },
        ]}
      />
    </Section>
  );
}
