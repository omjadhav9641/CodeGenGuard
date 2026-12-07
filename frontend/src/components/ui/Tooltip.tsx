"use client";

import React, { useState } from "react";
import { HelpCircle } from "lucide-react";
import { cn } from "@/lib/cn";

export function Tooltip({
  content,
  children,
  className,
}: {
  content: string;
  children?: React.ReactNode;
  className?: string;
}) {
  const [open, setOpen] = useState(false);

  return (
    <span
      className={cn("relative inline-flex items-center", className)}
      onMouseEnter={() => setOpen(true)}
      onMouseLeave={() => setOpen(false)}
      onFocus={() => setOpen(true)}
      onBlur={() => setOpen(false)}
    >
      {children || (
        <button
          type="button"
          aria-label={content}
          className="inline-flex items-center justify-center text-[var(--text-muted)] hover:text-[var(--text-primary)] rounded-full focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-[var(--accent)]"
        >
          <HelpCircle className="w-3.5 h-3.5" />
        </button>
      )}
      {open && (
        <span
          role="tooltip"
          className="absolute bottom-full left-1/2 -translate-x-1/2 mb-2 z-50 w-60 p-2.5 rounded-lg bg-[var(--bg-surface)] border border-[var(--border-strong)] shadow-xl text-[11px] leading-relaxed text-[var(--text-primary)] font-normal pointer-events-none"
        >
          {content}
        </span>
      )}
    </span>
  );
}
