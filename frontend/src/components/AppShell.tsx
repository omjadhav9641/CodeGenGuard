"use client";

import React, { useCallback, useEffect, useMemo, useState } from "react";
import Link from "next/link";
import { usePathname, useRouter } from "next/navigation";
import { AnimatePresence, motion, useReducedMotion } from "framer-motion";
import {
  AlertCircle,
  BarChart3,
  Bot,
  BrainCircuit,
  ChevronDown,
  FileWarning,
  Home,
  Layers,
  Menu,
  PanelLeftClose,
  PanelLeftOpen,
  Plus,
  Printer,
  RefreshCw,
  Search,
  Settings,
  ShieldAlert,
  Sparkles,
  X,
  Zap,
} from "lucide-react";
import { checkHealth, getApiBaseUrl, getCodegenStatus, getRepos, RepoMeta } from "@/lib/api";
import { cn } from "@/lib/cn";
import { Button, useToast } from "@/components/ui";
import ThemeToggle from "./ThemeToggle";
import CommandPalette from "./CommandPalette";
import AnalyzeModal from "./AnalyzeModal";

interface SidebarProps {
  isMobile?: boolean;
  collapsed: boolean;
  onToggleCollapse: () => void;
  onCloseMobile: () => void;
  activeRepo: string | null;
  repoNavItems: { key: string; label: string; href: string; icon: React.ComponentType<{ className?: string }> }[];
  isNavItemActive: (href: string, key: string) => boolean;
}

