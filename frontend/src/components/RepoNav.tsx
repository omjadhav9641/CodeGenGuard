"use client";

import React from "react";
import Link from "next/link";
import { ChevronRight } from "lucide-react";

type RepoTab = "overview" | "risk" | "graph" | "impact" | "quality" | "ml" | "assistant" | "codegen";

const LABELS: Record<RepoTab, string> = {
  overview: "Overview",
  risk: "Risk Analysis",
  graph: "Dependency Graph",
  impact: "Change Impact",
  quality: "Code Quality",
  ml: "ML Results",
  assistant: "AI Assistant",
  codegen: "Codegen & Validation",
};

export default function RepoNav({
  repoId,
  active,
}: {
  repoId: string;
  active: RepoTab;
}) {
  return (
    <div className="flex flex-wrap items-center justify-between gap-2 pb-3 border-b border-[var(--border-subtle)]">
      <div className="flex items-center gap-1.5 text-xs text-[var(--text-muted)]">
        <Link href="/" className="hover:text-[var(--text-primary)] transition-colors">
          Repositories
        </Link>
        <ChevronRight className="w-3.5 h-3.5" />
        <Link
          href={`/repos/${encodeURIComponent(repoId)}/overview`}
          className="font-mono text-[var(--text-secondary)] hover:text-[var(--accent-text)] transition-colors"
        >
          {repoId}
        </Link>
        <ChevronRight className="w-3.5 h-3.5" />
        <span className="font-semibold text-[var(--text-primary)]">{LABELS[active]}</span>
      </div>
    </div>
  );
}
