"use client";

import { useState } from "react";

import { ActionError, FailureState, ResourceView, useAction } from "@/components/api-states";
import {
  Badge,
  Button,
  Card,
  DetailList,
  EmptyState,
  FormDialog,
  FormField,
  Input,
  LoadingState,
  Notice,
  Section,
  Select,
  PanelTabs,
  TabPanel,
  Textarea,
} from "@/design-system";
import {
  createBody,
  getGovOptions,
  getRegister,
  listBodies,
  listGovMembers,
  retireBody,
  updateBody,
  type Body,
  type GovMember,
  type GovOptions,
  type Register,
} from "@/lib/api/governance-register";
import type { Organization } from "@/lib/api/organizations";
import { useAccess } from "@/lib/session";
import { useResource } from "@/lib/use-resource";

import { AppointmentsSection } from "./governance-appointments";
import { MembersSection } from "./governance-members";
import { dayLabel, humanize, todayIn } from "./legal-common";
import { useTrust } from "./trust-shell";

export type GovData = {
  bodies: Body[];
  members: GovMember[];
  options: GovOptions;
  /** Bumped after every change so lists re-read the server. */
  version: number;
};

type TabId = "bodies" | "members" | "appointments" | "representatives" | "history";

const TABS: { id: TabId; label: string }[] = [
  { id: "bodies", label: "Governing Bodies" },
  { id: "members", label: "Governance Members" },
  { id: "appointments", label: "Offices & Appointments" },
  { id: "representatives", label: "Authorized Representatives" },
  { id: "history", label: "Governance History" },
];

/** Governing bodies, members, appointments and authorized representatives of one Trust. */
export function GovernanceRegister() {
  const { trust } = useTrust();
  const { can } = useAccess(trust.id);
  const [tab, setTab] = useState<TabId>("bodies");
  const [notice, setNotice] = useState<string | null>(null);
  const [version, setVersion] = useState(0);
  const options = useResource(() => getGovOptions(trust.id), `gov-options-${trust.id}`);
  const bodies = useResource(() => listBodies(trust.id), `gov-bodies-${trust.id}`);
  const members = useResource(() => listGovMembers(trust.id), `gov-members-${trust.id}`);
  const canManage = can("trust_governance.manage");

  async function changed(message: string) {
    setNotice(message);
    setVersion((v) => v + 1);
    await Promise.all([bodies.reload(), members.reload()]);
  }


  const failed = [options, bodies, members].find((r) => r.resource.state === "failed");
  const ready = options.resource.state === "ready" && bodies.resource.state === "ready" && members.resource.state === "ready";
  const data: GovData | null = ready
    ? {
        options: (options.resource as { data: GovOptions }).data,
        bodies: (bodies.resource as { data: { items: Body[] } }).data.items,
        members: (members.resource as { data: { items: GovMember[] } }).data.items,
        version,
      }
    : null;

  return (
    <div className="space-y-5">
      <PanelTabs label="Governance register sections" idPrefix="gov" tabs={TABS} value={tab} onChange={setTab} />
      {!canManage && <Notice>You can view the governance register. Changing it needs the governance management permission.</Notice>}
      {notice && <Notice tone="success">{notice}</Notice>}
      <TabPanel idPrefix="gov" id={tab}>
        {failed && failed.resource.state === "failed" ? (
          <FailureState failure={failed.resource.failure} onRetry={failed.retry} />
        ) : !data ? (
          <LoadingState label="Loading governance register" />
        ) : (
          <>
            {tab === "bodies" && <BodiesSection trust={trust} data={data} canManage={canManage} onChanged={changed} />}
            {tab === "members" && <MembersSection trust={trust} data={data} canManage={canManage} onChanged={changed} />}
            {tab === "appointments" && <AppointmentsSection trust={trust} data={data} mode="all" canManage={canManage} onChanged={changed} />}
            {tab === "representatives" && <AppointmentsSection trust={trust} data={data} mode="representatives" canManage={canManage} onChanged={changed} />}
            {tab === "history" && <HistorySection trust={trust} data={data} />}
          </>
        )}
      </TabPanel>
    </div>
  );
}

