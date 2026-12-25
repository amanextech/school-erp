/**
 * Calendar dates chosen for authorization, turned into instants in the institution's time zone.
 * The browser's own zone never takes part.
 */

import { getOrganization, getSchool } from "@/lib/api/organizations";
import { INSTITUTION_TIME_ZONE } from "@/lib/format";

/** How far ``zone``'s wall clock is ahead of UTC at ``instant``, in milliseconds. */
function offsetAt(instant: number, zone: string): number {
  const parts = new Intl.DateTimeFormat("en-US", {
    timeZone: zone,
    hourCycle: "h23",
    year: "numeric",
    month: "2-digit",
    day: "2-digit",
    hour: "2-digit",
    minute: "2-digit",
    second: "2-digit",
  }).formatToParts(instant);
  const part = (type: Intl.DateTimeFormatPartTypes) => Number(parts.find((p) => p.type === type)!.value);
  return Date.UTC(part("year"), part("month") - 1, part("day"), part("hour"), part("minute"), part("second")) - instant;
}

function instantOf(date: string, hours: number, minutes: number, seconds: number, zone: string): string {
  const [year, month, day] = date.split("-").map(Number);
  const wall = Date.UTC(year, month - 1, day, hours, minutes, seconds);
  // Twice, so a day on which the offset changes resolves with the offset in force at that moment.
  return new Date(wall - offsetAt(wall - offsetAt(wall, zone), zone)).toISOString();
}

/** The first moment of the calendar date ``YYYY-MM-DD`` at the institution, as a UTC instant. */
export const institutionDayStart = (date: string, zone: string = INSTITUTION_TIME_ZONE) =>
  instantOf(date, 0, 0, 0, zone);

/** The last second of that date, as the authorization screens have always ended a day. */
export const institutionDayEnd = (date: string, zone: string = INSTITUTION_TIME_ZONE) =>
  instantOf(date, 23, 59, 59, zone);

/**
 * The School's effective zone, else the Trust's. Where the server does not show the record to this person,
 * the approved institutional default (IST) applies.
 */
export async function institutionZone(organizationId: number, schoolId?: number | null): Promise<string> {
  if (schoolId) {
    const school = await getSchool(organizationId, schoolId);
    if (school.ok && school.data?.effective_timezone) return school.data.effective_timezone;
  }
  const trust = await getOrganization(organizationId);
  return (trust.ok && trust.data?.timezone) || INSTITUTION_TIME_ZONE;
}
