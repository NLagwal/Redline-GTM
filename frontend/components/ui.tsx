import type {
  ButtonHTMLAttributes,
  ReactNode,
} from "react";
import type { ValidationIssue } from "@/lib/types";
import { cn } from "@/lib/utils";

export type BadgeTone =
  | "neutral"
  | "ink"
  | "outline"
  | "red"
  | "red-solid"
  | "amber"
  | "green"
  | "green-solid"
  | "on-ink"
  | "red-on-ink"
  | "amber-on-ink"
  | "green-on-ink";

const badgeStyles: Record<BadgeTone, string> = {
  neutral: "border-ink/20 bg-paper-100 text-ink-700",
  ink: "border-ink bg-ink text-paper-50",
  outline: "border-ink/35 bg-transparent text-ink-700",
  red: "border-redline/35 bg-redline-wash text-redline-dark",
  "red-solid": "border-redline-dark bg-redline text-paper-50",
  amber: "border-ochre/35 bg-ochre-light text-ochre-dark",
  green: "border-moss/30 bg-moss-light text-moss-dark",
  "green-solid": "border-moss-dark bg-moss text-paper-50",
  "on-ink": "border-paper/30 bg-paper/10 text-paper-100",
  "red-on-ink": "border-redline-light/40 bg-redline/30 text-redline-light",
  "amber-on-ink": "border-ochre-light/40 bg-ochre/30 text-ochre-light",
  "green-on-ink": "border-moss-light/40 bg-moss/40 text-moss-light",
};

export function Badge({
  tone = "neutral",
  className,
  children,
}: {
  tone?: BadgeTone;
  className?: string;
  children: ReactNode;
}) {
  return (
    <span
      className={cn(
        "inline-flex items-center gap-1 rounded-sm border px-1.5 py-0.5 font-mono text-[10px] font-semibold uppercase leading-4 tracking-[0.12em]",
        badgeStyles[tone],
        className,
      )}
    >
      {children}
    </span>
  );
}

export type ButtonVariant =
  | "primary"
  | "ink"
  | "secondary"
  | "ghost"
  | "on-ink"
  | "on-ink-solid"
  | "keep"
  | "reject";

export type ButtonSize = "sm" | "md" | "lg";

const variantStyles: Record<ButtonVariant, string> = {
  primary:
    "border-redline-dark bg-redline text-paper-50 shadow-stamp hover:bg-redline-dark focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-redline focus-visible:ring-offset-2 focus-visible:ring-offset-paper active:shadow-none disabled:hover:bg-redline",
  ink: "border-ink bg-ink text-paper-50 shadow-stamp hover:bg-ink-800 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ink focus-visible:ring-offset-2 focus-visible:ring-offset-paper active:shadow-none disabled:hover:bg-ink",
  secondary:
    "border-ink/40 bg-paper-50 text-ink hover:bg-paper-200 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ink focus-visible:ring-offset-2 focus-visible:ring-offset-paper",
  ghost:
    "border-transparent bg-transparent text-ink-700 hover:bg-ink/5 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ink focus-visible:ring-offset-2 focus-visible:ring-offset-paper",
  "on-ink":
    "border-paper/35 bg-transparent text-paper-50 hover:bg-paper/10 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-redline-light focus-visible:ring-offset-2 focus-visible:ring-offset-ink active:translate-x-[1px] active:translate-y-[1px]",
  "on-ink-solid":
    "border-paper bg-paper-50 text-ink shadow-[3px_3px_0_0_#7f1a15] hover:bg-paper-100 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-redline-light focus-visible:ring-offset-2 focus-visible:ring-offset-ink active:shadow-none active:translate-x-[1px] active:translate-y-[1px] disabled:hover:bg-paper-50",
  keep: "border-moss-light bg-moss text-paper-50 shadow-[2px_2px_0_0_#1f4030] hover:bg-moss-dark focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-moss-light focus-visible:ring-offset-2 focus-visible:ring-offset-ink active:shadow-none disabled:hover:bg-moss",
  reject:
    "border-redline-light bg-redline text-paper-50 shadow-[2px_2px_0_0_#7f1a15] hover:bg-redline-dark focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-redline-light focus-visible:ring-offset-2 focus-visible:ring-offset-ink active:shadow-none disabled:hover:bg-redline",
};

const sizeStyles: Record<ButtonSize, string> = {
  sm: "px-2.5 py-1 text-xs",
  md: "px-3.5 py-2 text-sm",
  lg: "px-5 py-2.5 text-sm sm:text-base",
};

export interface ButtonProps extends ButtonHTMLAttributes<HTMLButtonElement> {
  variant?: ButtonVariant;
  size?: ButtonSize;
}

