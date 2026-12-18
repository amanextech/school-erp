import { Badge, type BadgeTone } from "@/design-system";
import type { AcademicYear } from "@/lib/api/academics";
import { todayAtInstitution } from "@/lib/format";

const RECORD: Record<string, [BadgeTone, string]> = {
  DRAFT: ["amber", "Draft"],
  ACTIVE: ["green", "Active"],
  CLOSED: ["grey", "Closed"],
  ARCHIVED: ["grey", "Archived"],
  INACTIVE: ["grey", "Inactive"],
  CANCELLED: ["grey", "Cancelled"],
};

export function RecordBadge({ status }: { status: string }) {
  const [tone, label] = RECORD[status] ?? ["grey", status];
  return <Badge tone={tone}>{label}</Badge>;
}

export interface Effect {
  label: string;
  tone: BadgeTone;
  /** Why the calendar of this year does, or does not, apply. */
  explanation: string;
}

/**
 * What a year's calendar currently means, following the server's working-day resolution: only a year that
 * has been activated decides anything. "Today" is read in the year's effective time zone (DEC-IST-001).
 */
export function yearEffect(year: AcademicYear, now: Date = new Date()): Effect {
  const today = todayAtInstitution(now, year.effective_timezone);
  if (year.status === "DRAFT")
    return { label: "Not in effect", tone: "amber", explanation: "This is a draft. Its calendar does not affect working days until the year is activated." };
  if (!year.activated_at)
    return { label: "Never took effect", tone: "grey", explanation: "This year was archived while still a draft, so its calendar never applied." };
  if (year.status !== "ACTIVE")
    return { label: "Historical", tone: "grey", explanation: "This year is closed to changes. Its calendar is kept as history." };
  if (today < year.starts_on)
    return { label: "Upcoming", tone: "blue", explanation: "This year is active and its calendar applies from its start date." };
  if (today > year.ends_on)
    return { label: "Past end date", tone: "amber", explanation: "The end date has passed and the year has not been closed." };
  return { label: "Current", tone: "green", explanation: "Today falls within this active year, so its calendar is in effect." };
}
