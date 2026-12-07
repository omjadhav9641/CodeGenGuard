import React from "react";
import { cn } from "@/lib/cn";

export function EmptyState({
  icon,
  title,
  description,
  action,
  className,
}: {
  icon: React.ReactNode;
  title: string;
  description: string;
  action?: React.ReactNode;
  className?: string;
}) {
  return (
    <div
      className={cn(
        "p-10 rounded-2xl border border-dashed border-[var(--border-strong)] bg-[var(--bg-surface)] text-center flex flex-col items-center justify-center gap-2.5",
        className
      )}
    >
      <div className="w-10 h-10 rounded-xl bg-[var(--bg-elevated)] border border-[var(--border-subtle)] flex items-center justify-center text-[var(--text-muted)]">
        {icon}
      </div>
      <h3 className="text-sm font-semibold text-[var(--text-primary)]">{title}</h3>
      <p className="text-xs text-[var(--text-secondary)] max-w-md">{description}</p>
      {action && <div className="pt-2">{action}</div>}
    </div>
  );
}
