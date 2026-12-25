"use client";

/** Names for the School's academic records, and small pieces the teaching screens share. */

import { useState } from "react";

import { ActionError, useAction } from "@/components/api-states";
import { Badge, FormDialog, FormField, Textarea, type BadgeTone } from "@/design-system";
import { getConfig, listYears, type AcademicYear, type ConfigDetail } from "@/lib/api/academics";
import type { ApiResult } from "@/lib/api/client";
import { listSubjects } from "@/lib/api/curriculum";

export interface Academics {
  years: AcademicYear[];
  configs: Map<number, ConfigDetail>;
  subjects: { id: number; name: string }[];
  /** False when this person may not read the academic structure: ids are shown instead. */
  readable: boolean;
}

export const NO_ACADEMICS: Academics = { years: [], configs: new Map(), subjects: [], readable: false };

export async function loadAcademics(
  organizationId: number,
  schoolId: number,
  allowed: boolean,
): Promise<Academics> {
  if (!allowed) return NO_ACADEMICS;
  const [years, subjects] = await Promise.all([
    listYears(organizationId, schoolId, 50, 0),
    listSubjects(organizationId, schoolId),
  ]);
  if (!years.ok) return NO_ACADEMICS;
  const ids = [...new Set(years.data.items.flatMap((y) => (y.academic_config_id ? [y.academic_config_id] : [])))];
  const details = await Promise.all(ids.map((id) => getConfig(organizationId, schoolId, id)));
  const configs = new Map<number, ConfigDetail>();
  details.forEach((detail, index) => {
    if (detail.ok) configs.set(ids[index], detail.data);
  });
  return {
    years: years.data.items,
    configs,
    subjects: subjects.ok ? subjects.data.items : [],
    readable: true,
  };
}

export function placeName(
  data: Academics,
  yearId: number | null,
  classId: number | null,
  sectionId: number | null,
) {
  const year = data.years.find((y) => y.id === yearId);
  const config = year?.academic_config_id ? data.configs.get(year.academic_config_id) : undefined;
  const klass = config?.classes.find((c) => c.id === classId)?.name ?? (classId ? `Class #${classId}` : "—");
  if (!sectionId) return klass;
  return `${klass} · ${config?.sections.find((s) => s.id === sectionId)?.name ?? `Section #${sectionId}`}`;
}

export const yearLabel = (data: Academics, yearId: number | null) =>
  data.years.find((y) => y.id === yearId)?.name ?? (yearId ? `Year #${yearId}` : "—");

export const subjectLabel = (data: Academics, subjectId: number | null) =>
  subjectId ? (data.subjects.find((s) => s.id === subjectId)?.name ?? `Subject #${subjectId}`) : "—";

export const responsibilityLabel = (value: string) =>
  value === "CLASS_TEACHER" ? "Class teacher" : value === "SUBJECT_TEACHER" ? "Subject teacher" : value;

const STATE_TONES: Record<string, BadgeTone> = {
  CURRENT: "green",
  ACTIVE: "green",
  SCHEDULED: "blue",
  EXPIRED: "grey",
  ENDED: "grey",
  CANCELLED: "grey",
  REVOKED: "grey",
  UNVERIFIED_TIME: "amber",
};

/** A state exactly as the server reports it. */
export function StateBadge({ state }: { state: string }) {
  const words = state.replaceAll("_", " ").toLowerCase();
  return <Badge tone={STATE_TONES[state] ?? "grey"}>{words.charAt(0).toUpperCase() + words.slice(1)}</Badge>;
}

/** A consequential change that needs a written reason and is sent once. */
export function ReasonDialog<T>({
  title,
  confirmLabel,
  children,
  action,
  onDone,
  onClose,
}: {
  title: string;
  confirmLabel: string;
  children: React.ReactNode;
  action: (reason: string) => Promise<ApiResult<T>>;
  onDone: (data: T) => void;
  onClose: () => void;
}) {
  const [reason, setReason] = useState("");
  const [missing, setMissing] = useState(false);
  const { pending, failure, run } = useAction();

  async function submit() {
    setMissing(!reason.trim());
    if (!reason.trim()) return;
    const result = await run(() => action(reason.trim()));
    if (result?.ok) onDone(result.data);
  }

  return (
    <FormDialog title={title} submitLabel={confirmLabel} danger pending={pending} onSubmit={() => void submit()} onClose={onClose}>
      <div className="text-sm">{children}</div>
      <FormField label="Reason" error={missing ? "Give a reason." : undefined}>
        {(props) => <Textarea {...props} maxLength={500} value={reason} onChange={(e) => setReason(e.target.value)} />}
      </FormField>
      <ActionError failure={failure} />
    </FormDialog>
  );
}
