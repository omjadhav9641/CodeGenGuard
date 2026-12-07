import React from "react";
import { cn } from "@/lib/cn";
import { Tooltip } from "./Tooltip";

export function StatCard({
  label,
  value,
  subtext,
  icon,
  tooltip,
  tone = "default",
  className,
}: {
  label: string;
  value: string | number;
  subtext?: string;
  icon?: React.ReactNode;
  tooltip?: string;
  tone?: "default" | "accent" | "low" | "medium" | "high";
  className?: string;
}) {
  const toneValueClass =
    tone === "high"
      ? "text-[var(--risk-high)]"
      : tone === "medium"
      ? "text-[var(--risk-med)]"
      : tone === "low"
      ? "text-[var(--risk-low)]"
      : tone === "accent"
      ? "text-[var(--accent-text)]"
      : "text-[var(--text-primary)]";

  return (
    <div
      className={cn(
        "p-4 rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface)] shadow-[var(--shadow-card)] theme-transition",
        className
      )}
    >
      <div className="flex items-center justify-between gap-2">
        <div className="flex items-center gap-1.5 text-[11px] font-medium text-[var(--text-secondary)]">
          <span>{label}</span>
          {tooltip && <Tooltip content={tooltip} />}
        </div>
        {icon && <span className="text-[var(--text-muted)]">{icon}</span>}
      </div>
      <div className={cn("text-2xl font-bold font-mono tracking-tight mt-1.5", toneValueClass)}>
        {value}
      </div>
      {subtext && <div className="text-[11px] text-[var(--text-muted)] mt-1">{subtext}</div>}
    </div>
  );
}
