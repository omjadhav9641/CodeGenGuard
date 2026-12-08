"use client";

import React, { useEffect, useMemo, useRef, useState } from "react";
import { useRouter } from "next/navigation";
import { AnimatePresence, motion, useReducedMotion } from "framer-motion";
import {
  BarChart3,
  Bot,
  BrainCircuit,
  FileCode,
  FileWarning,
  FolderGit2,
  Home,
  Layers,
  Search,
  Settings,
  ShieldAlert,
  Sparkles,
  Zap,
} from "lucide-react";
import { FileRisk, getRepoFiles, RepoMeta } from "@/lib/api";
import { cn } from "@/lib/cn";

interface PaletteItem {
  id: string;
  group: "Pages" | "Repositories" | "Files";
  label: string;
  subtitle?: string;
  href: string;
  icon: React.ReactNode;
}

export default function CommandPalette({
  open,
  onClose,
  activeRepo,
  repos,
  codegenEnabled = false,
}: {
  open: boolean;
  onClose: () => void;
  activeRepo: string | null;
  repos: RepoMeta[];
  codegenEnabled?: boolean;
}) {
  const router = useRouter();
  const reduced = useReducedMotion();
  const inputRef = useRef<HTMLInputElement>(null);

  const [query, setQuery] = useState("");
  const [selectedIdx, setSelectedIdx] = useState(0);
  const [repoFiles, setRepoFiles] = useState<FileRisk[]>([]);
  const [loadedRepo, setLoadedRepo] = useState<string | null>(null);

  useEffect(() => {
    if (!open) return;
    setTimeout(() => inputRef.current?.focus(), 20);
  }, [open]);

  useEffect(() => {
    if (!open || !activeRepo || loadedRepo === activeRepo) return;
    let cancelled = false;
    getRepoFiles(activeRepo)
      .then((files) => {
        if (!cancelled) {
          setRepoFiles(files);
          setLoadedRepo(activeRepo);
        }
      })
      .catch(() => {
        if (!cancelled) {
          setRepoFiles([]);
        }
      });
    return () => {
      cancelled = true;
    };
  }, [open, activeRepo, loadedRepo]);

  const items = useMemo<PaletteItem[]>(() => {
    const list: PaletteItem[] = [
      {
        id: "page-home",
        group: "Pages",
        label: "Home / Analyze Repository",
        href: "/",
        icon: <Home className="w-4 h-4" />,
      },
      {
        id: "page-settings",
        group: "Pages",
        label: "Settings",
        subtitle: "Theme, API URL, LLM status",
        href: "/settings",
        icon: <Settings className="w-4 h-4" />,
      },
    ];

    if (activeRepo) {
      const enc = encodeURIComponent(activeRepo);
      list.push(
        {
          id: "page-overview",
          group: "Pages",
          label: `Overview — ${activeRepo}`,
          href: `/repos/${enc}/overview`,
          icon: <BarChart3 className="w-4 h-4" />,
        },
        {
          id: "page-risk",
          group: "Pages",
          label: `Risk Analysis — ${activeRepo}`,
          href: `/repos/${enc}`,
          icon: <ShieldAlert className="w-4 h-4" />,
        },
        {
          id: "page-quality",
          group: "Pages",
          label: `Code Quality — ${activeRepo}`,
          href: `/repos/${enc}/quality`,
          icon: <FileWarning className="w-4 h-4" />,
        },
        {
          id: "page-graph",
          group: "Pages",
          label: `Dependency Graph — ${activeRepo}`,
          href: `/repos/${enc}/graph`,
          icon: <Layers className="w-4 h-4" />,
        },
        {
          id: "page-impact",
          group: "Pages",
          label: `Change Impact — ${activeRepo}`,
          href: `/repos/${enc}/impact`,
          icon: <Zap className="w-4 h-4" />,
        },
        {
          id: "page-ml",
          group: "Pages",
          label: `ML Results — ${activeRepo}`,
          href: `/repos/${enc}/ml`,
          icon: <BrainCircuit className="w-4 h-4" />,
        },
        {
          id: "page-assistant",
          group: "Pages",
          label: `AI Assistant — ${activeRepo}`,
          href: `/repos/${enc}/assistant`,
          icon: <Bot className="w-4 h-4" />,
        }
      );
      if (codegenEnabled) {
        list.push({
          id: "page-codegen",
          group: "Pages",
          label: `Codegen & Validation — ${activeRepo}`,
          href: `/repos/${enc}/codegen`,
          icon: <Sparkles className="w-4 h-4" />,
        });
      }
    }

    for (const r of repos.filter((x) => x.status === "done")) {
      list.push({
        id: `repo-${r.id}`,
        group: "Repositories",
        label: r.id,
        subtitle: `${r.file_count} files · ${r.high_risk_count} high risk`,
        href: `/repos/${encodeURIComponent(r.id)}/overview`,
        icon: <FolderGit2 className="w-4 h-4" />,
      });
    }

    if (activeRepo && repoFiles.length > 0) {
      const enc = encodeURIComponent(activeRepo);
      for (const f of repoFiles.slice(0, 120)) {
        list.push({
          id: `file-${f.file}`,
          group: "Files",
          label: f.file,
          subtitle: `Risk ${f.risk_score.toFixed(3)} (${f.risk_category}) · CC ${f.cc_max}`,
          href: `/repos/${enc}/impact?file=${encodeURIComponent(f.file)}`,
          icon: <FileCode className="w-4 h-4" />,
        });
      }
    }

    return list;
  }, [activeRepo, repos, repoFiles, codegenEnabled]);

  const filtered = useMemo(() => {
    const q = query.trim().toLowerCase();
    if (!q) return items.slice(0, 14);
    return items
      .filter(
        (item) =>
          item.label.toLowerCase().includes(q) ||
          (item.subtitle || "").toLowerCase().includes(q) ||
          item.group.toLowerCase().includes(q)
      )
      .slice(0, 18);
  }, [items, query]);

  const handleClose = () => {
    setQuery("");
    setSelectedIdx(0);
    onClose();
  };

  useEffect(() => {
    if (!open) return;
    const onKeyDown = (e: KeyboardEvent) => {
      if (e.key === "Escape") {
        e.preventDefault();
        handleClose();
      } else if (e.key === "ArrowDown") {
        e.preventDefault();
        setSelectedIdx((i) => Math.min(Math.max(filtered.length - 1, 0), i + 1));
      } else if (e.key === "ArrowUp") {
        e.preventDefault();
        setSelectedIdx((i) => Math.max(0, i - 1));
      } else if (e.key === "Enter" && filtered[selectedIdx]) {
        e.preventDefault();
        const target = filtered[selectedIdx].href;
        handleClose();
        router.push(target);
      }
    };
    window.addEventListener("keydown", onKeyDown);
    return () => window.removeEventListener("keydown", onKeyDown);
  });

  return (
    <AnimatePresence>
      {open && (
        <div
          className="fixed inset-0 z-50 flex items-start justify-center pt-20 px-4"
          role="dialog"
          aria-modal="true"
          aria-label="Command palette"
        >
          <motion.div
            initial={{ opacity: 0 }}
            animate={{ opacity: 1 }}
            exit={{ opacity: 0 }}
            transition={{ duration: reduced ? 0 : 0.14 }}
            onClick={handleClose}
            className="fixed inset-0 bg-[var(--backdrop)] backdrop-blur-[2px]"
          />
          <motion.div
            initial={reduced ? { opacity: 1 } : { opacity: 0, y: -8, scale: 0.98 }}
            animate={{ opacity: 1, y: 0, scale: 1 }}
            exit={reduced ? { opacity: 0 } : { opacity: 0, y: -8, scale: 0.98 }}
            transition={{ duration: reduced ? 0 : 0.15 }}
            className="relative z-10 w-full max-w-xl rounded-2xl border border-[var(--border-subtle)] bg-[var(--bg-surface)] shadow-2xl overflow-hidden"
          >
            <div className="flex items-center gap-2.5 px-4 py-3 border-b border-[var(--border-subtle)]">
              <Search className="w-4 h-4 text-[var(--text-muted)] shrink-0" />
              <input
                ref={inputRef}
                type="text"
                value={query}
                onChange={(e) => {
                  setQuery(e.target.value);
                  setSelectedIdx(0);
                }}
                placeholder="Jump to a page, repository, or file..."
                className="flex-1 bg-transparent text-sm text-[var(--text-primary)] placeholder:text-[var(--text-muted)] focus:outline-none"
              />
              <kbd className="px-1.5 py-0.5 text-[10px] font-mono rounded border border-[var(--border-subtle)] bg-[var(--bg-elevated)] text-[var(--text-muted)]">
                ESC
              </kbd>
            </div>

            <div className="max-h-80 overflow-y-auto p-2 space-y-1">
              {filtered.length === 0 ? (
                <div className="py-8 text-center text-xs text-[var(--text-muted)]">
                  No matching pages, repositories, or files.
                </div>
              ) : (
                filtered.map((item, idx) => {
                  const active = idx === selectedIdx;
                  return (
                    <button
                      key={item.id}
                      type="button"
                      onMouseEnter={() => setSelectedIdx(idx)}
                      onClick={() => {
                        handleClose();
                        router.push(item.href);
                      }}
                      className={cn(
                        "w-full text-left px-3 py-2 rounded-lg flex items-center justify-between gap-3 text-xs transition-colors cursor-pointer",
                        active
                          ? "bg-[var(--accent-soft)] text-[var(--accent-text)]"
                          : "text-[var(--text-primary)] hover:bg-[var(--bg-elevated)]"
                      )}
                    >
                      <div className="flex items-center gap-2.5 min-w-0">
                        <span className="text-[var(--text-muted)] shrink-0">{item.icon}</span>
                        <div className="min-w-0">
                          <div className="font-medium truncate font-mono">{item.label}</div>
                          {item.subtitle && (
                            <div className="text-[11px] text-[var(--text-muted)] truncate">
                              {item.subtitle}
                            </div>
                          )}
                        </div>
                      </div>
                      <span className="text-[10px] font-medium px-1.5 py-0.5 rounded bg-[var(--bg-elevated)] text-[var(--text-muted)] shrink-0">
                        {item.group}
                      </span>
                    </button>
                  );
                })
              )}
            </div>
          </motion.div>
        </div>
      )}
    </AnimatePresence>
  );
}
