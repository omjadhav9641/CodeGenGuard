import React from "react";
import { cn } from "@/lib/cn";

export type BadgeVariant = "default" | "accent" | "low" | "medium" | "high" | "outline";

const BADGE_CLASSES: Record<BadgeVariant, string> = {
  default:
    "bg-[var(--bg-elevated)] text-[var(--text-secondary)] border-[var(--border-subtle)]",
  accent:
    "bg-[var(--accent-soft)] text-[var(--accent-text)] border-[var(--accent)]/30",
  low:
    "bg-[var(--risk-low-bg)] text-[var(--risk-low)] border-[var(--risk-low-border)]",
  medium:
    "bg-[var(--risk-med-bg)] text-[var(--risk-med)] border-[var(--risk-med-border)]",
  high:
    "bg-[var(--risk-high-bg)] text-[var(--risk-high)] border-[var(--risk-high-border)]",
  outline:
    "bg-transparent text-[var(--text-secondary)] border-[var(--border-strong)]",
};

export function riskToBadgeVariant(level?: string | null): BadgeVariant {
  const low = (level || "").toLowerCase();
  if (low === "high") return "high";
  if (low === "medium") return "medium";
  if (low === "low") return "low";
  return "default";
}

export function Badge({
  variant = "default",
  className,
  children,
  ...props
}: React.HTMLAttributes<HTMLSpanElement> & { variant?: BadgeVariant }) {
  return (
    <span
      className={cn(
        "inline-flex items-center gap-1 px-2 py-0.5 rounded-full text-[11px] font-semibold border whitespace-nowrap theme-transition",
        BADGE_CLASSES[variant],
        className
      )}
      {...props}
    >
      {children}
    </span>
  );
}
