/**
 * The API returns UTC instants, some without a zone suffix. Without one the browser
 * would read them as local time, so UTC is made explicit.
 */
export function parseInstant(value: string): Date {
  return new Date(/(?:Z|[+-]\d{2}:?\d{2})$/i.test(value) ? value : `${value}Z`);
}

export function formatDate(value: string | null | undefined): string {
  if (!value) return "—";
  const date = parseInstant(value);
  if (Number.isNaN(date.getTime())) return value;
  return date.toLocaleDateString("en-IN", { day: "numeric", month: "short", year: "numeric" });
}

export function formatDateTime(value: string | null | undefined): string {
  if (!value) return "—";
  const date = parseInstant(value);
  if (Number.isNaN(date.getTime())) return value;
  return date.toLocaleString("en-IN", { dateStyle: "medium", timeStyle: "short" });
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
