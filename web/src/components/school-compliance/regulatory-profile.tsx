"use client";

import Link from "next/link";
import { useState } from "react";

import { ActionError, ResourceView, useAction } from "@/components/api-states";
import { dayLabel } from "@/components/trusts/legal-common";
import { Button, DetailList, EmptyState, FormDialog, FormField, Input, Notice, Section, Select, Textarea, linkClass } from "@/design-system";
import { getRegulatoryProfile, saveRegulatoryProfile, verifyRegulatoryProfile, type RegulatoryProfile as Profile } from "@/lib/api/school-regulatory";
import { useResource } from "@/lib/use-resource";

import { ComplianceFrame, NOT_GOVERNMENT, useSchoolCompliance, verificationLabel, verifiedOn, VerifyDialog } from "./compliance-common";
import { SchoolIdentifiers } from "./school-identifiers";

export function RegulatoryProfile() {
  const { orgId, schoolId } = useSchoolCompliance();
  return (
    <ComplianceFrame>
      {/* Keyed so that nothing typed or loaded for one School survives a switch. */}
      <ProfileScreen key={`${orgId}-${schoolId}`} />
    </ComplianceFrame>
  );
}

function established(profile: Profile) {
  if (profile.establishment_precision === "EXACT_DATE") return dayLabel(profile.establishment_date);
  if (profile.establishment_precision === "YEAR_ONLY") return String(profile.establishment_year ?? "");
  return "Not known";
}

function ProfileScreen() {
  const { orgId, schoolId, can } = useSchoolCompliance();
  const { resource, reload, retry } = useResource(() => getRegulatoryProfile(orgId, schoolId), `regulatory-${orgId}-${schoolId}`);
  const [dialog, setDialog] = useState<"edit" | "verify" | null>(null);
  const [notice, setNotice] = useState<string | null>(null);
  const canManage = can("school_regulatory.manage");
  const canVerify = can("school_regulatory.verify");

  async function done(message: string) {
    setDialog(null);
    setNotice(message);
    await reload();
  }

  return (
    <div className="space-y-6">
      <ResourceView resource={resource} onRetry={retry} label="Loading regulatory profile">
        {({ profile, derived_academic_levels }) => (
          <Section
            title="Statutory and regulatory profile"
            actions={
              <>
                {canManage && (
                  <Button variant="primary" onClick={() => { setNotice(null); setDialog("edit"); }}>
                    {profile ? "Edit regulatory profile" : "Record regulatory profile"}
                  </Button>
                )}
                {canVerify && profile && (
                  <Button onClick={() => { setNotice(null); setDialog("verify"); }}>Verify profile</Button>
                )}
              </>
            }
          >
            <div className="space-y-3">
              {notice && <Notice tone="success">{notice}</Notice>}
              <Notice>
                Choosing an academic board in{" "}
                <Link className={linkClass} href={`/trusts/${orgId}/schools/${schoolId}/academic-setup`}>Academic Setup</Link>{" "}
                configures teaching. It is not affiliation or recognition; record those under Affiliations and recognition.
              </Notice>
              {!profile ? (
                <EmptyState title="No regulatory profile recorded">
                  {canManage ? "Record how the School is established and classified." : "Nothing has been recorded for this School."}
                </EmptyState>
              ) : (
                <>
                  <DetailList
                    items={[
                      ["Established", established(profile)],
                      ["Management classification", profile.management_classification],
                      ["School classification", profile.school_classification],
                      ["Educational and regulatory authorities", profile.regulatory_authorities_json?.join("\n")],
                      ["Declared grade coverage", profile.declared_grade_coverage],
                      ["Verification", verificationLabel(profile.verification_status)],
                      ["Verification recorded on", verifiedOn(profile.verified_at)],
                      // The server keeps the last note after an amendment; show it only with its own verification.
                      ["Verification notes", profile.verified_at ? profile.verification_notes : null],
                      ["Reason for the latest change", profile.change_reason],
                      ["Record version", String(profile.row_version)],
                    ]}
                  />
                  <p className="text-xs text-secondary">
                    {NOT_GOVERNMENT} Only the current profile is shown; earlier values are kept in the audit record.
                  </p>
                </>
              )}
              <DetailList
                items={[[
                  "Levels in the active academic setup (not a statement of recognition)",
                  derived_academic_levels.join(", ") || "No active academic setup",
                ]]}
              />
            </div>
            {dialog === "edit" && (
              <ProfileDialog
                orgId={orgId}
                schoolId={schoolId}
                profile={profile}
                onClose={() => setDialog(null)}
                onDone={() => void done("Regulatory profile saved.")}
                onStale={() => void done("Reloaded the latest profile. Check it before changing it again.")}
              />
            )}
            {dialog === "verify" && profile && (
              <VerifyDialog
                title="Verify regulatory profile"
                current={profile.verification_status}
                action={(status, notes) =>
                  verifyRegulatoryProfile(orgId, schoolId, {
                    expected_row_version: profile.row_version,
                    verification_status: status,
                    verification_notes: notes,
                  })
                }
                onClose={() => setDialog(null)}
                onDone={() => void done("Verification recorded.")}
                onStale={() => void done("Reloaded the latest profile.")}
              />
            )}
          </Section>
        )}
      </ResourceView>
      <SchoolIdentifiers />
    </div>
  );
}