function SidebarContent({
  isMobile = false,
  collapsed,
  onToggleCollapse,
  onCloseMobile,
  activeRepo,
  repoNavItems,
  isNavItemActive,
}: SidebarProps) {
  const compact = collapsed && !isMobile;
  return (
    <div className="flex flex-col h-full justify-between py-3 px-2.5">
      <div className="space-y-4">
        {/* Brand Row */}
        <div className={cn("flex items-center px-1.5 h-10", compact ? "justify-center" : "justify-between")}>
          <Link
            href="/"
            onClick={() => isMobile && onCloseMobile()}
            className="flex items-center gap-2.5 min-w-0 group focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-[var(--accent)] rounded-lg"
          >
            <div className="w-8 h-8 rounded-lg bg-[var(--accent-soft)] border border-[var(--accent)]/30 flex items-center justify-center text-[var(--accent-text)] shrink-0">
              <ShieldAlert className="w-4 h-4" />
            </div>
            {!compact && (
              <div className="min-w-0">
                <div className="text-sm font-bold tracking-tight text-[var(--text-primary)] truncate">
                  CodeGen<span className="text-[var(--accent)]">Guard</span>
                </div>
                <div className="text-[10px] text-[var(--text-muted)] font-mono truncate -mt-0.5">
                  Risk & Impact
                </div>
              </div>
            )}
          </Link>

          {isMobile ? (
            <button
              type="button"
              onClick={onCloseMobile}
              aria-label="Close navigation menu"
              className="p-1.5 rounded-lg text-[var(--text-muted)] hover:text-[var(--text-primary)] hover:bg-[var(--bg-elevated)]"
            >
              <X className="w-4 h-4" />
            </button>
          ) : !compact ? (
            <button
              type="button"
              onClick={onToggleCollapse}
              aria-label="Collapse sidebar"
              title="Collapse sidebar"
              className="p-1.5 rounded-lg text-[var(--text-muted)] hover:text-[var(--text-primary)] hover:bg-[var(--bg-elevated)] transition-colors"
            >
              <PanelLeftClose className="w-4 h-4" />
            </button>
          ) : null}
        </div>

        {compact && (
          <div className="flex justify-center">
            <button
              type="button"
              onClick={onToggleCollapse}
              aria-label="Expand sidebar"
              title="Expand sidebar"
              className="p-1.5 rounded-lg text-[var(--text-muted)] hover:text-[var(--text-primary)] hover:bg-[var(--bg-elevated)] transition-colors"
            >
              <PanelLeftOpen className="w-4 h-4" />
            </button>
          </div>
        )}

        {/* Home Link */}
        <nav aria-label="Primary navigation" className="space-y-1">
          <Link
            href="/"
            onClick={() => isMobile && onCloseMobile()}
            title={compact ? "Home / Analyze" : undefined}
            className={cn(
              "flex items-center gap-2.5 px-2.5 py-2 rounded-lg text-xs font-medium theme-transition",
              "focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-[var(--accent)]",
              compact && "justify-center px-0",
              isNavItemActive("/", "home")
                ? "bg-[var(--accent-soft)] text-[var(--accent-text)] font-semibold"
                : "text-[var(--text-secondary)] hover:text-[var(--text-primary)] hover:bg-[var(--bg-elevated)]"
            )}
          >
            <Home className="w-4 h-4 shrink-0" />
            {!compact && <span>Home / Analyze</span>}
          </Link>
        </nav>

        {/* Active Repository Section */}
        {activeRepo && (
          <div className="space-y-1 pt-2 border-t border-[var(--border-subtle)]">
            {!compact && (
              <div className="px-2.5 pb-1 text-[10px] font-semibold uppercase tracking-wider text-[var(--text-muted)] truncate">
                {activeRepo}
              </div>
            )}
            <nav aria-label="Repository modules" className="space-y-0.5">
              {repoNavItems.map(({ key, label, href, icon: Icon }) => {
                const active = isNavItemActive(href, key);
                return (
                  <Link
                    key={key}
                    href={href}
                    onClick={() => isMobile && onCloseMobile()}
                    title={compact ? label : undefined}
                    className={cn(
                      "flex items-center gap-2.5 px-2.5 py-2 rounded-lg text-xs font-medium theme-transition",
                      "focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-[var(--accent)]",
                      compact && "justify-center px-0",
                      active
                        ? "bg-[var(--accent-soft)] text-[var(--accent-text)] font-semibold"
                        : "text-[var(--text-secondary)] hover:text-[var(--text-primary)] hover:bg-[var(--bg-elevated)]"
                    )}
                  >
                    <Icon className="w-4 h-4 shrink-0" />
                    {!compact && <span className="truncate">{label}</span>}
                  </Link>
                );
              })}
            </nav>
          </div>
        )}
      </div>

      {/* Bottom Settings */}
      <div className="pt-2 pb-10 border-t border-[var(--border-subtle)] space-y-1">
        <Link
          href="/settings"
          onClick={() => isMobile && onCloseMobile()}
          title={compact ? "Settings" : undefined}
          className={cn(
            "flex items-center gap-2.5 px-2.5 py-2 rounded-lg text-xs font-medium theme-transition",
            "focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-[var(--accent)]",
            compact && "justify-center px-0",
            isNavItemActive("/settings", "settings")
              ? "bg-[var(--accent-soft)] text-[var(--accent-text)] font-semibold"
              : "text-[var(--text-secondary)] hover:text-[var(--text-primary)] hover:bg-[var(--bg-elevated)]"
          )}
        >
          <Settings className="w-4 h-4 shrink-0" />
          {!compact && <span>Settings</span>}
        </Link>
      </div>
    </div>
  );
}

