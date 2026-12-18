/**
 * The API returns UTC instants, some without a zone suffix. Without one the browser
 * would read them as local time, so UTC is made explicit.
 */
export function parseInstant(value: string): Date {
  return new Date(/(?:Z|[+-]\d{2}:?\d{2})$/i.test(value) ? value : `${value}Z`);
}

/**
 * VEENAKSHARA launches in Gujarat, so institutional dates and times are Indian Standard Time. The identifier is
 * the IANA name, never a fixed offset. Storage, audit and API timestamps stay UTC.
 */
export const INSTITUTION_TIME_ZONE = "Asia/Kolkata";
export const INSTITUTION_TIME_ZONE_LABEL = "Indian Standard Time (IST)";

/**
 * Today's calendar date at the institution, as `YYYY-MM-DD`. ``zone`` is the server's effective zone, which
 * differs only for a record older than the IST policy; the screen then uses the zone it shows.
 */
export function todayAtInstitution(now: Date = new Date(), zone?: string | null): string {
  return new Intl.DateTimeFormat("en-CA", { timeZone: zone || INSTITUTION_TIME_ZONE }).format(now);
}

export function formatDate(value: string | null | undefined): string {
  if (!value) return "—";
  const date = parseInstant(value);
  if (Number.isNaN(date.getTime())) return value;
  return date.toLocaleDateString("en-IN", { day: "numeric", month: "short", year: "numeric", timeZone: INSTITUTION_TIME_ZONE });
}

export function formatDateTime(value: string | null | undefined): string {
  if (!value) return "—";
  const date = parseInstant(value);
  if (Number.isNaN(date.getTime())) return value;
  return date.toLocaleString("en-IN", { dateStyle: "medium", timeStyle: "short", timeZone: INSTITUTION_TIME_ZONE });
}

export const isPast = (value: string) => parseInstant(value).getTime() <= Date.now();

export const daysFromNow = (days: number) =>
  new Date(Date.now() + days * 24 * 60 * 60 * 1000).toISOString();

export const emailError = (value: string) =>
  !value.trim()
    ? "Enter an email address."
    : /^[^\s@]+@[^\s@]+$/.test(value.trim())
      ? undefined
      : "Enter a valid email address, such as name@school.org.";