function BodyCard({ body, appointments, data, actions }: { body: Body; appointments: Register["bodies"][number]["appointments"]; data: GovData; actions?: React.ReactNode }) {
  const retired = body.status !== "ACTIVE";
  const person = (id: number) => data.members.find((m) => m.id === id)?.full_name ?? `Member #${id}`;
  return (
    <Card>
      <div className="flex flex-wrap items-start justify-between gap-3">
        <div>
          <h3 className="text-base font-semibold text-heading">{body.name}</h3>
          <p className="text-xs text-secondary">
            {body.body_code} · {humanize(body.body_type)}
            {body.established_on ? ` · established ${dayLabel(body.established_on)}` : ""}
          </p>
        </div>
        <div className="flex flex-wrap items-center gap-2">
          <Badge tone={retired ? "grey" : "green"}>{retired ? humanize(body.status) : "Active"}</Badge>
          {actions}
        </div>
      </div>
      {body.description && <p className="mt-2 text-sm text-secondary">{body.description}</p>}
      <div className="mt-3">
        {appointments.length === 0 ? (
          <p className="text-sm text-secondary">No appointments in force on this date.</p>
        ) : (
          <ul className="divide-y divide-line text-sm">
            {appointments.map((a) => (
              <li key={a.id} className="flex flex-wrap items-center justify-between gap-2 py-2">
                <span>
                  <span className="font-medium">{person(a.person_id)}</span> · {a.designation}
                </span>
                <span className="flex flex-wrap items-center gap-2 text-xs text-secondary">
                  {a.is_authorized_representative && <Badge tone="amber">Authorized representative</Badge>}
                  {dayLabel(a.effective_from)} – {a.effective_to ? dayLabel(a.effective_to) : "open"}
                </span>
              </li>
            ))}
          </ul>
        )}
      </div>
    </Card>
  );
}

function BodiesSection({ trust, data, canManage, onChanged }: { trust: Organization; data: GovData; canManage: boolean; onChanged: (m: string) => Promise<void> }) {
  const [dialog, setDialog] = useState<{ kind: "add" } | { kind: "edit" | "retire"; body: Body } | null>(null);
  const { resource, retry } = useResource(() => getRegister(trust.id), `gov-register-${trust.id}-${data.version}`);

  async function done(message: string) {
    setDialog(null);
    await onChanged(message);
  }

  return (
    <Section
      title="Governing bodies"
      actions={canManage ? <Button variant="primary" onClick={() => setDialog({ kind: "add" })}>Add governing body</Button> : undefined}
    >
      <ResourceView resource={resource} onRetry={retry} label="Loading governing bodies">
        {(register) =>
          register.bodies.length === 0 ? (
            <EmptyState title="No governing bodies yet">
              {canManage
                ? "Create the boards and committees that govern this institution, then appoint members to them."
                : "None have been recorded for this Trust."}
              {canManage && (
                <span className="mt-3 block">
                  <Button variant="primary" onClick={() => setDialog({ kind: "add" })}>Add governing body</Button>
                </span>
              )}
            </EmptyState>
          ) : (
            <div className="space-y-4">
              <p className="text-sm text-secondary">Appointments shown are those in force on {dayLabel(register.today)}.</p>
              {register.bodies.map(({ body, appointments }) => (
                <BodyCard
                  key={body.id}
                  body={body}
                  appointments={appointments}
                  data={data}
                  actions={
                    canManage && body.status === "ACTIVE" ? (
                      <>
                        <Button onClick={() => setDialog({ kind: "edit", body })}>Edit</Button>
                        <Button onClick={() => setDialog({ kind: "retire", body })}>Retire</Button>
                      </>
                    ) : undefined
                  }
                />
              ))}
            </div>
          )
        }
      </ResourceView>
      {dialog && dialog.kind !== "retire" && (
        <BodyDialog
          trust={trust}
          data={data}
          body={dialog.kind === "edit" ? dialog.body : null}
          onClose={() => setDialog(null)}
          onDone={() => done(dialog.kind === "edit" ? "Governing body updated." : "Governing body created.")}
          onStale={() => void done("Reloaded the latest governing bodies.")}
        />
      )}
      {dialog?.kind === "retire" && (
        <RetireDialog trust={trust} body={dialog.body} onClose={() => setDialog(null)} onDone={() => done("Governing body retired. Its history is kept.")} onStale={() => void done("Reloaded the latest governing bodies.")} />
      )}
    </Section>
  );
}

