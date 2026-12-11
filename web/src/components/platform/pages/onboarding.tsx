"use client";

import Link from "next/link";
import { useRef, useState, type ReactNode } from "react";

import { useAction } from "@/components/api-states";
import type { ApiFailure } from "@/lib/api/client";
import {
  appointFirstSuperAdmin,
  onboardStandaloneSchool,
  registerOrganization,
  type Invitation,
  type Organization,
  type School,
  type SchoolDetails,
} from "@/lib/api/organizations";
import { emailError } from "@/lib/format";
import { newKey } from "@/lib/organization";
import { useSession } from "@/lib/session";

import { OwnerOnly } from "../gate";
import { Callout, Field, PageHeading, Panel, Stepper, buttonProps, useLeaveGuard } from "../ui";

/**
 * Pages 4 and 7 — the three-step onboarding wizards (PLATFORM-ADMIN-UI-013).
 *
 * They collect only what the backend accepts (OrganizationCreateIn, StandaloneSchoolCreateIn,
 * FirstSuperAdminIn) and submit through the existing approved processes:
 *  - Register Trust: POST /organizations (Idempotency-Key), then POST
 *    /organizations/{id}/super-admins/first.
 *  - Onboard School: POST /organizations/standalone-school (Idempotency-Key, resumable),
 *    then the same first-administrator appointment.
 * A retry with unchanged details reuses its key, so nothing is ever created twice. No
 * password is set for anyone: the administrator accepts an invitation and chooses their own.
 */

const TIME_ZONES = ["Asia/Kolkata", "Asia/Dubai", "Asia/Singapore", "Europe/London", "UTC"];

const FORBIDDEN: Record<string, string> = {
  register: "Only a Platform Owner can register a Trust.",
  onboard: "Only a Platform Owner can onboard a school.",
  appoint: "Only a Platform Owner can appoint a first Super Administrator.",
};

function ErrorCallout({ failure, kind }: { failure: ApiFailure | null; kind: keyof typeof FORBIDDEN }) {
  if (!failure) return null;
  return (
    <Callout tone="error" role="alert">
      {failure.kind === "forbidden" ? FORBIDDEN[kind] : failure.message}
      {failure.correlationId && <span className="pa-tiny"> (Reference: {failure.correlationId})</span>}
    </Callout>
  );
}

function TextField({
  label,
  value,
  onChange,
  error,
  hint,
  required,
  type = "text",
  maxLength,
  list,
  disabled,
}: {
  label: string;
  value: string;
  onChange: (value: string) => void;
  error?: string;
  hint?: ReactNode;
  required?: boolean;
  type?: "text" | "email" | "tel";
  maxLength: number;
  list?: string;
  disabled?: boolean;
}) {
  return (
    <Field label={label} required={required} error={error} hint={hint}>
      {(props) => (
        <input
          {...props}
          type={type}
          maxLength={maxLength}
          list={list}
          disabled={disabled}
          autoComplete="off"
          value={value}
          onChange={(event) => onChange(event.target.value)}
        />
      )}
    </Field>
  );
}

function TimeZoneField(props: { value: string; onChange: (v: string) => void; error?: string; disabled?: boolean }) {
  return (
    <>
      <TextField
        label="Time zone"
        required
        maxLength={64}
        list="pa-time-zones"
        hint="For schools in India, use Asia/Kolkata."
        {...props}
      />
      <datalist id="pa-time-zones">
        {TIME_ZONES.map((zone) => (
          <option key={zone} value={zone} />
        ))}
      </datalist>
    </>
  );
}

function Review({ rows }: { rows: [string, string][] }) {
  return (
    <dl className="pa-review-grid" data-testid="wizard-review">
      {rows.map(([label, value]) => (
        <div key={label}>
          <dt>{label}</dt>
          <dd>{value || "Not entered"}</dd>
        </div>
      ))}
    </dl>
  );
}

/**
 * GROUP-A-UI-FIX-001: step 1 offers Cancel (a link to the parent list, never disabled);
 * later steps offer Previous Step, which keeps everything already entered.
 */
function WizardActions({
  step,
  last,
  exitHref,
  onBack,
  onNext,
  submitLabel,
  pending,
  locked,
}: {
  step: number;
  last: number;
  exitHref: string;
  onBack: () => void;
  onNext: () => void;
  submitLabel: string;
  pending: boolean;
  locked?: boolean;
}) {
  return (
    <div className="pa-wizard-actions">
      {step === 0 ? (
        <Link href={exitHref} {...buttonProps("secondary")} data-testid="wizard-cancel">
          Cancel
        </Link>
      ) : (
        <button type="button" {...buttonProps("secondary")} onClick={onBack} disabled={pending || locked}>
          ← Previous Step
        </button>
      )}
      {step < last ? (
        <button type="button" {...buttonProps("primary")} onClick={onNext}>
          Continue →
        </button>
      ) : (
        <button type="button" {...buttonProps("primary")} onClick={onNext} disabled={pending}>
          {pending ? "Working…" : submitLabel}
        </button>
      )}
    </div>
  );
}

