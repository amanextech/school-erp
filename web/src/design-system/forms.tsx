import {
  useId,
  type ButtonHTMLAttributes,
  type InputHTMLAttributes,
  type ReactNode,
  type SelectHTMLAttributes,
  type TextareaHTMLAttributes,
} from "react";

const CONTROL =
  "on-surface min-h-10 w-full rounded-control border border-field bg-surface px-3 py-2 text-sm text-primary aria-invalid:border-danger disabled:bg-neutral-tint disabled:text-neutral-ink";

export function Input({ className = "", ...props }: InputHTMLAttributes<HTMLInputElement>) {
  return <input className={`${CONTROL} ${className}`} {...props} />;
}

/**
 * An input with one small action (Show, Change, …) drawn inside its border, so the
 * control keeps the full width of every other field. `reserve` is the right-hand space
 * kept clear for the action; it must fit the action's longest label.
 */
export function InputWithAction({
  action,
  reserve = "4.5rem",
  className = "",
  style,
  ...props
}: InputHTMLAttributes<HTMLInputElement> & { action: ReactNode; reserve?: string }) {
  return (
    <div className="relative">
      <Input {...props} className={className} style={{ ...style, paddingRight: reserve }} />
      <div className="absolute inset-y-1 right-1 flex items-stretch">{action}</div>
    </div>
  );
}

/** The button to place in `InputWithAction`. Always `type="button"`. */
export function InputAction({
  className = "",
  ...props
}: ButtonHTMLAttributes<HTMLButtonElement>) {
  return (
    <button
      type="button"
      className={`rounded-[calc(var(--radius-control)-0.25rem)] px-3 text-sm font-medium text-heading hover:bg-surface-muted disabled:text-secondary ${className}`}
      {...props}
    />
  );
}

/** `unstyled` keeps the native element and its behaviour but takes the caller's `className` alone (Platform surfaces with their own styling). */
export function Select({
  className = "",
  unstyled,
  ...props
}: SelectHTMLAttributes<HTMLSelectElement> & { unstyled?: boolean }) {
  return <select className={unstyled ? className : `${CONTROL} ${className}`} {...props} />;
}

export function Textarea({ className = "", ...props }: TextareaHTMLAttributes<HTMLTextAreaElement>) {
  return <textarea className={`${CONTROL} ${className}`} {...props} />;
}

/** A checkbox with its label; `hint` is a second line under it. */
export function Checkbox({
  children,
  hint,
  ...props
}: InputHTMLAttributes<HTMLInputElement> & { children: ReactNode; hint?: ReactNode }) {
  return (
    <label className="flex items-start gap-2 py-1.5 text-sm has-disabled:text-secondary">
      <input type="checkbox" className="mt-0.5 size-4 shrink-0 accent-heading" {...props} />
      <span>
        {children}
        {hint && <span className="block text-xs text-secondary">{hint}</span>}
      </span>
    </label>
  );
}

/** A bordered group of related controls. */
export function FieldGroup({ legend, children }: { legend: string; children: ReactNode }) {
  return (
    <fieldset className="rounded-control border border-line p-3">
      <legend className="px-1 text-xs font-semibold uppercase tracking-wide text-secondary">
        {legend}
      </legend>
      {children}
    </fieldset>
  );
}

/** A set of mutually exclusive choices that switch the form below (not page navigation). */
export function SegmentedControl<T extends string>({
  label,
  value,
  onChange,
  options,
}: {
  label: string;
  value: T;
  onChange: (value: T) => void;
  options: { value: T; label: string }[];
}) {
  return (
    <div
      role="group"
      aria-label={label}
      className="grid gap-1 rounded-control bg-surface-muted p-1"
      style={{ gridTemplateColumns: `repeat(${options.length}, minmax(0, 1fr))` }}
    >
      {options.map((option) => {
        const current = option.value === value;
        return (
          <button
            key={option.value}
            type="button"
            aria-pressed={current}
            onClick={() => onChange(option.value)}
            className={`min-h-10 rounded-control px-2 text-sm font-medium transition-colors ${
              current ? "bg-action text-on-action" : "text-heading hover:bg-surface"
            }`}
          >
            {option.label}
          </button>
        );
      })}
    </div>
  );
}

export type FieldControlProps = {
  id: string;
  "aria-invalid": true | undefined;
  "aria-describedby": string | undefined;
};

export function FieldError({ id, children }: { id?: string; children: ReactNode }) {
  return (
    <p id={id} className="text-xs font-medium text-danger-text">
      {children}
    </p>
  );
}

/** Label, hint and error for one control. Spread the given props onto the control. */
export function FormField({
  label,
  hint,
  error,
  optional,
  children,
}: {
  label: string;
  hint?: ReactNode;
  error?: string;
  optional?: boolean;
  children: (props: FieldControlProps) => ReactNode;
}) {
  const id = useId();
  const describedBy = [hint ? `${id}-hint` : "", error ? `${id}-error` : ""].join(" ").trim();
  return (
    <div className="space-y-1">
      <label htmlFor={id} className="block text-sm font-medium text-primary">
        {label}
        {optional && <span className="font-normal text-secondary"> (optional)</span>}
      </label>
      {children({
        id,
        "aria-invalid": error ? true : undefined,
        "aria-describedby": describedBy || undefined,
      })}
      {hint && (
        <p id={`${id}-hint`} className="text-xs text-secondary">
          {hint}
        </p>
      )}
      {error && <FieldError id={`${id}-error`}>{error}</FieldError>}
    </div>
  );
}
