"use client";

import React, { Suspense, useCallback, useEffect, useMemo, useState } from "react";
import Link from "next/link";
import { useSearchParams } from "next/navigation";
import {
  AlertTriangle,
  ArrowRight,
  CheckCircle2,
  Clock,
  FolderGit2,
  GitBranch,
  Layers,
  Play,
  RefreshCw,
  ShieldCheck,
  Sparkles,
  Terminal,
  Trash2,
  XCircle,
} from "lucide-react";
import {
  analyzeRepo,
  ApiError,
  getRepos,
  getRepoStatus,
  RepoMeta,
  setApiBaseUrl,
} from "@/lib/api";
import { cn } from "@/lib/cn";
import {
  Badge,
  Button,
  Card,
  CardContent,
  EmptyState,
  Input,
  SkeletonCard,
  useToast,
} from "@/components/ui";

const PRESET_EXAMPLES = [
  { label: "pallets/click", url: "https://github.com/pallets/click", desc: "CLI Framework" },
  { label: "pallets/flask", url: "https://github.com/pallets/flask", desc: "Web Micro-framework" },
  { label: "psf/requests", url: "https://github.com/psf/requests", desc: "HTTP Library" },
  { label: "bottlepy/bottle", url: "https://github.com/bottlepy/bottle", desc: "Single-file WSGI" },
  { label: "Local CodeGen", url: "D:\\Projects\\CodeGen", desc: "Local Workspace" },
];

const PIPELINE_STEPS = [
  { key: "clone", label: "Cloning" },
  { key: "parse", label: "Parsing" },
  { key: "git", label: "Git history" },
  { key: "graph", label: "Graph" },
  { key: "risk", label: "Risk" },
  { key: "quality", label: "Quality" },
] as const;

function resolveActiveStepIndex(progress: string, status: string): number {
  if (status === "done") return PIPELINE_STEPS.length;
  const low = progress.toLowerCase();
  if (low.includes("quality") || low.includes("debt")) return 5;
  if (low.includes("risk")) return 4;
  if (low.includes("graph") || low.includes("pagerank")) return 3;
  if (low.includes("git") || low.includes("churn")) return 2;
  if (low.includes("metric") || low.includes("discover") || low.includes("python")) return 1;
  return 0;
}

const HIDDEN_REPOS_KEY = "codegenguard_hidden_repos";