const RETRYABLE: ApiFailure["kind"][] = ["network", "error", "unavailable", "rate_limited"];

const INVITATION_NOTE =
  "Invitation-based onboarding. The administrator verifies their identity and chooses their own credentials. The Platform Owner never creates their password.";

function AppointedNotice({ invitation }: { invitation: Invitation }) {
  return (
    <>
      An invitation to be the first administrator was recorded for{" "}
      <strong>{invitation.invited_email}</strong>. They get access only after signing in with the
      account that has verified this email address and accepting it. No email has been sent.
    </>
  );
}

// ---------------------------------------------------------------- Register Trust

const TRUST_EMPTY = { legal_name: "", display_name: "", timezone: "Asia/Kolkata", admin_email: "" };
type TrustValues = typeof TRUST_EMPTY;

/** Page 4 — Register New Trust (/platform/organizations/new). */
export function RegisterTrustWizard() {
  const { status } = useSession();
  const roles = status.state === "ready" ? status.me.platform_roles : [];
  const crumbs = [{ href: "/platform/organizations", label: "Organizations & Trusts" }, { label: "Register New Trust" }];
  return (
    <>
      <PageHeading
        title="Register New Trust"
        description="Three-step onboarding · Trust Details → First Administrator → Review."
        crumbs={crumbs}
        back={{ href: "/platform/organizations", label: "Back to Organizations" }}
      />
      <OwnerOnly roles={roles} what="register a Trust">
        <TrustWizard />
      </OwnerOnly>
    </>
  );
}

