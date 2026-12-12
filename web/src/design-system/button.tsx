import type { ButtonHTMLAttributes } from "react";

const VARIANTS = {
  primary: "bg-action text-on-action hover:bg-action-hover",
  /** Only for the one action a screen most wants noticed. */
  accent: "bg-accent text-on-accent hover:bg-accent-hover",
  secondary: "on-surface border border-line bg-surface text-heading hover:bg-surface-muted",
  danger: "bg-danger text-on-danger hover:bg-danger-hover",
  /** A quiet destructive action, for table rows. */
  subtle: "text-danger-text hover:bg-danger-tint hover:text-danger",
};

export type ButtonVariant = keyof typeof VARIANTS;

/** The button look, for links that act as buttons. */
export const buttonClass = (variant: ButtonVariant = "secondary") =>
  `inline-flex min-h-10 items-center justify-center rounded-control px-4 py-2 text-sm font-medium transition-colors disabled:cursor-not-allowed disabled:opacity-50 ${VARIANTS[variant]}`;

/** A text link inside content. */
export const linkClass = "font-medium text-link underline-offset-2 hover:underline";

export function Button({
  variant,
  className = "",
  type = "button",
  ...props
}: ButtonHTMLAttributes<HTMLButtonElement> & { variant?: ButtonVariant | "unstyled" }) {
  const styles = variant === "unstyled" ? className : `${buttonClass(variant)} ${className}`;
  return <button type={type} className={styles} {...props} />;
}

/** An in-text action that looks like a link but changes the screen, not the page. */
export function LinkButton({ className = "", ...props }: ButtonHTMLAttributes<HTMLButtonElement>) {
  return <button type="button" className={`${linkClass} ${className}`} {...props} />;
}