function HomeContent() {
  const searchParams = useSearchParams();
  const { toast } = useToast();

  const isDemoMode = searchParams?.get("demo") === "1";
  const trackRepoId = searchParams?.get("track");

  const [repoInput, setRepoInput] = useState("https://github.com/pallets/click");
  const [validationError, setValidationError] = useState<string | null>(null);
  const [submitting, setSubmitting] = useState(false);

  const [errorMessage, setErrorMessage] = useState<string | null>(null);
  const [apiErrorUrl, setApiErrorUrl] = useState<string | null>(null);

  const [activeAnalysis, setActiveAnalysis] = useState<{
    id: string;
    status: string;
    progress: string;
    error: string | null;
  } | null>(null);

  const [repos, setRepos] = useState<RepoMeta[]>([]);
  const [loadingRepos, setLoadingRepos] = useState(true);
  const [failedDetails, setFailedDetails] = useState<
    Record<string, { error: string; repoInput: string }>
  >({});
  const [hiddenRepos, setHiddenRepos] = useState<string[]>(() => {
    if (typeof window === "undefined") return [];
    try {
      const raw = window.localStorage.getItem(HIDDEN_REPOS_KEY);
      return raw ? (JSON.parse(raw) as string[]) : [];
    } catch {
      return [];
    }
  });

  const [refreshTick, setRefreshTick] = useState(0);

  const applyReposData = useCallback(async (data: RepoMeta[]) => {
    setRepos(data);
    setErrorMessage(null);
    setApiErrorUrl(null);
    const failedList = data.filter((r) => r.status === "failed");
    if (failedList.length > 0) {
      const entries = await Promise.all(
        failedList.map(async (fr) => {
          try {
            const st = await getRepoStatus(fr.id);
            return [
              fr.id,
              {
                error: st.error || st.progress || "Analysis failed.",
                repoInput: st.repo_input || fr.id,
              },
            ] as const;
          } catch {
            return [
              fr.id,
              {
                error: fr.progress || "Analysis failed.",
                repoInput: fr.id,
              },
            ] as const;
          }
        })
      );
      setFailedDetails(Object.fromEntries(entries));
    }
  }, []);

  const fetchRepos = useCallback(() => {
    setLoadingRepos(true);
    setRefreshTick((t) => t + 1);
  }, []);

  useEffect(() => {
    let cancelled = false;
    getRepos()
      .then((data) => {
        if (!cancelled) return applyReposData(data);
      })
      .catch((err: unknown) => {
        if (cancelled) return;
        if (err instanceof ApiError) {
          setErrorMessage(err.message);
          setApiErrorUrl(err.apiUrl);
        } else {
          setErrorMessage("Failed to load repositories from API.");
        }
      })
      .finally(() => {
        if (!cancelled) setLoadingRepos(false);
      });
    return () => {
      cancelled = true;
    };
  }, [refreshTick, applyReposData]);

  // If redirected from AnalyzeModal with ?track=<id>, start tracking its status
  useEffect(() => {
    if (!trackRepoId) return;
    let cancelled = false;
    getRepoStatus(trackRepoId)
      .then((st) => {
        if (!cancelled) {
          setActiveAnalysis({
            id: st.repo_id,
            status: st.status,
            progress: st.progress,
            error: st.error,
          });
        }
      })
      .catch(() => undefined);
    return () => {
      cancelled = true;
    };
  }, [trackRepoId]);

  // Poll active analysis while pending/running
  useEffect(() => {
    if (!activeAnalysis || activeAnalysis.status === "done" || activeAnalysis.status === "failed") {
      return;
    }
    const interval = setInterval(async () => {
      try {
        const st = await getRepoStatus(activeAnalysis.id);
        setActiveAnalysis({
          id: st.repo_id,
          status: st.status,
          progress: st.progress,
          error: st.error,
        });
        if (st.status === "done") {
          toast({
            type: "success",
            title: "Analysis finished",
            description: `${st.repo_id} is ready to explore.`,
          });
          fetchRepos();
        } else if (st.status === "failed") {
          toast({
            type: "error",
            title: "Analysis failed",
            description: st.error || st.progress,
          });
          fetchRepos();
        }
      } catch {
        // ignore transient poll error
      }
    }, 1200);
    return () => clearInterval(interval);
  }, [activeAnalysis, fetchRepos, toast]);

  const handleStartAnalysis = async (e?: React.FormEvent, customTarget?: string) => {
    if (e) e.preventDefault();
    const target = (customTarget ?? repoInput).trim();
    if (!target) {
      setValidationError("Please enter a GitHub repository URL or a local directory path.");
      return;
    }
    setValidationError(null);
    setSubmitting(true);
    setErrorMessage(null);
    setApiErrorUrl(null);

    try {
      const res = await analyzeRepo(target);
      // Unhide if retrying a previously dismissed failed card
      if (hiddenRepos.includes(res.repo_id)) {
        const nextHidden = hiddenRepos.filter((x) => x !== res.repo_id);
        setHiddenRepos(nextHidden);
        window.localStorage.setItem(HIDDEN_REPOS_KEY, JSON.stringify(nextHidden));
      }
      setActiveAnalysis({
        id: res.repo_id,
        status: res.status,
        progress: res.message,
        error: null,
      });
      toast({
        type: "info",
        title: "Analysis started",
        description: `Queued ${res.repo_id} for static analysis.`,
      });
      fetchRepos();
    } catch (err: unknown) {
      if (err instanceof ApiError) {
        setErrorMessage(err.message);
        setApiErrorUrl(err.apiUrl);
        toast({ type: "error", title: "Analysis failed", description: err.message });
      } else {
        setErrorMessage("Failed to initiate repository analysis.");
      }
    } finally {
      setSubmitting(false);
    }
  };

  const handleDismissFailedRepo = (repoId: string) => {
    const next = Array.from(new Set([...hiddenRepos, repoId]));
    setHiddenRepos(next);
    window.localStorage.setItem(HIDDEN_REPOS_KEY, JSON.stringify(next));
    toast({
      type: "info",
      title: "Removed failed entry from list",
      description: `${repoId} hidden locally. You can restore hidden items anytime.`,
    });
  };

  const handleRestoreHidden = () => {
    setHiddenRepos([]);
    window.localStorage.removeItem(HIDDEN_REPOS_KEY);
  };

  const visibleRepos = useMemo(
    () => repos.filter((r) => !hiddenRepos.includes(r.id)),
    [repos, hiddenRepos]
  );

  const demoRepos = useMemo(
    () => visibleRepos.filter((r) => r.status === "done").slice(0, 3),
    [visibleRepos]
  );

  const activeStepIdx = activeAnalysis
    ? resolveActiveStepIndex(activeAnalysis.progress, activeAnalysis.status)
    : 0;

  return (
    <div className="space-y-10 pb-8">
      {/* Demo Mode Banner (?demo=1 using real saved data/) */}
      {isDemoMode && demoRepos.length > 0 && (
        <Card className="border-[var(--accent)]/40 bg-[var(--accent-soft)]">
          <CardContent className="py-3.5 px-5 flex flex-wrap items-center justify-between gap-3">
            <div className="text-xs text-foreground">
              <span className="font-semibold">Demo Mode Active:</span> Jump straight into real analyzed repositories stored in <code className="font-mono">data/</code>:
            </div>
            <div className="flex flex-wrap gap-2">
              {demoRepos.map((dr) => (
                <Link
                  key={dr.id}
                  href={`/repos/${encodeURIComponent(dr.id)}/overview`}
                  className="px-2.5 py-1 rounded-lg bg-card border border-border text-xs font-mono text-foreground hover:border-[var(--accent)] transition-colors"
                >
                  {dr.id} ({dr.file_count} files) →
                </Link>
              ))}
            </div>
          </CardContent>
        </Card>
      )}

      {/* Hero Section */}
      <div className="text-center max-w-3xl mx-auto space-y-4 pt-2">
        <div className="inline-flex items-center gap-2 px-3 py-1 rounded-full bg-[var(--accent-soft)] border border-[var(--accent)]/25 text-[var(--accent-text)] text-xs font-medium">
          <Sparkles className="w-3.5 h-3.5" /> Codebase Risk, Quality & Blast-Radius Engine
        </div>
        <h1 className="text-3xl sm:text-5xl font-extrabold text-foreground tracking-tight leading-tight">
          Audit Repository Risk <br />
          <span className="hero-gradient-text">
            Before Merging Breaking Code
          </span>
        </h1>
        <p className="text-muted-foreground text-sm sm:text-base max-w-2xl mx-auto leading-relaxed">
          Evaluate AST complexity, Git churn, dependency blast-radius, and multi-hop impact.
          Static analysis runs locally; the AI assistant uses your configured LLM provider.
        </p>
      </div>

      {/* Backend Error Banner */}
      {errorMessage && (
        <Card className="border-[var(--risk-high-border)] bg-[var(--risk-high-bg)]">
          <CardContent className="p-4 flex items-start gap-3 text-xs text-[var(--risk-high)]">
            <AlertTriangle className="w-5 h-5 shrink-0 mt-0.5" />
            <div className="space-y-1.5 flex-1">
              <div className="font-semibold">Backend Communication Error</div>
              <p className="leading-relaxed">{errorMessage}</p>
              {apiErrorUrl && (
                <p className="font-mono bg-card/70 px-2.5 py-1 rounded border border-[var(--risk-high-border)] inline-block">
                  Target URL: {apiErrorUrl}
                </p>
              )}
              <div className="pt-1 flex flex-wrap items-center gap-2">
                <Button size="sm" variant="outline" onClick={fetchRepos}>
                  <RefreshCw className="w-3 h-3" /> Retry
                </Button>
                <Button
                  size="sm"
                  variant="secondary"
                  onClick={() => {
                    const target = apiErrorUrl?.includes("8000")
                      ? "http://localhost:8001"
                      : "http://localhost:8000";
                    setApiBaseUrl(target);
                    fetchRepos();
                  }}
                >
                  Switch to Port {apiErrorUrl?.includes("8000") ? "8001" : "8000"}
                </Button>
              </div>
            </div>
          </CardContent>
        </Card>
      )}

      {/* Analysis Input Card */}
      <Card className="max-w-3xl mx-auto rounded-2xl">
        <CardContent className="p-6 space-y-5">
          <form onSubmit={(e) => handleStartAnalysis(e)} className="space-y-4">
            <div className="flex flex-wrap items-center justify-between gap-2">
              <label
                htmlFor="repo-target-input"
                className="text-xs font-semibold text-foreground uppercase tracking-wider"
              >
                Repository Target (GitHub URL or Local Path)
              </label>
              <span className="text-[11px] font-mono text-muted-foreground flex items-center gap-1">
                <ShieldCheck className="w-3.5 h-3.5 text-[var(--risk-low)]" /> Read-Only Static Analysis
              </span>
            </div>

            <div className="flex flex-col sm:flex-row gap-2.5">
              <div className="flex-1">
                <Input
                  id="repo-target-input"
                  type="text"
                  value={repoInput}
                  onChange={(e) => {
                    setRepoInput(e.target.value);
                    if (validationError) setValidationError(null);
                  }}
                  placeholder="https://github.com/pallets/click or D:\Projects\MyRepo"
                  error={Boolean(validationError)}
                  className="h-11 text-sm font-mono bg-muted"
                />
              </div>
              <Button
                type="submit"
                variant="primary"
                size="lg"
                loading={submitting || activeAnalysis?.status === "running"}
                className="h-11 px-6 shrink-0"
              >
                <Play className="w-4 h-4" />
                Analyze Codebase
              </Button>
            </div>

            {validationError && (
              <p className="text-xs text-[var(--risk-high)]">{validationError}</p>
            )}

            {/* Quick-select Example Chips (click to fill) */}
            <div className="space-y-1.5 pt-1">
              <div className="text-[11px] text-muted-foreground font-medium">
                Example Repositories (click to fill):
              </div>
              <div className="flex flex-wrap gap-2">
                {PRESET_EXAMPLES.map((ex) => {
                  const selected = repoInput.trim() === ex.url;
                  return (
                    <button
                      key={ex.label}
                      type="button"
                      onClick={() => {
                        setRepoInput(ex.url);
                        setValidationError(null);
                      }}
                      title={`${ex.desc} (${ex.url})`}
                      className={cn(
                        "px-3 py-1 rounded-lg text-xs font-mono border theme-transition cursor-pointer",
                        selected
                          ? "bg-[var(--accent-soft)] text-[var(--accent-text)] border-[var(--accent)]/40 font-semibold"
                          : "bg-muted text-muted-foreground hover:text-foreground border-border hover:border-[var(--border-strong)]"
                      )}
                    >
                      {ex.label}
                    </button>
                  );
                })}
              </div>
            </div>
          </form>

          {/* Multi-step Live Progress View */}
          {activeAnalysis && (
            <div className="p-4 rounded-xl bg-muted border border-border space-y-4">
              <div className="flex flex-wrap items-center justify-between gap-2">
                <div className="flex items-center gap-2 min-w-0">
                  <Terminal className="w-4 h-4 text-[var(--accent-text)] shrink-0" />
                  <span className="text-xs font-semibold text-foreground truncate">
                    Target: <span className="font-mono text-[var(--accent-text)]">{activeAnalysis.id}</span>
                  </span>
                </div>
                <Badge
                  variant={
                    activeAnalysis.status === "done"
                      ? "low"
                      : activeAnalysis.status === "failed"
                      ? "high"
                      : "medium"
                  }
                >
                  {activeAnalysis.status.toUpperCase()}
                </Badge>
              </div>

              {/* 6-step Progress Bar */}
              <div className="grid grid-cols-3 sm:grid-cols-6 gap-2">
                {PIPELINE_STEPS.map((step, idx) => {
                  const done =
                    activeAnalysis.status === "done" || idx < activeStepIdx;
                  const current =
                    activeAnalysis.status !== "done" &&
                    activeAnalysis.status !== "failed" &&
                    idx === activeStepIdx;
                  return (
                    <div
                      key={step.key}
                      className={cn(
                        "px-2 py-1.5 rounded-lg border text-[11px] font-medium text-center theme-transition",
                        done
                          ? "bg-[var(--risk-low-bg)] border-[var(--risk-low-border)] text-[var(--risk-low)]"
                          : current
                          ? "bg-[var(--accent-soft)] border-[var(--accent)]/40 text-[var(--accent-text)] animate-pulse"
                          : "bg-card border-border text-muted-foreground"
                      )}
                    >
                      {step.label}
                    </div>
                  );
                })}
              </div>

              <div className="text-xs font-mono text-muted-foreground bg-card px-3 py-2 rounded-lg border border-border">
                {activeAnalysis.progress || "Waiting for worker..."}
              </div>

              {activeAnalysis.error && (
                <div className="p-3 rounded-lg bg-[var(--risk-high-bg)] border border-[var(--risk-high-border)] text-[var(--risk-high)] text-xs font-mono break-words">
                  {activeAnalysis.error}
                </div>
              )}

              {activeAnalysis.status === "done" && (
                <div className="flex flex-wrap items-center gap-2 pt-1">
                  <Link href={`/repos/${encodeURIComponent(activeAnalysis.id)}/overview`}>
                    <Button variant="primary" size="sm">
                      Open Overview <ArrowRight className="w-3.5 h-3.5" />
                    </Button>
                  </Link>
                  <Link href={`/repos/${encodeURIComponent(activeAnalysis.id)}`}>
                    <Button variant="secondary" size="sm">
                      Risk Table
                    </Button>
                  </Link>
                  <Link href={`/repos/${encodeURIComponent(activeAnalysis.id)}/graph`}>
                    <Button variant="outline" size="sm">
                      <Layers className="w-3.5 h-3.5" /> Dependency Graph
                    </Button>
                  </Link>
                </div>
              )}
            </div>
          )}
        </CardContent>
      </Card>

      {/* Analyzed Repositories Section */}
      <section className="space-y-4">
        <div className="flex flex-wrap items-center justify-between gap-3">
          <div className="flex items-center gap-2.5">
            <FolderGit2 className="w-5 h-5 text-[var(--accent)]" />
            <h2 className="text-lg font-bold text-foreground">Analyzed Repositories</h2>
            <Badge variant="default" className="font-mono">
              {visibleRepos.length}
            </Badge>
          </div>
          <div className="flex items-center gap-2">
            {hiddenRepos.length > 0 && (
              <Button size="sm" variant="ghost" onClick={handleRestoreHidden}>
                Restore {hiddenRepos.length} hidden
              </Button>
            )}
            <Button
              size="sm"
              variant="outline"
              onClick={fetchRepos}
              aria-label="Refresh repository list"
            >
              <RefreshCw className={cn("w-3.5 h-3.5", loadingRepos && "animate-spin")} />
              Refresh
            </Button>
          </div>
        </div>

        {loadingRepos && visibleRepos.length === 0 ? (
          <div className="grid grid-cols-1 md:grid-cols-2 lg:grid-cols-3 gap-4">
            <SkeletonCard />
            <SkeletonCard />
            <SkeletonCard />
          </div>
        ) : visibleRepos.length === 0 ? (
          <EmptyState
            icon={<GitBranch className="w-5 h-5" />}
            title="No repositories analyzed yet"
            description="Select an example repository chip above or paste a GitHub URL to generate risk, quality, dependency, and AI insights."
            action={
              <Button
                variant="primary"
                size="sm"
                onClick={() => handleStartAnalysis(undefined, PRESET_EXAMPLES[1].url)}
              >
                Analyze pallets/flask
              </Button>
            }
          />
        ) : (
          <div className="grid grid-cols-1 md:grid-cols-2 lg:grid-cols-3 gap-4">
            {visibleRepos.map((r) => {
              const isDone = r.status === "done";
              const isFailed = r.status === "failed";
              const failInfo = failedDetails[r.id];

              return (
                <Card
                  key={r.id}
                  className="p-5 flex flex-col justify-between gap-4 hover:border-[var(--border-strong)]"
                >
                  <div className="space-y-3">
                    <div className="flex items-start justify-between gap-2">
                      <span
                        className="font-bold text-foreground text-sm font-mono truncate"
                        title={r.id}
                      >
                        {r.id}
                      </span>
                      <Badge variant={isDone ? "low" : isFailed ? "high" : "medium"}>
                        {isDone ? (
                          <CheckCircle2 className="w-3 h-3" />
                        ) : isFailed ? (
                          <XCircle className="w-3 h-3" />
                        ) : null}
                        {r.status.toUpperCase()}
                      </Badge>
                    </div>

                    {isFailed ? (
                      <div className="p-3 rounded-xl bg-[var(--risk-high-bg)] border border-[var(--risk-high-border)] space-y-2">
                        <div className="text-[11px] font-semibold text-[var(--risk-high)]">
                          Failure Reason
                        </div>
                        <p className="text-[11px] font-mono text-[var(--risk-high)] break-words line-clamp-3">
                          {failInfo?.error || r.progress || "Repository analysis failed."}
                        </p>
                      </div>
                    ) : (
                      <div className="grid grid-cols-2 gap-2.5">
                        <div className="p-3 rounded-xl bg-muted border border-border">
                          <div className="text-[10px] uppercase font-semibold text-muted-foreground">
                            Python Files
                          </div>
                          <div className="text-lg font-bold text-foreground mt-0.5 font-mono">
                            {r.file_count || 0}
                          </div>
                        </div>
                        <div className="p-3 rounded-xl bg-muted border border-border">
                          <div className="text-[10px] uppercase font-semibold text-muted-foreground">
                            High Risk
                          </div>
                          <div
                            className={cn(
                              "text-lg font-bold mt-0.5 font-mono",
                              r.high_risk_count > 0
                                ? "text-[var(--risk-high)]"
                                : "text-[var(--risk-low)]"
                            )}
                          >
                            {r.high_risk_count || 0}
                          </div>
                          {isDone && r.high_risk_count === 0 && (
                            <div className="text-[10px] text-muted-foreground mt-0.5 leading-tight">
                              No file reached 0.66
                            </div>
                          )}
                        </div>
                      </div>
                    )}
                  </div>

                  <div className="pt-3 border-t border-border space-y-2.5 text-xs">
                    <div className="flex items-center justify-between gap-2">
                      <span className="text-[11px] text-muted-foreground flex items-center gap-1 font-mono">
                        <Clock className="w-3 h-3" />
                        {r.updated_at ? new Date(r.updated_at).toLocaleDateString() : "Analyzed"}
                      </span>

                      {isFailed ? (
                        <div className="flex items-center gap-1.5">
                          <Button
                            size="sm"
                            variant="secondary"
                            onClick={() =>
                              handleStartAnalysis(undefined, failInfo?.repoInput || r.id)
                            }
                          >
                            <RefreshCw className="w-3 h-3" /> Retry
                          </Button>
                          <Button
                            size="sm"
                            variant="danger"
                            aria-label={`Delete ${r.id}`}
                            onClick={() => handleDismissFailedRepo(r.id)}
                          >
                            <Trash2 className="w-3 h-3" /> Delete
                          </Button>
                        </div>
                      ) : (
                        <div className="flex items-center gap-1.5">
                          <Link href={`/repos/${encodeURIComponent(r.id)}/overview`}>
                            <Button size="sm" variant="primary">
                              Overview
                            </Button>
                          </Link>
                          <Link href={`/repos/${encodeURIComponent(r.id)}`}>
                            <Button size="sm" variant="secondary">
                              Risk
                            </Button>
                          </Link>
                        </div>
                      )}
                    </div>

                    {isDone && (
                      <div className="flex flex-wrap items-center gap-1.5">
                        <Link
                          href={`/repos/${encodeURIComponent(r.id)}/graph`}
                          className="px-2 py-1 rounded-md bg-muted hover:bg-card border border-border text-[11px] font-medium text-foreground transition-colors"
                        >
                          Graph
                        </Link>
                        <Link
                          href={`/repos/${encodeURIComponent(r.id)}/impact`}
                          className="px-2 py-1 rounded-md bg-muted hover:bg-card border border-border text-[11px] font-medium text-foreground transition-colors"
                        >
                          Impact
                        </Link>
                        <Link
                          href={`/repos/${encodeURIComponent(r.id)}/quality`}
                          className="px-2 py-1 rounded-md bg-muted hover:bg-card border border-border text-[11px] font-medium text-foreground transition-colors"
                        >
                          Quality
                        </Link>
                        <Link
                          href={`/repos/${encodeURIComponent(r.id)}/ml`}
                          className="px-2 py-1 rounded-md bg-muted hover:bg-card border border-border text-[11px] font-medium text-foreground transition-colors"
                        >
                          ML
                        </Link>
                        <Link
                          href={`/repos/${encodeURIComponent(r.id)}/assistant`}
                          className="px-2 py-1 rounded-md bg-muted hover:bg-card border border-border text-[11px] font-medium text-foreground transition-colors"
                        >
                          Ask AI
                        </Link>
                      </div>
                    )}
                  </div>
                </Card>
              );
            })}
          </div>
        )}
      </section>
    </div>
  );
}

export default function HomePage() {
  return (
    <Suspense
      fallback={
        <div className="grid grid-cols-1 md:grid-cols-3 gap-4 pt-8">
          <SkeletonCard />
          <SkeletonCard />
          <SkeletonCard />
        </div>
      }
    >
      <HomeContent />
    </Suspense>
  );
}
