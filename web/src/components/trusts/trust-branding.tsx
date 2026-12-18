"use client";

import Link from "next/link";
import { useState } from "react";

import { ResourceView } from "@/components/api-states";
import { Badge, Button, Card, DataTable, DetailList, Dialog, EmptyState, Notice, PanelTabs, Section, TabPanel, linkClass } from "@/design-system";
import {
  downloadLogo,
  getIdentity,
  listBranding,
  listLogoVersions,
  type BrandingProfile,
  type LogoVersion,
  type TrustIdentity,
} from "@/lib/api/trust-branding";
import { useAccess } from "@/lib/session";
import { useResource } from "@/lib/use-resource";

import { LogoPreview, StateBadge, Swatch, period, typeName, versionState, type VersionState } from "./branding-common";
import { ActivateDialog, BrandingFormDialog, RetireDialog } from "./branding-form";
import { LogoSection, SchoolResolution } from "./branding-logo";
import { dayLabel } from "./legal-common";
import { useTrust } from "./trust-shell";

type TabId = "current" | "logo" | "history";
const TABS: { id: TabId; label: string }[] = [
  { id: "current", label: "Current Branding" },
  { id: "logo", label: "Logo and Presentation Identity" },
  { id: "history", label: "Branding History" },
];

type Dialogs =
  | { kind: "form"; mode: { kind: "create"; from: BrandingProfile | null } | { kind: "edit"; profile: BrandingProfile } }
  | { kind: "activate"; profile: BrandingProfile }
  | { kind: "retire"; profile: BrandingProfile }
  | { kind: "view"; profile: BrandingProfile };

/** Official institutional branding of one Trust: what is in effect, the logo, and every version. */
export function TrustBranding() {
  const { trust } = useTrust();
  const { can } = useAccess(trust.id);
  const canManage = can("trust_branding.manage");
  const [tab, setTab] = useState<TabId>("current");
  const [notice, setNotice] = useState<string | null>(null);
  const [version, setVersion] = useState(0);
  const [dialog, setDialog] = useState<Dialogs | null>(null);
  const identity = useResource(() => getIdentity(trust.id), `brand-identity-${trust.id}-${version}`);
  const list = useResource(() => listBranding(trust.id), `brand-list-${trust.id}-${version}`);
  const logos = useResource(() => listLogoVersions(trust.id), `brand-logos-${trust.id}-${version}`);

  const changed = (message: string) => {
    setDialog(null);
    setNotice(message);
    setVersion((v) => v + 1);
  };
  const asOf = identity.resource.state === "ready" ? identity.resource.data.as_of : null;
  const inEffectId = identity.resource.state === "ready" ? identity.resource.data.branding_profile_id : null;

  return (
    <div className="space-y-5">
      <Notice>
        This is how {trust.display_name} presents itself on future official documents. It does not change the VEENAKSHARA
        application’s own appearance, and it never replaces the institution’s legal identity.
      </Notice>
      {!canManage && <Notice>You can view branding. Changing it needs the Trust branding management permission.</Notice>}
      {notice && <Notice tone="success">{notice}</Notice>}
      <PanelTabs label="Institutional branding sections" idPrefix="brand" tabs={TABS} value={tab} onChange={setTab} />
      <TabPanel idPrefix="brand" id={tab}>
        {tab === "current" && (
          <CurrentBranding
            trustId={trust.id}
            canManage={canManage}
            identity={identity}
            list={list}
            version={version}
            onNew={(from) => setDialog({ kind: "form", mode: { kind: "create", from } })}
          />
        )}
        {tab === "logo" && (
          <ResourceView resource={logos.resource} onRetry={logos.retry} label="Loading logos">
            {(data) => (
              <div className="space-y-5">
                <LogoSection
                  trustId={trust.id}
                  canManage={canManage}
                  logos={data.items}
                  version={version}
                  onUploaded={(m) => {
                    setNotice(m);
                    setVersion((v) => v + 1);
                  }}
                />
                <SchoolResolution trustId={trust.id} version={version} />
              </div>
            )}
          </ResourceView>
        )}
        {tab === "history" && (
          <History
            list={list}
            canManage={canManage}
            asOf={asOf}
            inEffectId={inEffectId}
            onNew={() => setDialog({ kind: "form", mode: { kind: "create", from: null } })}
            onAction={setDialog}
          />
        )}
      </TabPanel>
      {dialog?.kind === "form" && (
        <BrandingFormDialog
          trustId={trust.id}
          mode={dialog.mode}
          logos={logos.resource.state === "ready" ? logos.resource.data.items : []}
          today={asOf}
          onClose={() => setDialog(null)}
          onDone={(_p, m) => changed(m)}
        />
      )}
      {dialog?.kind === "activate" && <ActivateDialog trustId={trust.id} profile={dialog.profile} onClose={() => setDialog(null)} onDone={(_p, m) => changed(m)} />}
      {dialog?.kind === "retire" && <RetireDialog trustId={trust.id} profile={dialog.profile} onClose={() => setDialog(null)} onDone={(_p, m) => changed(m)} />}
      {dialog?.kind === "view" && (
        <VersionView
          trustId={trust.id}
          profile={dialog.profile}
          state={versionState(dialog.profile, inEffectId, asOf)}
          logos={logos.resource.state === "ready" ? logos.resource.data.items : []}
          onClose={() => setDialog(null)}
        />
      )}
    </div>
  );
}