function ProfileDialog({
  orgId,
  schoolId,
  profile,
  onClose,
  onDone,
  onStale,
}: {
  orgId: number;
  schoolId: number;
  profile: Profile | null;
  onClose: () => void;
  onDone: () => void;
  onStale: () => void;
}) {
  const [f, setF] = useState({
    precision: profile?.establishment_precision ?? "YEAR_ONLY",
    year: profile?.establishment_year ? String(profile.establishment_year) : "",
    date: profile?.establishment_date ?? "",
    management: profile?.management_classification ?? "",
    classification: profile?.school_classification ?? "",
    authorities: profile?.regulatory_authorities_json?.join("\n") ?? "",
    grades: profile?.declared_grade_coverage ?? "",
    reason: "",
  });
  const [errors, setErrors] = useState<Record<string, string>>({});
  const { pending, failure, run } = useAction();
  const set = (k: keyof typeof f) => (e: { target: { value: string } }) => setF({ ...f, [k]: e.target.value });

  async function submit() {
    const problems: Record<string, string> = {};
    const year = Number(f.year);
    if (f.precision === "YEAR_ONLY" && (!/^\d{4}$/.test(f.year) || year < 1700 || year > 2200))
      problems.year = "Enter a year between 1700 and 2200.";
    if (f.precision === "EXACT_DATE" && !f.date) problems.date = "Enter the establishment date.";
    if (!f.reason.trim()) problems.reason = "Say why this is being recorded or changed.";
    setErrors(problems);
    if (Object.keys(problems).length) return;
    const authorities = f.authorities.split("\n").map((line) => line.trim()).filter(Boolean);
    const result = await run(() =>
      saveRegulatoryProfile(orgId, schoolId, {
        establishment_precision: f.precision,
        establishment_year: f.precision === "YEAR_ONLY" ? year : null,
        establishment_date: f.precision === "EXACT_DATE" ? f.date : null,
        management_classification: f.management.trim() || null,
        school_classification: f.classification.trim() || null,
        regulatory_authorities: authorities.length ? authorities : null,
        declared_grade_coverage: f.grades.trim() || null,
        change_reason: f.reason.trim(),
        expected_row_version: profile?.row_version ?? null,
      }),
    );
    if (result?.ok) onDone();
  }

  return (
    <FormDialog
      title={profile ? "Edit regulatory profile" : "Record regulatory profile"}
      submitLabel="Save profile"
      pending={pending}
      onSubmit={() => void submit()}
      onClose={onClose}
    >
      {profile?.verified_at && (
        <Notice tone="warning">Saving a change returns the verification to “Provided by the institution”.</Notice>
      )}
      <FormField label="Establishment">
        {(props) => (
          <Select {...props} value={f.precision} onChange={set("precision")}>
            <option value="YEAR_ONLY">Year known</option>
            <option value="EXACT_DATE">Exact date known</option>
            <option value="UNKNOWN">Not known</option>
          </Select>
        )}
      </FormField>
      {f.precision === "YEAR_ONLY" && (
        <FormField label="Year of establishment" error={errors.year}>
          {(props) => <Input {...props} inputMode="numeric" maxLength={4} value={f.year} onChange={set("year")} />}
        </FormField>
      )}
      {f.precision === "EXACT_DATE" && (
        <FormField label="Date of establishment" error={errors.date}>
          {(props) => <Input {...props} type="date" value={f.date} onChange={set("date")} />}
        </FormField>
      )}
      <FormField label="Management classification" optional hint="For example, private unaided or government aided.">
        {(props) => <Input {...props} maxLength={64} value={f.management} onChange={set("management")} />}
      </FormField>
      <FormField label="School classification" optional hint="For example, co-educational day school.">
        {(props) => <Input {...props} maxLength={64} value={f.classification} onChange={set("classification")} />}
      </FormField>
      <FormField label="Educational and regulatory authorities" optional hint="One per line.">
        {(props) => <Textarea {...props} rows={3} value={f.authorities} onChange={set("authorities")} />}
      </FormField>
      <FormField label="Declared grade coverage" optional>
        {(props) => <Input {...props} maxLength={160} value={f.grades} onChange={set("grades")} />}
      </FormField>
      <FormField label="Reason for this change" error={errors.reason}>
        {(props) => <Textarea {...props} rows={2} maxLength={500} value={f.reason} onChange={set("reason")} />}
      </FormField>
      <ActionError failure={failure} forbidden="You don’t have permission to change the regulatory profile." onReload={onStale} />
    </FormDialog>
  );
}