export function Button({
  variant = "secondary",
  size = "md",
  type = "button",
  className,
  children,
  ...rest
}: ButtonProps) {
  return (
    <button
      type={type}
      className={cn(
        "inline-flex items-center justify-center gap-2 rounded-sm border font-semibold tracking-[0.01em] transition-[transform,background-color,box-shadow] duration-100 focus-visible:outline-none disabled:cursor-not-allowed disabled:opacity-45 disabled:shadow-none",
        variantStyles[variant],
        sizeStyles[size],
        className,
      )}
      {...rest}
    >
      {children}
    </button>
  );
}

export function Spinner({
  className,
  label,
}: {
  className?: string;
  label?: string;
}) {
  return (
    <svg
      className={cn("h-4 w-4 animate-spin", className)}
      viewBox="0 0 24 24"
      fill="none"
      role={label ? "status" : undefined}
      aria-label={label}
      aria-hidden={label ? undefined : true}
    >
      <circle
        cx="12"
        cy="12"
        r="9"
        stroke="currentColor"
        strokeWidth="3"
        className="opacity-25"
      />
      <path
        d="M21 12a9 9 0 0 0-9-9"
        stroke="currentColor"
        strokeWidth="3"
        strokeLinecap="round"
      />
    </svg>
  );
}

export function ErrorBanner({
  message,
  onDismiss,
  tone = "light",
  className,
}: {
  message: string | null | undefined;
  onDismiss?: () => void;
  tone?: "light" | "dark";
  className?: string;
}) {
  if (!message) return null;
  return (
    <div
      role="alert"
      className={cn(
        "flex items-start gap-3 rounded-sm border-l-4 px-3 py-2.5 text-sm",
        tone === "light"
          ? "border-redline bg-redline-wash text-redline-dark"
          : "border-redline-light bg-redline/20 text-paper-50",
        className,
      )}
    >
      <span
        aria-hidden="true"
        className={cn(
          "mt-0.5 inline-flex h-4 w-4 flex-none items-center justify-center rounded-full font-mono text-[10px] font-bold",
          tone === "light"
            ? "bg-redline text-paper-50"
            : "bg-redline-light text-ink",
        )}
      >
        !
      </span>
      <p className="min-w-0 flex-1 break-words leading-snug">{message}</p>
      {onDismiss ? (
        <button
          type="button"
          onClick={onDismiss}
          aria-label="Dismiss error"
          className={cn(
            "flex-none rounded-sm px-1.5 font-mono text-base leading-none",
            tone === "light"
              ? "text-redline-dark hover:bg-redline/10"
              : "text-paper-50 hover:bg-paper/10",
          )}
        >
          ×
        </button>
      ) : null}
    </div>
  );
}

export function ScoreBar({
  value,
  label,
  tone = "ink",
  className,
}: {
  /** Percentage in [0, 100]. */
  value: number;
  label: string;
  tone?: "ink" | "red" | "green" | "amber";
  className?: string;
}) {
  const width = Math.min(100, Math.max(0, value));
  const fill: Record<NonNullable<typeof tone>, string> = {
    ink: "bg-ink",
    red: "bg-redline",
    green: "bg-moss",
    amber: "bg-ochre",
  };
  return (
    <div
      role="progressbar"
      aria-label={label}
      aria-valuemin={0}
      aria-valuemax={100}
      aria-valuenow={Math.round(width)}
      className={cn(
        "h-2 w-full overflow-hidden rounded-sm border border-ink/15 bg-paper-200",
        className,
      )}
    >
      <div
        className={cn("h-full transition-[width] duration-300", fill[tone])}
        style={{ width: `${width}%` }}
      />
    </div>
  );
}

const severityTone: Record<ValidationIssue["severity"], BadgeTone> = {
  error: "red-solid",
  warning: "amber",
  info: "neutral",
};

export function ValidationIssueList({
  issues,
  className,
}: {
  issues: ValidationIssue[];
  className?: string;
}) {
  if (issues.length === 0) return null;
  return (
    <ul className={cn("space-y-2", className)}>
      {issues.map((issue, index) => (
        <li
          key={`${issue.code}-${issue.entity_id ?? "none"}-${index}`}
          className="rounded-sm border border-ink/15 border-l-4 border-l-ochre bg-paper-50 px-3 py-2 text-sm"
        >
          <div className="flex flex-wrap items-center gap-2">
            <Badge tone={severityTone[issue.severity] ?? "neutral"}>
              {issue.severity}
            </Badge>
            <code className="font-mono text-[11px] text-ink-600">
              {issue.code}
            </code>
            {issue.entity_type ? (
              <span className="font-mono text-[11px] text-ink-500">
                {issue.entity_type}
                {issue.entity_id ? `:${issue.entity_id}` : ""}
              </span>
            ) : null}
          </div>
          <p className="mt-1.5 break-words text-ink-800">{issue.message}</p>
        </li>
      ))}
    </ul>
  );
}