type Res<T> = ReturnType<typeof useResource<T>>;

function CurrentBranding({
  trustId, canManage, identity, list, version, onNew,
}: {
  trustId: number;
  canManage: boolean;
  identity: Res<TrustIdentity>;
  list: Res<{ items: BrandingProfile[] }>;
  version: number;
  onNew: (from: BrandingProfile | null) => void;
}) {
  return (
    <ResourceView resource={identity.resource} onRetry={identity.retry} label="Loading branding">
      {(id) => {
        const items = list.resource.state === "ready" ? list.resource.data.items : [];
        const current = items.find((p) => p.id === id.branding_profile_id) ?? null;
        const scheduled = items.filter((p) => p.status === "ACTIVE" && p.effective_from > id.as_of);
        const drafts = items.filter((p) => p.status === "DRAFT");
        return (
          <div className="space-y-5">
            {id.branding_profile_id === null ? (
              <Section title="Branding in effect">
                <EmptyState title="No branding is in effect">
                  {canManage
                    ? "Create a branding version, then activate it. Until then, documents use the organization’s own name."
                    : "No branding has been set up for this Trust."}
                </EmptyState>
                {canManage && (
                  <div className="mt-3"><Button variant="primary" onClick={() => onNew(null)}>Create branding</Button></div>
                )}
              </Section>
            ) : (
              <Section
                title="Branding in effect"
                description={`Version ${id.branding_version_number}${current ? `, ${period(current)}` : ""}. As of ${dayLabel(id.as_of)}.`}
                actions={canManage ? <Button variant="primary" onClick={() => onNew(current)}>New branding version</Button> : undefined}
              >
                <Preview trustId={trustId} id={id} version={version} />
              </Section>
            )}

            <Section title="Legal identity" description="Read from Legal Entity & Registration. Branding never changes these.">
              <DetailList
                items={[
                  ["Registered name", `${id.registered_name} (${humanSource(id.registered_name_source)})`],
                  ["Address", id.address_lines.join("\n") ? `${id.address_lines.join("\n")}\n(${humanSource(id.address_source)})` : ""],
                  ["Telephone", id.telephone],
                  ["Email", id.email],
                ]}
              />
              <p className="mt-3 text-sm">
                <Link href={`/trusts/${trustId}/legal-entity`} className={linkClass}>Open Legal Entity &amp; Registration</Link>
              </p>
            </Section>

            {scheduled.length > 0 && (
              <Section title="Scheduled branding" description="Active versions that start later. They do not apply before their start date.">
                <ul className="space-y-2 text-sm">
                  {scheduled.map((p) => (
                    <li key={p.id} className="flex flex-wrap items-center gap-2">
                      <Badge tone="blue">Scheduled</Badge>
                      <span className="font-medium text-heading">{`Version ${p.version_number}: ${p.display_name}`}</span>
                      <span className="text-secondary">{`starts ${dayLabel(p.effective_from)}`}</span>
                    </li>
                  ))}
                </ul>
              </Section>
            )}
            {drafts.length > 0 && (
              <Notice>{`${drafts.length} draft ${drafts.length === 1 ? "version is" : "versions are"} waiting to be activated. See Branding History.`}</Notice>
            )}
          </div>
        );
      }}
    </ResourceView>
  );
}

const humanSource = (s: string) => s.replaceAll("_", " ").toLowerCase();

/** The institution's presentation as it would appear, drawn from the server's own identity answer. */
function Preview({ trustId, id, version }: { trustId: number; id: TrustIdentity; version: number }) {
  return (
    <Card title="Official presentation preview">
      <div className="space-y-3" aria-label="Official presentation preview">
        {id.logo ? (
          <LogoPreview load={() => downloadLogo(trustId)} loadKey={`id-${trustId}-${id.logo.version_id}-${version}`} alt={`${id.display_name} logo`} />
        ) : (
          <p className="text-sm text-secondary">No logo is set for this version.</p>
        )}
        <div>
          <p className="text-lg font-semibold text-heading">{id.display_name}</p>
          {id.secondary_display_name && <p className="text-sm text-primary">{id.secondary_display_name}</p>}
          {id.tagline && <p className="text-sm italic text-secondary">{id.tagline}</p>}
        </div>
        <div className="flex flex-wrap gap-x-6 gap-y-2">
          <Swatch label="Primary" hex={id.primary_color_hex} />
          <Swatch label="Secondary" hex={id.secondary_color_hex} />
          <Swatch label="Accent" hex={id.accent_color_hex} />
        </div>
        <DetailList
          items={[
            ["Website", id.website],
            ["Header text", id.header_text],
            ["Footer text", id.footer_text],
            ["Letterhead layout", typeof id.letterhead?.layout === "string" ? id.letterhead.layout : ""],
          ]}
        />
        <p className="text-xs text-secondary">
          Preview of the institution’s presentation only. The VEENAKSHARA application keeps its own logo, colours and navigation.
        </p>
      </div>
    </Card>
  );
}