export default function AppShell({ children }: { children: React.ReactNode }) {
  const pathname = usePathname() || "/";
  const router = useRouter();
  const reduced = useReducedMotion();
  const { toast } = useToast();

  const [collapsed, setCollapsed] = useState(false);
  const [mobileOpen, setMobileOpen] = useState(false);
  const [paletteOpen, setPaletteOpen] = useState(false);
  const [analyzeOpen, setAnalyzeOpen] = useState(false);

  const [repos, setRepos] = useState<RepoMeta[]>([]);
  const [backendOnline, setBackendOnline] = useState<boolean | null>(null);
  const [codegenEnabled, setCodegenEnabled] = useState<boolean>(false);
  const [apiUrl, setApiUrl] = useState<string>("http://localhost:8001");

  // Extract repoId from /repos/<id>/... if present
  const routeRepoId = useMemo(() => {
    const m = pathname.match(/^\/repos\/([^/]+)/);
    return m ? decodeURIComponent(m[1]) : null;
  }, [pathname]);

  const doneRepos = useMemo(() => repos.filter((r) => r.status === "done"), [repos]);
  const activeRepo = routeRepoId || doneRepos[0]?.id || repos[0]?.id || null;

  const refreshBackendState = useCallback(async () => {
    setBackendOnline(null);
    try {
      await checkHealth();
      setBackendOnline(true);
      setApiUrl(getApiBaseUrl());
      const [list, cg] = await Promise.all([
        getRepos(),
        getCodegenStatus().catch(() => null),
      ]);
      setRepos(list);
      setCodegenEnabled(Boolean(cg?.enabled));
    } catch {
      setBackendOnline(false);
      setCodegenEnabled(false);
      setApiUrl(getApiBaseUrl());
    }
  }, []);

  useEffect(() => {
    let cancelled = false;
    (async () => {
      try {
        await checkHealth();
        if (cancelled) return;
        setBackendOnline(true);
        setApiUrl(getApiBaseUrl());
        const [list, cg] = await Promise.all([
          getRepos(),
          getCodegenStatus().catch(() => null),
        ]);
        if (!cancelled) {
          setRepos(list);
          setCodegenEnabled(Boolean(cg?.enabled));
        }
      } catch {
        if (!cancelled) {
          setBackendOnline(false);
          setCodegenEnabled(false);
          setApiUrl(getApiBaseUrl());
        }
      }
    })();
    return () => {
      cancelled = true;
    };
  }, []);

  // Global Cmd/Ctrl+K shortcut for Command Palette
  useEffect(() => {
    const onKeyDown = (e: KeyboardEvent) => {
      if ((e.metaKey || e.ctrlKey) && e.key.toLowerCase() === "k") {
        e.preventDefault();
        setPaletteOpen((prev) => !prev);
      } else if (e.key === "Escape" && mobileOpen) {
        setMobileOpen(false);
      }
    };
    window.addEventListener("keydown", onKeyDown);
    return () => window.removeEventListener("keydown", onKeyDown);
  }, [mobileOpen]);

  const handleRepoSwitch = (nextRepoId: string) => {
    if (!nextRepoId) return;
    const enc = encodeURIComponent(nextRepoId);
    // Preserve sub-route when switching repositories
    if (pathname.endsWith("/overview")) router.push(`/repos/${enc}/overview`);
    else if (pathname.endsWith("/quality")) router.push(`/repos/${enc}/quality`);
    else if (pathname.endsWith("/graph")) router.push(`/repos/${enc}/graph`);
    else if (pathname.endsWith("/impact")) router.push(`/repos/${enc}/impact`);
    else if (pathname.endsWith("/ml")) router.push(`/repos/${enc}/ml`);
    else if (pathname.endsWith("/assistant")) router.push(`/repos/${enc}/assistant`);
    else if (pathname.endsWith("/codegen")) router.push(`/repos/${enc}/codegen`);
    else if (pathname.startsWith("/repos/")) router.push(`/repos/${enc}`);
    else router.push(`/repos/${enc}/overview`);
  };

  const handleExportReport = () => {
    toast({
      type: "info",
      title: "Preparing printable report",
      description: "Use your browser's Save as PDF option to export this view.",
    });
    setTimeout(() => window.print(), 120);
  };

  const repoNavItems = useMemo(() => {
    if (!activeRepo) return [];
    const enc = encodeURIComponent(activeRepo);
    const items = [
      { key: "overview", label: "Overview", href: `/repos/${enc}/overview`, icon: BarChart3 },
      { key: "risk", label: "Risk Analysis", href: `/repos/${enc}`, icon: ShieldAlert },
      { key: "quality", label: "Code Quality", href: `/repos/${enc}/quality`, icon: FileWarning },
      { key: "graph", label: "Dependency Graph", href: `/repos/${enc}/graph`, icon: Layers },
      { key: "impact", label: "Change Impact", href: `/repos/${enc}/impact`, icon: Zap },
      { key: "ml", label: "ML Results", href: `/repos/${enc}/ml`, icon: BrainCircuit },
      { key: "assistant", label: "AI Assistant", href: `/repos/${enc}/assistant`, icon: Bot },
    ];
    if (codegenEnabled) {
      items.push({
        key: "codegen",
        label: "Codegen & Validation",
        href: `/repos/${enc}/codegen`,
        icon: Sparkles,
      });
    }
    return items;
  }, [activeRepo, codegenEnabled]);

  const isNavItemActive = (href: string, key: string) => {
    if (key === "home") return pathname === "/";
    if (key === "settings") return pathname === "/settings";
    if (key === "risk" && activeRepo) {
      const base = `/repos/${encodeURIComponent(activeRepo)}`;
      return pathname === base || pathname === `/repos/${activeRepo}`;
    }
    return pathname === href || pathname === decodeURIComponent(href);
  };

  return (
    <div className="min-h-screen flex bg-[var(--bg-canvas)] text-[var(--text-primary)] theme-transition">
      {/* Desktop Sidebar */}
      <aside
        className={cn(
          "hidden lg:block shrink-0 border-r border-[var(--border-subtle)] bg-[var(--bg-surface)] sticky top-0 h-screen theme-transition",
          collapsed ? "w-[68px]" : "w-60"
        )}
      >
        <SidebarContent
          collapsed={collapsed}
          onToggleCollapse={() => setCollapsed((c) => !c)}
          onCloseMobile={() => setMobileOpen(false)}
          activeRepo={activeRepo}
          repoNavItems={repoNavItems}
          isNavItemActive={isNavItemActive}
        />
      </aside>

      {/* Mobile Drawer Sidebar */}
      <AnimatePresence>
        {mobileOpen && (
          <div className="fixed inset-0 z-50 lg:hidden flex">
            <motion.div
              initial={{ opacity: 0 }}
              animate={{ opacity: 1 }}
              exit={{ opacity: 0 }}
              transition={{ duration: reduced ? 0 : 0.15 }}
              onClick={() => setMobileOpen(false)}
              className="fixed inset-0 bg-[var(--backdrop)] backdrop-blur-[2px]"
            />
            <motion.aside
              initial={reduced ? { opacity: 1 } : { x: "-100%" }}
              animate={{ x: 0 }}
              exit={reduced ? { opacity: 0 } : { x: "-100%" }}
              transition={{ duration: reduced ? 0 : 0.2, ease: "easeOut" }}
              className="relative z-10 w-64 h-full bg-[var(--bg-surface)] border-r border-[var(--border-subtle)] shadow-2xl"
            >
              <SidebarContent
                isMobile
                collapsed={false}
                onToggleCollapse={() => undefined}
                onCloseMobile={() => setMobileOpen(false)}
                activeRepo={activeRepo}
                repoNavItems={repoNavItems}
                isNavItemActive={isNavItemActive}
              />
            </motion.aside>
          </div>
        )}
      </AnimatePresence>

      {/* Right Main Column */}
      <div className="flex-1 min-w-0 flex flex-col">
        {/* Top Bar */}
        <header className="sticky top-0 z-30 border-b border-[var(--border-subtle)] bg-[var(--bg-surface)]/90 backdrop-blur theme-transition">
          <div className="h-14 px-3 sm:px-6 flex items-center justify-between gap-2 sm:gap-3">
            {/* Left controls: mobile menu + repo switcher + command palette */}
            <div className="flex items-center gap-1.5 sm:gap-2.5 min-w-0 flex-1">
              <button
                type="button"
                onClick={() => setMobileOpen(true)}
                aria-label="Open navigation menu"
                className="lg:hidden p-2 rounded-lg text-[var(--text-secondary)] hover:text-[var(--text-primary)] hover:bg-[var(--bg-elevated)] shrink-0"
              >
                <Menu className="w-4 h-4" />
              </button>

              {/* Repo Switcher */}
              <div className="relative flex items-center min-w-0 flex-1 sm:flex-initial">
                <select
                  aria-label="Switch active repository"
                  value={activeRepo || ""}
                  onChange={(e) => handleRepoSwitch(e.target.value)}
                  className="h-8 w-full max-w-[140px] sm:max-w-[230px] pl-2.5 pr-7 rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-elevated)] text-xs font-mono text-[var(--text-primary)] appearance-none cursor-pointer focus:outline-none focus:ring-2 focus:ring-[var(--accent)] truncate"
                >
                  {repos.length === 0 ? (
                    <option value="">No repositories</option>
                  ) : (
                    repos.map((r) => (
                      <option key={r.id} value={r.id}>
                        {r.id}
                      </option>
                    ))
                  )}
                </select>
                <ChevronDown className="w-3.5 h-3.5 text-[var(--text-muted)] absolute right-2 pointer-events-none" />
              </div>

              {/* Cmd/Ctrl+K Command Palette Button */}
              <button
                type="button"
                onClick={() => setPaletteOpen(true)}
                aria-label="Open command palette"
                className="hidden sm:inline-flex items-center gap-2 h-8 px-2.5 rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-elevated)] hover:border-[var(--border-strong)] text-xs text-[var(--text-muted)] hover:text-[var(--text-primary)] theme-transition cursor-pointer shrink-0"
              >
                <Search className="w-3.5 h-3.5" />
                <span className="hidden md:inline">Jump to file or page...</span>
                <kbd className="px-1.5 py-0.5 text-[10px] font-mono rounded bg-[var(--bg-surface)] border border-[var(--border-subtle)] text-[var(--text-muted)]">
                  Ctrl K
                </kbd>
              </button>
            </div>

            {/* Right controls: API status, Export, Analyze, Theme */}
            <div className="flex items-center gap-1.5 sm:gap-2 shrink-0">
              <button
                type="button"
                onClick={() => setPaletteOpen(true)}
                aria-label="Search command palette"
                className="sm:hidden p-2 rounded-lg text-[var(--text-secondary)] hover:text-[var(--text-primary)] hover:bg-[var(--bg-elevated)] shrink-0"
              >
                <Search className="w-4 h-4" />
              </button>

              <Link
                href="/settings"
                title={`API: ${apiUrl}`}
                className="hidden xl:inline-flex items-center gap-1.5 h-8 px-2.5 rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-elevated)] text-[11px] font-mono text-[var(--text-secondary)] hover:text-[var(--text-primary)]"
              >
                <span
                  className={cn(
                    "w-2 h-2 rounded-full",
                    backendOnline === true
                      ? "bg-[var(--risk-low)]"
                      : backendOnline === false
                      ? "bg-[var(--risk-high)]"
                      : "bg-[var(--risk-med)] animate-pulse"
                  )}
                />
                <span>{backendOnline === true ? "API Online" : backendOnline === false ? "API Offline" : "Checking"}</span>
              </Link>

              <Button
                variant="outline"
                size="sm"
                onClick={handleExportReport}
                aria-label="Export printable report"
                className="hidden md:inline-flex"
              >
                <Printer className="w-3.5 h-3.5" />
                <span className="hidden lg:inline">Export Report</span>
              </Button>

              <Button
                variant="primary"
                size="sm"
                onClick={() => setAnalyzeOpen(true)}
                aria-label="Analyze new repository"
              >
                <Plus className="w-3.5 h-3.5" />
                <span className="hidden sm:inline">Analyze Repo</span>
              </Button>

              <ThemeToggle />
            </div>
          </div>

          {/* Unreachable Backend Banner */}
          {backendOnline === false && (
            <div className="px-4 sm:px-6 py-2 bg-[var(--risk-high-bg)] border-t border-[var(--risk-high-border)] text-xs text-[var(--risk-high)]">
              <div className="flex flex-wrap items-center justify-between gap-2">
                <div className="flex items-center gap-2">
                  <AlertCircle className="w-4 h-4 shrink-0" />
                  <span>
                    Backend API is unreachable at{" "}
                    <code className="font-mono font-semibold underline">{apiUrl}</code>. Start FastAPI or update the URL in Settings.
                  </span>
                </div>
                <div className="flex items-center gap-2">
                  <Button size="sm" variant="outline" onClick={refreshBackendState}>
                    <RefreshCw className="w-3 h-3" /> Retry
                  </Button>
                </div>
              </div>
            </div>
          )}
        </header>

        {/* Page Content */}
        <main className="flex-1 w-full max-w-[1400px] mx-auto px-4 sm:px-6 lg:px-8 py-6 pb-20">
          <motion.div
            key={pathname}
            initial={reduced ? { opacity: 1 } : { opacity: 0, y: 4 }}
            animate={{ opacity: 1, y: 0 }}
            transition={{ duration: reduced ? 0 : 0.16 }}
          >
            {children}
          </motion.div>
        </main>
      </div>

      <CommandPalette
        open={paletteOpen}
        onClose={() => setPaletteOpen(false)}
        activeRepo={activeRepo}
        repos={repos}
        codegenEnabled={codegenEnabled}
      />

      <AnalyzeModal
        open={analyzeOpen}
        onClose={() => setAnalyzeOpen(false)}
        onStarted={() => {
          setTimeout(refreshBackendState, 1200);
        }}
      />
    </div>
  );
}