function TrustWizard() {
  const [step, setStep] = useState(0);
  const [values, setValues] = useState(TRUST_EMPTY);
  const [errors, setErrors] = useState<Partial<TrustValues>>({});
  const [trust, setTrust] = useState<Organization | null>(null);
  const [appointed, setAppointed] = useState<Invitation | null>(null);
  const registering = useAction();
  const appointing = useAction();
  // Retrying unchanged details reuses the key, so the server cannot register twice.
  const attempt = useRef<{ key: string; details: string } | null>(null);

  const set = (name: keyof TrustValues) => (value: string) => setValues((v) => ({ ...v, [name]: value }));
  // Entered but not yet registered: leaving asks first (GROUP-A-UI-FIX-001).
  const leaveGuard = useLeaveGuard(!trust && JSON.stringify(values) !== JSON.stringify(TRUST_EMPTY));
  const trimmed = {
    legal_name: values.legal_name.trim(),
    display_name: values.display_name.trim(),
    timezone: values.timezone.trim(),
  };

  function validate(at: number) {
    const problems: Partial<TrustValues> = {};
    if (at === 0) {
      if (!trimmed.legal_name) problems.legal_name = "Enter the legal name.";
      if (!trimmed.display_name) problems.display_name = "Enter the display name.";
      if (!trimmed.timezone) problems.timezone = "Choose a time zone.";
    }
    if (at === 1) {
      const email = emailError(values.admin_email);
      if (email) problems.admin_email = email;
    }
    setErrors(problems);
    return Object.keys(problems).length === 0;
  }

  async function appoint(organizationId: number) {
    const result = await appointing.run(() => appointFirstSuperAdmin(organizationId, values.admin_email.trim()));
    if (result?.ok) setAppointed(result.data);
  }

  async function submit() {
    if (!validate(0) || !validate(1)) return;
    const details = JSON.stringify(trimmed);
    if (attempt.current?.details !== details) attempt.current = { key: newKey(), details };
    const key = attempt.current.key;
    const result = await registering.run(() => registerOrganization(trimmed, key));
    if (result?.ok) {
      setTrust(result.data);
      await appoint(result.data.id);
    }
  }

  function reset() {
    setStep(0);
    setValues(TRUST_EMPTY);
    setErrors({});
    setTrust(null);
    setAppointed(null);
    attempt.current = null;
    registering.clear();
    appointing.clear();
  }

  if (trust) {
    return (
      <Panel title="Trust registered" icon="check" testId="wizard-result">
        <Callout tone="success" role="status">
          <strong>{trust.display_name}</strong> was registered as organization number{" "}
          <strong>{trust.id}</strong>.
        </Callout>
        {appointed ? (
          <Callout tone="success">
            <AppointedNotice invitation={appointed} />
          </Callout>
        ) : (
          <>
            <ErrorCallout failure={appointing.failure} kind="appoint" />
            <p>The first Super Administrator has not been appointed yet.</p>
            <button
              type="button"
              {...buttonProps("primary")}
              disabled={appointing.pending}
              onClick={() => void appoint(trust.id)}
            >
              {appointing.pending ? "Appointing…" : "Try the appointment again"}
            </button>
          </>
        )}
        <div className="pa-button-row" style={{ marginTop: 16 }}>
          <Link href={`/platform/organizations/${trust.id}`} {...buttonProps("secondary")}>
            Open organization #{trust.id}
          </Link>
          <button type="button" {...buttonProps("secondary")} onClick={reset}>
            Register another Trust
          </button>
        </div>
      </Panel>
    );
  }

  const steps = ["Trust Details", "Administrator", "Review & Submit"];
  return (
    <>
    {/* Outside the wizard form: the dialog holds its own form, and forms must not nest. */}
    {leaveGuard}
    <form className="pa-wizard" onSubmit={(event) => event.preventDefault()} noValidate>
      <Stepper steps={steps} current={step} />
      {step === 0 && (
        <Panel title="Step 1 — Organization Information" icon="organizations">
          <TextField label="Trust / Organization legal name" required maxLength={240} value={values.legal_name} onChange={set("legal_name")} error={errors.legal_name} hint="As on the registration papers." />
          <TextField label="Display name" required maxLength={160} value={values.display_name} onChange={set("display_name")} error={errors.display_name} hint="Shown on screens." />
          <Field label="Organization type" hint="Standalone schools are onboarded separately.">
            {(props) => <input {...props} type="text" value="Educational Trust" readOnly />}
          </Field>
          <TimeZoneField value={values.timezone} onChange={set("timezone")} error={errors.timezone} />
          <p className="pa-muted pa-tiny">
            Registration number, state and city are not stored by the current registration API,
            so they are not collected here.
          </p>
        </Panel>
      )}
      {step === 1 && (
        <Panel title="Step 2 — First Super Administrator" icon="operators">
          <TextField label="Email address" type="email" required maxLength={254} value={values.admin_email} onChange={set("admin_email")} error={errors.admin_email} hint="Usually a trustee. They accept the invitation with an account that has verified this address." />
          <Callout>{INVITATION_NOTE}</Callout>
          <p className="pa-muted pa-tiny">
            The appointment records an email address only; the administrator&rsquo;s name and
            mobile number come from their own verified account.
          </p>
        </Panel>
      )}
      {step === 2 && (
        <Panel title="Step 3 — Review & Submit" icon="checklist">
          <Review
            rows={[
              ["Legal name", trimmed.legal_name],
              ["Display name", trimmed.display_name],
              ["Organization type", "Educational Trust"],
              ["Time zone", trimmed.timezone],
              ["First Super Administrator", values.admin_email.trim()],
            ]}
          />
          <Callout>
            Submitting registers the Trust and records an invitation for its first Super
            Administrator. Both are audited.
          </Callout>
          <ErrorCallout failure={registering.failure} kind="register" />
        </Panel>
      )}
      <WizardActions
        step={step}
        last={2}
        pending={registering.pending || appointing.pending}
        submitLabel="Register Trust"
        exitHref="/platform/organizations"
        onBack={() => setStep((s) => Math.max(0, s - 1))}
        onNext={() => (step < 2 ? validate(step) && setStep(step + 1) : void submit())}
      />
    </form>
    </>
  );
}

// ---------------------------------------------------------------- Onboard School

const SCHOOL_EMPTY = {
  school_code: "",
  legal_name: "",
  display_name: "",
  timezone: "Asia/Kolkata",
  contact_email: "",
  contact_phone: "",
  contact_address: "",
  admin_email: "",
};
type SchoolValues = typeof SCHOOL_EMPTY;

/** Page 7 — Onboard Standalone School (/platform/schools/new). */
export function OnboardSchoolWizard() {
  const { status } = useSession();
  const roles = status.state === "ready" ? status.me.platform_roles : [];
  const crumbs = [{ href: "/platform/schools", label: "Schools" }, { label: "Onboard School" }];
  return (
    <>
      <PageHeading
        title="Onboard Standalone School"
        description="Three-step onboarding · School Details → First Administrator → Review."
        crumbs={crumbs}
        back={{ href: "/platform/schools", label: "Back to Schools" }}
      />
      <OwnerOnly roles={roles} what="onboard a school">
        <SchoolWizard />
      </OwnerOnly>
    </>
  );
}