function History({
  list, canManage, asOf, inEffectId, onNew, onAction,
}: {
  list: Res<{ items: BrandingProfile[] }>;
  canManage: boolean;
  asOf: string | null;
  inEffectId: number | null;
  onNew: () => void;
  onAction: (d: Dialogs) => void;
}) {
  return (
    <Section
      title="Branding versions"
      description="Every version, newest first. Activated versions are never edited or deleted; a change is a new version."
      actions={canManage ? <Button variant="primary" onClick={onNew}>Create branding</Button> : undefined}
    >
      <ResourceView resource={list.resource} onRetry={list.retry} label="Loading branding history">
        {(data) =>
          data.items.length === 0 ? (
            <EmptyState title="No branding versions yet">{canManage ? "Create the first branding version." : "No branding has been set up."}</EmptyState>
          ) : (
            <DataTable
              label="Branding versions"
              rows={data.items}
              rowKey={(p) => p.id}
              columns={[
                { header: "Version", cell: (p) => `Version ${p.version_number}` },
                { header: "Display name", cell: (p) => <span className="font-medium text-heading">{p.display_name}</span> },
                { header: "Status", cell: (p) => <StateBadge state={versionState(p, inEffectId, asOf)} /> },
                { header: "Effective", cell: (p) => period(p) },
                { header: "Reason", cell: (p) => p.change_reason },
                { header: "Logo", cell: (p) => (p.logo_version_id ? "Included" : "None") },
                {
                  header: "Actions",
                  align: "right",
                  cell: (p) => {
                    const state = versionState(p, inEffectId, asOf);
                    return (
                      <span className="flex flex-wrap justify-end gap-2">
                        <Button onClick={() => onAction({ kind: "view", profile: p })} aria-label={`View version ${p.version_number}`}>View</Button>
                        {canManage && (
                          <>
                            {state === "DRAFT" && <Button onClick={() => onAction({ kind: "form", mode: { kind: "edit", profile: p } })} aria-label={`Edit version ${p.version_number}`}>Edit</Button>}
                            {state === "DRAFT" && <Button variant="primary" onClick={() => onAction({ kind: "activate", profile: p })} aria-label={`Activate version ${p.version_number}`}>Activate</Button>}
                            {(state === "DRAFT" || state === "SCHEDULED") && <Button onClick={() => onAction({ kind: "retire", profile: p })} aria-label={`Retire version ${p.version_number}`}>Retire</Button>}
                            <Button onClick={() => onAction({ kind: "form", mode: { kind: "create", from: p } })} aria-label={`New version from version ${p.version_number}`}>New version from this</Button>
                          </>
                        )}
                      </span>
                    );
                  },
                },
              ]}
            />
          )
        }
      </ResourceView>
    </Section>
  );
}

function VersionView({
  trustId, profile, state, logos, onClose,
}: {
  trustId: number;
  profile: BrandingProfile;
  state: VersionState;
  logos: LogoVersion[];
  onClose: () => void;
}) {
  const logo = logos.find((l) => l.version_id === profile.logo_version_id);
  const website = typeof profile.contact_override_json?.website === "string" ? profile.contact_override_json.website : "";
  return (
    <Dialog title={`Branding version ${profile.version_number}`} onClose={onClose}>
      <div className="space-y-4">
        <div className="flex flex-wrap items-center gap-2">
          <StateBadge state={state} />
          <span className="text-sm text-secondary">Read-only record.</span>
        </div>
        {profile.logo_version_id ? (
          <LogoPreview
            load={() => downloadLogo(trustId, profile.logo_version_id ?? undefined)}
            loadKey={`view-${profile.id}-${profile.logo_version_id}`}
            alt={`Logo of version ${profile.version_number}`}
          />
        ) : (
          <p className="text-sm text-secondary">No logo in this version.</p>
        )}
        <DetailList
          items={[
            ["Display name", profile.display_name],
            ["Secondary display name", profile.secondary_display_name],
            ["Tagline", profile.tagline],
            ["Effective", period(profile)],
            ["Logo", logo ? `Logo version ${logo.version_number} (${typeName(logo.media_type)})` : ""],
            ["Website", website],
            ["Header text", profile.header_text],
            ["Footer text", profile.footer_text],
            ["Letterhead layout", typeof profile.letterhead_json?.layout === "string" ? profile.letterhead_json.layout : ""],
            ["Reason", profile.change_reason],
            ["Recorded", dayLabel(profile.created_at)],
          ]}
        />
        <div className="flex flex-wrap gap-x-6 gap-y-2">
          <Swatch label="Primary" hex={profile.primary_color_hex} />
          <Swatch label="Secondary" hex={profile.secondary_color_hex} />
          <Swatch label="Accent" hex={profile.accent_color_hex} />
        </div>
        <div className="flex justify-end"><Button onClick={onClose}>Close</Button></div>
      </div>
    </Dialog>
  );
}