function BodyDialog({ trust, data, body, onClose, onDone, onStale }: { trust: Organization; data: GovData; body: Body | null; onClose: () => void; onDone: () => Promise<void>; onStale: () => void }) {
  const today = todayIn(trust.timezone);
  const [code, setCode] = useState("");
  const [name, setName] = useState(body?.name ?? "");
  const [type, setType] = useState(body?.body_type ?? "");
  const [description, setDescription] = useState(body?.description ?? "");
  const [established, setEstablished] = useState(body?.established_on ?? "");
  const [errors, setErrors] = useState<Record<string, string>>({});
  const { pending, failure, run } = useAction();

  async function submit() {
    const p: Record<string, string> = {};
    if (!body && !code.trim()) p.code = "Enter a short code.";
    if (!name.trim()) p.name = "Enter the name.";
    if (!type) p.type = "Choose the type.";
    setErrors(p);
    if (Object.keys(p).length) return;
    const result = body
      ? await run(() => {
          const changes: Parameters<typeof updateBody>[2] = { expected_row_version: body.row_version };
          if (name.trim() !== body.name) changes.name = name.trim();
          if (type !== body.body_type) changes.body_type = type;
          if (description.trim() !== (body.description ?? "")) changes.description = description.trim() || null;
          if (established !== (body.established_on ?? "")) changes.established_on = established || null;
          return updateBody(trust.id, body.id, changes);
        })
      : await run(() =>
          createBody(trust.id, {
            body_code: code.trim(),
            name: name.trim(),
            body_type: type,
            description: description.trim() || null,
            established_on: established || null,
          }),
        );
    if (result?.ok) await onDone();
  }

  return (
    <FormDialog title={body ? "Edit governing body" : "Add governing body"} submitLabel={body ? "Save changes" : "Create body"} pending={pending} onSubmit={() => void submit()} onClose={onClose}>
      {body ? (
        <DetailList items={[["Code (permanent)", body.body_code]]} />
      ) : (
        <FormField label="Code" error={errors.code} hint="Short and unique within this Trust. It cannot be changed later.">
          {(props) => <Input {...props} maxLength={40} value={code} onChange={(e) => setCode(e.target.value)} />}
        </FormField>
      )}
      <FormField label="Name" error={errors.name}>
        {(props) => <Input {...props} maxLength={160} value={name} onChange={(e) => setName(e.target.value)} />}
      </FormField>
      <FormField label="Type" error={errors.type}>
        {(props) => (
          <Select {...props} value={type} onChange={(e) => setType(e.target.value)}>
            <option value="">Choose…</option>
            {data.options.body_types.map((t) => (<option key={t} value={t}>{humanize(t)}</option>))}
          </Select>
        )}
      </FormField>
      <FormField label="Established on" optional>
        {(props) => <Input {...props} type="date" max={today} value={established} onChange={(e) => setEstablished(e.target.value)} />}
      </FormField>
      <FormField label="Description" optional>
        {(props) => <Textarea {...props} rows={2} maxLength={500} value={description} onChange={(e) => setDescription(e.target.value)} />}
      </FormField>
      <ActionError failure={failure} forbidden="You don’t have permission to manage the governance register." onReload={onStale} />
    </FormDialog>
  );
}

function RetireDialog({ trust, body, onClose, onDone, onStale }: { trust: Organization; body: Body; onClose: () => void; onDone: () => Promise<void>; onStale: () => void }) {
  const { pending, failure, run } = useAction();
  async function submit() {
    const result = await run(() => retireBody(trust.id, body.id, body.row_version));
    if (result?.ok) await onDone();
  }
  return (
    <FormDialog title={`Retire ${body.name}`} submitLabel="Retire governing body" danger pending={pending} onSubmit={() => void submit()} onClose={onClose}>
      <p className="text-sm leading-6 text-secondary">
        Retiring closes this body: it can no longer be edited or receive appointments, and its code stays reserved.
        Its history is kept. Retirement is refused while the body has a current or future appointment. Nothing is
        ended automatically, so end or cancel those appointments first.
      </p>
      <ActionError failure={failure} forbidden="You don’t have permission to manage the governance register." onReload={onStale} />
    </FormDialog>
  );
}

function HistorySection({ trust, data }: { trust: Organization; data: GovData }) {
  const today = todayIn(trust.timezone);
  const [asOf, setAsOf] = useState(today);
  const { resource, retry } = useResource(() => getRegister(trust.id, asOf), `gov-history-${trust.id}-${asOf}-${data.version}`);
  return (
    <div className="space-y-8">
      <Section title="Structure on a date">
        <div className="space-y-4">
          <div className="max-w-xs">
            <FormField label="As of" hint="Shows who held office on that date. Read-only.">
              {(props) => <Input {...props} type="date" value={asOf} onChange={(e) => e.target.value && setAsOf(e.target.value)} />}
            </FormField>
          </div>
          <ResourceView resource={resource} onRetry={retry} label="Loading structure">
            {(register) =>
              register.bodies.length === 0 ? (
                <EmptyState title="No governing bodies">Nothing was recorded for this Trust.</EmptyState>
              ) : (
                <div className="space-y-4">
                  <p className="text-sm text-secondary">Appointments in force on {dayLabel(register.as_of)}.</p>
                  {register.bodies.map(({ body, appointments }) => (
                    <BodyCard key={body.id} body={body} appointments={appointments} data={data} />
                  ))}
                </div>
              )
            }
          </ResourceView>
        </div>
      </Section>
      <AppointmentsSection trust={trust} data={data} mode="history" canManage={false} onChanged={async () => {}} />
    </div>
  );
}