function SchoolWizard() {
  const [step, setStep] = useState(0);
  const [values, setValues] = useState(SCHOOL_EMPTY);
  const [errors, setErrors] = useState<Partial<SchoolValues>>({});
  const [result, setResult] = useState<{ organization: Organization; school: School } | null>(null);
  const [appointed, setAppointed] = useState<Invitation | null>(null);
  const onboarding = useAction();
  const appointing = useAction();
  // Kept while the details are unchanged: resending it finishes an interrupted setup
  // and never creates a second school.
  const attempt = useRef<{ key: string; details: string; body: SchoolDetails } | null>(null);
  // Mirrors `attempt` for rendering: a request has been sent and is not yet abandoned.
  const [started, setStarted] = useState(false);
  // The last send failed in a way that the same request may finish (network, server).
  const [retryable, setRetryable] = useState(false);

  const set = (name: keyof SchoolValues) => (value: string) => setValues((v) => ({ ...v, [name]: value }));
  const body: SchoolDetails = {
    school_code: values.school_code.trim(),
    legal_name: values.legal_name.trim(),
    display_name: values.display_name.trim(),
    timezone: values.timezone.trim(),
    contact_email: values.contact_email.trim(),
    contact_phone: values.contact_phone.trim() || null,
    contact_address: values.contact_address.trim() || null,
  };
  const complete = result?.organization.onboarding_status === "COMPLETE";
  // Entered but not yet onboarded: leaving asks first (GROUP-A-UI-FIX-001).
  const leaveGuard = useLeaveGuard(!complete && JSON.stringify(values) !== JSON.stringify(SCHOOL_EMPTY));

  function validate(at: number) {
    const problems: Partial<SchoolValues> = {};
    if (at === 0) {
      if (!body.school_code) problems.school_code = "Enter a school code.";
      if (!body.legal_name) problems.legal_name = "Enter the legal name.";
      if (!body.display_name) problems.display_name = "Enter the display name.";
      if (!body.timezone) problems.timezone = "Choose a time zone.";
      const email = emailError(values.contact_email);
      if (email) problems.contact_email = email;
    }
    if (at === 1) {
      const email = emailError(values.admin_email);
      if (email) problems.admin_email = email;
    }
    setErrors(problems);
    return Object.keys(problems).length === 0;
  }

  async function appoint(organizationId: number) {
    const outcome = await appointing.run(() => appointFirstSuperAdmin(organizationId, values.admin_email.trim()));
    if (outcome?.ok) setAppointed(outcome.data);
  }

  async function submit() {
    if (!validate(0) || !validate(1)) return;
    const details = JSON.stringify(body);
    if (attempt.current?.details !== details) attempt.current = { key: newKey(), details, body };
    const { key, body: sent } = attempt.current;
    setStarted(true);
    const outcome = await onboarding.run(() => onboardStandaloneSchool(sent, key));
    if (outcome?.ok) {
      setResult(outcome.data);
      const finished = outcome.data.organization.onboarding_status === "COMPLETE";
      setRetryable(!finished);
      if (finished) await appoint(outcome.data.organization.id);
    } else if (outcome) {
      setRetryable(RETRYABLE.includes(outcome.kind));
    }
  }

  /** Abandon the pending request so the details can change (a new request, new key). */
  function changeDetails() {
    attempt.current = null;
    setStarted(false);
    setRetryable(false);
    setResult(null);
    onboarding.clear();
    setStep(0);
  }

  function reset() {
    setStep(0);
    setValues(SCHOOL_EMPTY);
    setErrors({});
    setResult(null);
    setAppointed(null);
    attempt.current = null;
    setStarted(false);
    setRetryable(false);
    onboarding.clear();
    appointing.clear();
  }

  if (result && complete) {
    const orgId = result.organization.id;
    return (
      <Panel title="School onboarded" icon="check" testId="wizard-result">
        <Callout tone="success" role="status">
          <strong>{result.school.display_name}</strong> ({result.school.school_code}) is set up and
          active as organization number <strong>{orgId}</strong>.
        </Callout>
        {appointed ? (
          <Callout tone="success">
            <AppointedNotice invitation={appointed} />
          </Callout>
        ) : (
          <>
            <ErrorCallout failure={appointing.failure} kind="appoint" />
            <p>The first administrator has not been appointed yet.</p>
            <button type="button" {...buttonProps("primary")} disabled={appointing.pending} onClick={() => void appoint(orgId)}>
              {appointing.pending ? "Appointing…" : "Try the appointment again"}
            </button>
          </>
        )}
        <div className="pa-button-row" style={{ marginTop: 16 }}>
          <Link href={`/platform/organizations/${orgId}`} {...buttonProps("secondary")}>
            Open organization #{orgId}
          </Link>
          <button type="button" {...buttonProps("secondary")} onClick={reset}>
            Onboard another school
          </button>
        </div>
      </Panel>
    );
  }

  // Once a request may still finish, its details stay fixed until it is settled or abandoned.
  const locked = started && (retryable || (!!result && !complete));
  const steps = ["School Details", "Administrator", "Review & Submit"];
  return (
    <>
    {/* Outside the wizard form: the dialog holds its own form, and forms must not nest. */}
    {leaveGuard}
    <form className="pa-wizard" onSubmit={(event) => event.preventDefault()} noValidate>
      <Stepper steps={steps} current={step} />
      {step === 0 && (
        <Panel title="Step 1 — School Information" icon="schools">
          <TextField label="School name (legal)" required maxLength={200} value={values.legal_name} onChange={set("legal_name")} error={errors.legal_name} hint="As on the registration papers." />
          <TextField label="Display name" required maxLength={200} value={values.display_name} onChange={set("display_name")} error={errors.display_name} hint="Shown on screens." />
          <TextField label="School code" required maxLength={40} value={values.school_code} onChange={set("school_code")} error={errors.school_code} hint="A short, unique code such as VIDYA01." />
          <Callout>
            This platform process is for standalone schools. Trust-managed schools are created
            through the Trust&rsquo;s own workflow.
          </Callout>
          <TimeZoneField value={values.timezone} onChange={set("timezone")} error={errors.timezone} />
          <TextField label="School contact email" type="email" required maxLength={254} value={values.contact_email} onChange={set("contact_email")} error={errors.contact_email} />
          <div className="pa-form-cols">
            <TextField label="Contact phone" type="tel" maxLength={32} value={values.contact_phone} onChange={set("contact_phone")} hint="Optional" />
            <TextField label="Address" maxLength={500} value={values.contact_address} onChange={set("contact_address")} hint="Optional" />
          </div>
        </Panel>
      )}
      {step === 1 && (
        <Panel title="Step 2 — First School Administrator" icon="operators">
          <TextField label="Email address" type="email" required maxLength={254} value={values.admin_email} onChange={set("admin_email")} error={errors.admin_email} hint="They accept the invitation with an account that has verified this address." />
          <Callout>{INVITATION_NOTE}</Callout>
          <p className="pa-muted pa-tiny">
            The appointment records an email address only; the administrator&rsquo;s name and
            mobile number come from their own verified account.
          </p>
        </Panel>
      )}
      {step === 2 && (
        <Panel title="Step 3 — Review & Submit" icon="checklist">
          <Review
            rows={[
              ["School name (legal)", body.legal_name],
              ["Display name", body.display_name],
              ["School code", body.school_code],
              ["Time zone", body.timezone],
              ["School contact email", body.contact_email ?? ""],
              ["Contact phone", body.contact_phone ?? ""],
              ["Address", body.contact_address ?? ""],
              ["First administrator", values.admin_email.trim()],
            ]}
          />
          {result && !complete && (
            <Callout tone="warning">
              Setup was started but has not finished, so the school cannot be used yet. Submit
              again: the same request is repeated safely and finishes the setup without creating
              anything twice.
            </Callout>
          )}
          <ErrorCallout failure={onboarding.failure} kind="onboard" />
          {onboarding.failure?.kind === "conflict" && (
            <p className="pa-muted pa-tiny">
              If this school was already onboarded, do not submit it again with new details.
            </p>
          )}
          {locked && !onboarding.pending && (
            <>
              <button type="button" {...buttonProps("link")} onClick={changeDetails}>
                Change the details (starts a new request)
              </button>
              <p className="pa-muted pa-tiny">
                An unfinished earlier setup stays pending and unusable until it is finished or
                removed by support.
              </p>
            </>
          )}
        </Panel>
      )}
      <WizardActions
        step={step}
        last={2}
        locked={locked && step === 2}
        pending={onboarding.pending || appointing.pending}
        submitLabel={result && !complete ? "Finish setup" : locked ? "Try again" : "Onboard School"}
        exitHref="/platform/schools"
        onBack={() => setStep((s) => Math.max(0, s - 1))}
        onNext={() => (step < 2 ? validate(step) && setStep(step + 1) : void submit())}
      />
    </form>
    </>
  );
}
