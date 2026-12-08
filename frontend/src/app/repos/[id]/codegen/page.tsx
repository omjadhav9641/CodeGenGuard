"use client";

import React, { useCallback, useEffect, useMemo, useState } from "react";
import { useParams } from "next/navigation";
import {
  AlertTriangle,
  Check,
  CheckCircle2,
  ChevronDown,
  ChevronUp,
  Copy,
  Edit3,
  FileCode,
  FileDiff,
  GitBranch,
  History,
  Info,
  Play,
  RefreshCw,
  Search,
  ShieldAlert,
  Sparkles,
  XCircle,
} from "lucide-react";
import RepoNav from "@/components/RepoNav";
import {
  CodegenCheckResult,
  CodegenProposal,
  CodegenRetrievedContext,
  CodegenStatusResponse,
  decideCodegenProposal,
  getCodegenStatus,
  listCodegenProposals,
  proposeCodegenChange,
  retrieveCodegenContext,
  validateCodegenProposal,
} from "@/lib/api";
import { cn } from "@/lib/cn";
import {
  Badge,
  BadgeVariant,
  Button,
  Card,
  CardContent,
  CardDescription,
  CardHeader,
  CardTitle,
  EmptyState,
  Input,
  SkeletonCard,
  Table,
  TableBody,
  TableCell,
  TableHead,
  TableHeader,
  TableRow,
  useToast,
} from "@/components/ui";

const EXAMPLE_REQUESTS = [
  "Add input validation and clear error message for empty parameter values",
  "Refactor complex helper into smaller single-purpose functions with docstrings",
  "Add a defensive null/None guard and unit-friendly fallback handling",
];

function checkStatusVariant(status: CodegenCheckResult["status"]): BadgeVariant {
  if (status === "passed") return "low";
  if (status === "skipped") return "medium";
  return "high";
}

function proposalStatusVariant(status: CodegenProposal["status"]): BadgeVariant {
  if (status === "accepted") return "low";
  if (status === "rejected" || status === "invalid") return "high";
  if (status === "validated" || status === "edited") return "accent";
  return "default";
}

function overallStatusVariant(
  status: "all executed checks passed" | "some checks failed" | "some checks skipped"
): BadgeVariant {
  if (status === "all executed checks passed") return "low";
  if (status === "some checks skipped") return "medium";
  return "high";
}

function UnifiedDiffViewer({ diff }: { diff: string }) {
  const lines = useMemo(() => (diff || "").replace(/\r\n/g, "\n").split("\n"), [diff]);
  if (!diff.trim()) {
    return (
      <div className="rounded-lg border border-border bg-[var(--bg-code)] p-4 text-xs font-mono text-muted-foreground">
        No diff content available.
      </div>
    );
  }
  return (
    <div className="rounded-lg border border-border bg-[var(--bg-code)] overflow-x-auto max-h-[460px] overflow-y-auto">
      <div className="min-w-max font-mono text-xs leading-5 py-2">
        {lines.map((line, idx) => {
          const isAdd = line.startsWith("+") && !line.startsWith("+++");
          const isDel = line.startsWith("-") && !line.startsWith("---");
          const isHunk = line.startsWith("@@");
          const isHeader = line.startsWith("--- ") || line.startsWith("+++ ") || line.startsWith("diff --git");
          return (
            <div
              key={idx}
              className={cn(
                "px-3 flex items-start gap-3 whitespace-pre",
                isAdd && "bg-[var(--risk-low-bg)] text-[var(--risk-low)]",
                isDel && "bg-[var(--risk-high-bg)] text-[var(--risk-high)]",
                isHunk && "bg-[var(--accent-soft)] text-[var(--accent-text)] font-semibold",
                isHeader && "bg-muted/60 text-foreground font-semibold",
                !isAdd && !isDel && !isHunk && !isHeader && "text-foreground"
              )}
            >
              <span className="w-8 shrink-0 select-none text-right text-[10px] text-muted-foreground">
                {idx + 1}
              </span>
              <span>{line || " "}</span>
            </div>
          );
        })}
      </div>
    </div>
  );
}

export default function RepoCodegenPage() {
  const params = useParams();
  const repoId = decodeURIComponent(String(params?.id || ""));
  const { toast } = useToast();

  const [statusLoading, setStatusLoading] = useState(true);
  const [codegenStatus, setCodegenStatus] = useState<CodegenStatusResponse | null>(null);
  const [proposals, setProposals] = useState<CodegenProposal[]>([]);
  const [activeProposal, setActiveProposal] = useState<CodegenProposal | null>(null);
  const [contextData, setContextData] = useState<CodegenRetrievedContext | null>(null);

  const [requestText, setRequestText] = useState("");
  const [targetFilesText, setTargetFilesText] = useState("");
  const [retrievingContext, setRetrievingContext] = useState(false);
  const [generatingProposal, setGeneratingProposal] = useState(false);
  const [validating, setValidating] = useState(false);
  const [deciding, setDeciding] = useState(false);

  const [errorMsg, setErrorMsg] = useState<string | null>(null);
  const [contextOpen, setContextOpen] = useState(true);
  const [expandedChecks, setExpandedChecks] = useState<Record<string, boolean>>({});
  const [copiedDiff, setCopiedDiff] = useState(false);

  const [editingDiff, setEditingDiff] = useState(false);
  const [editedDiffText, setEditedDiffText] = useState("");
  const [reviewNote, setReviewNote] = useState("");
  const [createBranch, setCreateBranch] = useState(true);
  const [applyToWorkingCopy, setApplyToWorkingCopy] = useState(false);

  const loadInitial = useCallback(async () => {
    setStatusLoading(true);
    setErrorMsg(null);
    try {
      const st = await getCodegenStatus();
      setCodegenStatus(st);
      if (st.enabled && repoId) {
        const list = await listCodegenProposals(repoId);
        setProposals(list);
        if (list.length > 0) {
          setActiveProposal((prev) => {
            if (!prev) return list[0];
            return list.find((p) => p.proposal_id === prev.proposal_id) || list[0];
          });
        }
      }
    } catch (err: unknown) {
      setErrorMsg(err instanceof Error ? err.message : "Failed to load codegen status");
    } finally {
      setStatusLoading(false);
    }
  }, [repoId]);

  useEffect(() => {
    let cancelled = false;
    (async () => {
      try {
        const st = await getCodegenStatus();
        if (cancelled) return;
        setCodegenStatus(st);
        if (st.enabled && repoId) {
          const list = await listCodegenProposals(repoId);
          if (cancelled) return;
          setProposals(list);
          if (list.length > 0) {
            setActiveProposal((prev) => {
              if (!prev) return list[0];
              return list.find((p) => p.proposal_id === prev.proposal_id) || list[0];
            });
          }
        }
      } catch (err: unknown) {
        if (!cancelled) {
          setErrorMsg(err instanceof Error ? err.message : "Failed to load codegen status");
        }
      } finally {
        if (!cancelled) setStatusLoading(false);
      }
    })();
    return () => {
      cancelled = true;
    };
  }, [repoId]);

  const parsedTargetFiles = useMemo(
    () =>
      targetFilesText
        .split(",")
        .map((s) => s.trim())
        .filter(Boolean),
    [targetFilesText]
  );

  const handleRetrieveContext = async () => {
    if (!requestText.trim()) {
      setErrorMsg("Enter a change request description first.");
      return;
    }
    setErrorMsg(null);
    setRetrievingContext(true);
    try {
      const ctx = await retrieveCodegenContext(repoId, {
        request: requestText.trim(),
        target_files: parsedTargetFiles,
      });
      setContextData(ctx);
      setContextOpen(true);
      toast({
        type: "success",
        title: "Context retrieved",
        description: `${ctx.relevant_files.length} files, ${ctx.snippets.length} redacted snippets`,
      });
    } catch (err: unknown) {
      const msg = err instanceof Error ? err.message : "Context retrieval failed";
      setErrorMsg(msg);
      toast({ type: "error", title: "Context retrieval failed", description: msg });
    } finally {
      setRetrievingContext(false);
    }
  };

  const handleGenerateProposal = async () => {
    if (!requestText.trim()) {
      setErrorMsg("Enter a change request description first.");
      return;
    }
    setErrorMsg(null);
    setGeneratingProposal(true);
    try {
      const proposal = await proposeCodegenChange(repoId, {
        request: requestText.trim(),
        target_files: parsedTargetFiles,
      });
      setActiveProposal(proposal);
      setProposals((prev) => [proposal, ...prev.filter((p) => p.proposal_id !== proposal.proposal_id)]);
      if (proposal.status === "invalid") {
        toast({
          type: "error",
          title: "Proposal invalid after repair attempts",
          description: proposal.explanation,
        });
      } else {
        toast({
          type: "success",
          title: "Proposal generated",
          description: `${proposal.changed_files.length} file(s), ${proposal.attempts.length} attempt(s)`,
        });
      }
    } catch (err: unknown) {
      const msg = err instanceof Error ? err.message : "Proposal generation failed";
      setErrorMsg(msg);
      toast({ type: "error", title: "Proposal generation failed", description: msg });
    } finally {
      setGeneratingProposal(false);
    }
  };

  const handleValidate = async () => {
    if (!activeProposal) return;
    setErrorMsg(null);
    setValidating(true);
    try {
      const report = await validateCodegenProposal(repoId, activeProposal.proposal_id);
      const updated: CodegenProposal = {
        ...activeProposal,
        validation: report,
        status: activeProposal.status === "proposed" || activeProposal.status === "edited" ? "validated" : activeProposal.status,
      };
      setActiveProposal(updated);
      setProposals((prev) => prev.map((p) => (p.proposal_id === updated.proposal_id ? updated : p)));
      toast({
        type: report.overall_status === "some checks failed" ? "error" : "success",
        title: "Validation finished",
        description: report.overall_status,
      });
    } catch (err: unknown) {
      const msg = err instanceof Error ? err.message : "Validation failed";
      setErrorMsg(msg);
      toast({ type: "error", title: "Validation error", description: msg });
    } finally {
      setValidating(false);
    }
  };

  const handleDecision = async (action: "accept" | "reject" | "edit") => {
    if (!activeProposal) return;
    if (action === "accept" && applyToWorkingCopy) {
      const confirmed = window.confirm(
        "You selected 'Apply to working copy'. This will modify files in the local analyzed repository checkout. Continue?"
      );
      if (!confirmed) return;
    }
    setErrorMsg(null);
    setDeciding(true);
    try {
      const updated = await decideCodegenProposal(repoId, activeProposal.proposal_id, {
        action,
        edited_diff: action === "edit" ? editedDiffText : undefined,
        note: reviewNote.trim(),
        create_branch: action === "accept" ? createBranch : false,
        apply_to_working_copy: action === "accept" ? applyToWorkingCopy : false,
      });
      setActiveProposal(updated);
      setProposals((prev) => prev.map((p) => (p.proposal_id === updated.proposal_id ? updated : p)));
      setEditingDiff(false);
      setReviewNote("");
      toast({
        type: action === "reject" ? "info" : "success",
        title:
          action === "accept"
            ? "Proposal accepted & exported"
            : action === "reject"
            ? "Proposal rejected"
            : `Revision ${updated.revision} validated`,
      });
    } catch (err: unknown) {
      const msg = err instanceof Error ? err.message : "Review action failed";
      setErrorMsg(msg);
      toast({ type: "error", title: "Review action failed", description: msg });
    } finally {
      setDeciding(false);
    }
  };

  const handleCopyDiff = () => {
    if (!activeProposal?.diff) return;
    navigator.clipboard.writeText(activeProposal.diff);
    setCopiedDiff(true);
    setTimeout(() => setCopiedDiff(false), 1800);
  };

  const report = activeProposal?.validation || null;
  const acceptedDecision = activeProposal?.decisions?.slice().reverse().find((d) => d.action === "accept");

  return (
    <div className="space-y-6">
      <RepoNav repoId={repoId} active="codegen" />

      {/* Header */}
      <div className="flex flex-wrap items-start justify-between gap-3">
        <div>
          <h1 className="text-2xl font-bold text-foreground tracking-tight flex items-center gap-2">
            <Sparkles className="w-5 h-5 text-[var(--accent)]" />
            Code Generation &amp; Validation
          </h1>
          <p className="text-xs text-muted-foreground mt-0.5">
            Propose context-grounded patches for <code className="font-mono text-foreground">{repoId}</code>, inspect isolated validation checks, and export reviewed artifacts.
          </p>
        </div>
        <Button variant="outline" size="sm" onClick={loadInitial} disabled={statusLoading}>
          <RefreshCw className={cn("w-3.5 h-3.5", statusLoading && "animate-spin")} />
          Refresh
        </Button>
      </div>

      {/* Permanent Safety Disclaimer */}
      <div
        role="note"
        className="flex items-start gap-2.5 px-4 py-3 rounded-xl border border-[var(--risk-med-border)] bg-[var(--risk-med-bg)] text-xs text-[var(--risk-med)]"
      >
        <ShieldAlert className="w-4 h-4 shrink-0 mt-0.5" />
        <div>
          <span className="font-semibold">Human Review Required:</span> Passing checks does not guarantee the code is correct or secure. Review before using.
        </div>
      </div>

      {statusLoading ? (
        <div className="grid grid-cols-1 md:grid-cols-2 gap-4">
          <SkeletonCard />
          <SkeletonCard />
        </div>
      ) : codegenStatus && !codegenStatus.enabled ? (
        <EmptyState
          icon={<Sparkles className="w-6 h-6" />}
          title="Codegen & Validation is disabled"
          description="Set CODEGEN_ENABLED=true in the root .env file and restart the FastAPI backend to enable this optional module."
        />
      ) : (
        <>
          {errorMsg && (
            <div className="flex items-start gap-2.5 px-4 py-3 rounded-xl border border-[var(--risk-high-border)] bg-[var(--risk-high-bg)] text-xs text-[var(--risk-high)]">
              <AlertTriangle className="w-4 h-4 shrink-0 mt-0.5" />
              <div className="font-mono break-words">{errorMsg}</div>
            </div>
          )}

          {/* Request Form */}
          <Card>
            <CardHeader>
              <div>
                <CardTitle>Change Request</CardTitle>
                <CardDescription>
                  Describe the change you want to propose. Context retrieval uses existing RAG, dependency graph, risk, and quality data (secrets redacted).
                </CardDescription>
              </div>
              {codegenStatus && (
                <Badge variant={codegenStatus.sandbox.available ? "low" : "medium"}>
                  {codegenStatus.sandbox.available ? "Docker Sandbox Ready" : "Sandbox Unavailable (Host Checks Only)"}
                </Badge>
              )}
            </CardHeader>
            <CardContent className="space-y-4">
              <div className="space-y-1.5">
                <label htmlFor="codegen-request" className="text-xs font-medium text-foreground">
                  Requested Change
                </label>
                <textarea
                  id="codegen-request"
                  rows={3}
                  value={requestText}
                  onChange={(e) => setRequestText(e.target.value)}
                  placeholder="Describe what to add, fix, or refactor..."
                  className="w-full rounded-lg border border-border bg-background px-3 py-2 text-sm text-foreground placeholder:text-muted-foreground focus:outline-none focus:ring-2 focus:ring-[var(--accent)]"
                />
              </div>

              <div className="space-y-1.5">
                <label htmlFor="codegen-targets" className="text-xs font-medium text-foreground">
                  Optional Target Files (comma-separated relative paths)
                </label>
                <Input
                  id="codegen-targets"
                  value={targetFilesText}
                  onChange={(e) => setTargetFilesText(e.target.value)}
                  placeholder="e.g. src/click/core.py, tests/test_options.py"
                  className="font-mono text-xs"
                />
              </div>

              <div className="flex flex-wrap items-center gap-1.5">
                <span className="text-[11px] text-muted-foreground mr-1">Examples:</span>
                {EXAMPLE_REQUESTS.map((ex, i) => (
                  <button
                    key={i}
                    type="button"
                    onClick={() => setRequestText(ex)}
                    className="px-2.5 py-1 rounded-full border border-border bg-muted/50 hover:border-[var(--accent)] text-[11px] text-muted-foreground hover:text-foreground transition-colors cursor-pointer"
                  >
                    {ex}
                  </button>
                ))}
              </div>

              <div className="flex flex-wrap items-center gap-2.5 pt-1">
                <Button
                  variant="outline"
                  onClick={handleRetrieveContext}
                  loading={retrievingContext}
                  disabled={generatingProposal}
                >
                  <Search className="w-3.5 h-3.5" />
                  {retrievingContext ? "Retrieving Context..." : "Retrieve Context"}
                </Button>
                <Button
                  variant="primary"
                  onClick={handleGenerateProposal}
                  loading={generatingProposal}
                  disabled={retrievingContext}
                >
                  <Sparkles className="w-3.5 h-3.5" />
                  {generatingProposal ? "Generating & Checking Diff..." : "Generate Proposal"}
                </Button>
              </div>
            </CardContent>
          </Card>

          {/* Retrieved Context Panel */}
          {contextData && (
            <Card>
              <CardHeader>
                <div>
                  <CardTitle className="flex items-center gap-2">
                    <FileCode className="w-4 h-4 text-[var(--accent)]" />
                    Retrieved Context
                  </CardTitle>
                  <CardDescription>
                    {contextData.relevant_files.length} files · {contextData.related_tests.length} related tests ·{" "}
                    {contextData.total_chars}/{contextData.budget_chars} chars (secrets redacted)
                  </CardDescription>
                </div>
                <Button variant="ghost" size="sm" onClick={() => setContextOpen((o) => !o)}>
                  {contextOpen ? <ChevronUp className="w-4 h-4" /> : <ChevronDown className="w-4 h-4" />}
                  {contextOpen ? "Collapse" : "Expand"}
                </Button>
              </CardHeader>
              {contextOpen && (
                <CardContent className="space-y-4 text-xs">
                  <div className="grid grid-cols-1 lg:grid-cols-3 gap-4">
                    <div className="space-y-2">
                      <div className="font-semibold text-foreground">Relevant Files</div>
                      <div className="space-y-1.5">
                        {contextData.relevant_files.map((rf) => (
                          <div key={rf.file} className="rounded-lg border border-border bg-muted/30 px-2.5 py-2 flex items-center justify-between gap-2">
                            <div className="min-w-0">
                              <div className="font-mono text-foreground truncate">{rf.file}</div>
                              <div className="text-[11px] text-muted-foreground">{rf.reason}</div>
                            </div>
                            {rf.risk_category && (
                              <Badge
                                variant={
                                  rf.risk_category === "High"
                                    ? "high"
                                    : rf.risk_category === "Medium"
                                    ? "medium"
                                    : "low"
                                }
                              >
                                {rf.risk_category}
                              </Badge>
                            )}
                          </div>
                        ))}
                      </div>
                    </div>

                    <div className="space-y-2">
                      <div className="font-semibold text-foreground">Related Tests &amp; Dependents</div>
                      <div className="rounded-lg border border-border bg-muted/30 p-2.5 space-y-1.5">
                        <div className="text-[11px] font-medium text-muted-foreground">Related Tests</div>
                        {contextData.related_tests.length === 0 ? (
                          <div className="text-muted-foreground">No related tests detected.</div>
                        ) : (
                          contextData.related_tests.map((t) => (
                            <div key={t} className="font-mono text-foreground truncate">
                              {t}
                            </div>
                          ))
                        )}
                      </div>
                      <div className="rounded-lg border border-border bg-muted/30 p-2.5 space-y-1">
                        <div className="text-[11px] font-medium text-muted-foreground">Dependents (Blast Radius)</div>
                        {Object.entries(contextData.dependents).map(([f, info]) => (
                          <div key={f} className="flex items-center justify-between gap-2">
                            <span className="font-mono truncate text-foreground">{f}</span>
                            <Badge variant={info.total_impacted > 10 ? "medium" : "default"}>
                              {info.total_impacted} impacted
                            </Badge>
                          </div>
                        ))}
                      </div>
                    </div>

                    <div className="space-y-2">
                      <div className="font-semibold text-foreground">Coding Patterns &amp; Sources</div>
                      <div className="rounded-lg border border-border bg-muted/30 p-2.5 space-y-1.5">
                        {contextData.style_hints.length === 0 ? (
                          <div className="text-muted-foreground">No style hints extracted.</div>
                        ) : (
                          contextData.style_hints.map((h, i) => (
                            <div key={i} className="text-[11px] text-muted-foreground">
                              <span className="font-mono text-foreground">{String(h.file || "")}</span>:{" "}
                              {String(h.docstring_style || h.language || "")}
                            </div>
                          ))
                        )}
                      </div>
                      <div className="flex flex-wrap gap-1">
                        {contextData.sources.map((src, idx) => (
                          <span
                            key={idx}
                            className="px-2 py-0.5 rounded border border-border bg-muted font-mono text-[10px] text-foreground"
                          >
                            {src.file}:{src.lines}
                          </span>
                        ))}
                      </div>
                    </div>
                  </div>
                </CardContent>
              )}
            </Card>
          )}

          {/* Active Proposal, Diff Viewer, Validation & Review */}
          {activeProposal ? (
            <div className="space-y-6">
              {/* Diff & Proposal Summary Card */}
              <Card>
                <CardHeader>
                  <div>
                    <CardTitle className="flex flex-wrap items-center gap-2">
                      <FileDiff className="w-4 h-4 text-[var(--accent)]" />
                      <span>Proposal {activeProposal.proposal_id}</span>
                      <Badge variant={proposalStatusVariant(activeProposal.status)}>
                        {activeProposal.status}
                      </Badge>
                      <Badge variant="outline">rev {activeProposal.revision}</Badge>
                    </CardTitle>
                    <CardDescription className="mt-1">
                      {activeProposal.explanation || activeProposal.request}
                    </CardDescription>
                  </div>
                  <div className="flex flex-wrap items-center gap-2">
                    <Button variant="outline" size="sm" onClick={handleCopyDiff} disabled={!activeProposal.diff}>
                      {copiedDiff ? <Check className="w-3.5 h-3.5" /> : <Copy className="w-3.5 h-3.5" />}
                      {copiedDiff ? "Copied" : "Copy Diff"}
                    </Button>
                    <Button variant="primary" size="sm" onClick={handleValidate} loading={validating}>
                      <Play className="w-3.5 h-3.5" />
                      {validating ? "Running Checks..." : "Run Validation Checks"}
                    </Button>
                  </div>
                </CardHeader>
                <CardContent className="space-y-4">
                  <div className="flex flex-wrap items-center gap-2 text-xs">
                    <Badge variant="default">
                      +{activeProposal.diff_stats?.added_lines ?? 0} / -{activeProposal.diff_stats?.deleted_lines ?? 0} lines
                    </Badge>
                    <Badge variant="default">
                      {activeProposal.changed_files.length} file(s)
                    </Badge>
                    {activeProposal.provider_used && (
                      <Badge variant="outline">
                        {activeProposal.provider_used} · {activeProposal.model_used}
                      </Badge>
                    )}
                    {activeProposal.attempts.length > 0 && (
                      <Badge variant="outline">
                        {activeProposal.attempts.length} generation attempt(s)
                      </Badge>
                    )}
                  </div>

                  {activeProposal.assumptions.length > 0 && (
                    <div className="rounded-lg border border-border bg-muted/30 px-3 py-2 text-xs">
                      <span className="font-semibold text-foreground">Assumptions: </span>
                      <span className="text-muted-foreground">{activeProposal.assumptions.join(" · ")}</span>
                    </div>
                  )}

                  {editingDiff ? (
                    <div className="space-y-2">
                      <label htmlFor="edit-diff-box" className="text-xs font-medium text-foreground">
                        Edit Unified Diff (will re-check safety &amp; re-validate)
                      </label>
                      <textarea
                        id="edit-diff-box"
                        rows={14}
                        value={editedDiffText}
                        onChange={(e) => setEditedDiffText(e.target.value)}
                        className="w-full rounded-lg border border-border bg-[var(--bg-code)] p-3 font-mono text-xs text-foreground focus:outline-none focus:ring-2 focus:ring-[var(--accent)]"
                      />
                      <div className="flex items-center gap-2">
                        <Button variant="primary" size="sm" onClick={() => handleDecision("edit")} loading={deciding}>
                          Save Edit &amp; Revalidate
                        </Button>
                        <Button variant="ghost" size="sm" onClick={() => setEditingDiff(false)} disabled={deciding}>
                          Cancel
                        </Button>
                      </div>
                    </div>
                  ) : (
                    <UnifiedDiffViewer diff={activeProposal.diff} />
                  )}
                </CardContent>
              </Card>

              {/* Validation Checks Table */}
              <Card>
                <CardHeader>
                  <div>
                    <CardTitle>Validation Checks</CardTitle>
                    <CardDescription>
                      Isolated check results. Skipped checks report the exact reason; nothing is fabricated.
                    </CardDescription>
                  </div>
                  {report && (
                    <Badge variant={overallStatusVariant(report.overall_status)}>
                      {report.overall_status}
                    </Badge>
                  )}
                </CardHeader>
                <CardContent>
                  {!report ? (
                    <div className="text-xs text-muted-foreground py-4">
                      Click <span className="font-semibold text-foreground">Run Validation Checks</span> above to run patch apply, syntax, lint, static analysis, impact/risk delta, type check, and sandboxed tests.
                    </div>
                  ) : (
                    <Table>
                      <TableHeader>
                        <TableRow>
                          <TableHead>Check</TableHead>
                          <TableHead>Status</TableHead>
                          <TableHead>Duration</TableHead>
                          <TableHead>Summary / Reason</TableHead>
                          <TableHead className="text-right">Output</TableHead>
                        </TableRow>
                      </TableHeader>
                      <TableBody>
                        {report.checks.map((chk) => {
                          const isExpanded = Boolean(expandedChecks[chk.name]);
                          const hasOutput = Boolean(chk.raw_output_truncated || chk.reason);
                          return (
                            <React.Fragment key={chk.name}>
                              <TableRow>
                                <TableCell className="font-mono font-semibold text-foreground">
                                  {chk.name}
                                </TableCell>
                                <TableCell>
                                  <Badge variant={checkStatusVariant(chk.status)}>{chk.status}</Badge>
                                </TableCell>
                                <TableCell className="font-mono text-xs text-muted-foreground">
                                  {chk.duration_sec.toFixed(2)}s
                                </TableCell>
                                <TableCell className="text-xs text-foreground">
                                  <div>{chk.summary}</div>
                                  {chk.status === "skipped" && chk.reason && (
                                    <div className="text-[11px] text-muted-foreground mt-0.5">
                                      Reason: {chk.reason}
                                    </div>
                                  )}
                                </TableCell>
                                <TableCell className="text-right">
                                  {hasOutput && (
                                    <Button
                                      variant="ghost"
                                      size="sm"
                                      onClick={() =>
                                        setExpandedChecks((prev) => ({ ...prev, [chk.name]: !isExpanded }))
                                      }
                                    >
                                      {isExpanded ? "Hide" : "Details"}
                                    </Button>
                                  )}
                                </TableCell>
                              </TableRow>
                              {isExpanded && hasOutput && (
                                <TableRow>
                                  <TableCell colSpan={5} className="bg-[var(--bg-code)]">
                                    <pre className="text-[11px] font-mono text-foreground whitespace-pre-wrap break-words max-h-56 overflow-y-auto p-2">
                                      {chk.raw_output_truncated || chk.reason}
                                    </pre>
                                  </TableCell>
                                </TableRow>
                              )}
                            </React.Fragment>
                          );
                        })}
                      </TableBody>
                    </Table>
                  )}
                </CardContent>
              </Card>

              {/* Risk & Impact Delta Panel */}
              {report && (
                <Card>
                  <CardHeader>
                    <div>
                      <CardTitle>Risk, Impact &amp; Quality Delta</CardTitle>
                      <CardDescription>
                        Comparison of changed files before vs after applying the patch in the isolated workspace.
                      </CardDescription>
                    </div>
                  </CardHeader>
                  <CardContent className="space-y-4 text-xs">
                    <div className="grid grid-cols-1 md:grid-cols-2 gap-4">
                      <div className="space-y-2">
                        <div className="font-semibold text-foreground">Changed Files Risk &amp; Blast Radius</div>
                        {Object.entries(report.impact_delta.file_deltas || {}).map(([file, d]) => {
                          const blast = report.impact_delta.blast_radius?.[file];
                          return (
                            <div key={file} className="rounded-lg border border-border bg-muted/30 p-3 space-y-1">
                              <div className="font-mono font-semibold text-foreground">{file}</div>
                              <div className="text-muted-foreground">
                                Risk: <span className="font-mono text-foreground">{d.risk_before ?? "—"}</span> →{" "}
                                <span className="font-mono text-foreground">{d.risk_after ?? "—"}</span> ({d.risk_category_after || "—"}) ·
                                Max CC: <span className="font-mono text-foreground">{d.cc_max_before ?? "—"}</span> →{" "}
                                <span className="font-mono text-foreground">{d.cc_max_after ?? "—"}</span>
                              </div>
                              {blast && (
                                <div className="text-muted-foreground">
                                  Blast radius: <span className="font-semibold text-foreground">{blast.total_impacted}</span>{" "}
                                  ({blast.direct_count} direct, {blast.indirect_count} indirect)
                                </div>
                              )}
                            </div>
                          );
                        })}
                      </div>

                      <div className="space-y-2">
                        <div className="font-semibold text-foreground">Dependency &amp; Quality Findings</div>
                        <div className="rounded-lg border border-border bg-muted/30 p-3 space-y-1.5">
                          <div>
                            Added edges:{" "}
                            <span className="font-mono text-foreground">
                              {report.impact_delta.added_edges?.length ?? 0}
                            </span>{" "}
                            · Removed edges:{" "}
                            <span className="font-mono text-foreground">
                              {report.impact_delta.removed_edges?.length ?? 0}
                            </span>{" "}
                            · New cycles:{" "}
                            <span className="font-mono text-foreground">
                              {report.impact_delta.new_cycles?.length ?? 0}
                            </span>
                          </div>
                          <div>
                            New quality smells:{" "}
                            <span className="font-mono text-foreground">
                              {report.quality_delta.new_smells?.length ?? 0}
                            </span>{" "}
                            · Resolved smells:{" "}
                            <span className="font-mono text-foreground">
                              {report.quality_delta.resolved_smells?.length ?? 0}
                            </span>
                          </div>
                          {(report.quality_delta.new_smells || []).slice(0, 4).map((s, idx) => (
                            <div key={idx} className="text-[11px] text-[var(--risk-high)] font-mono">
                              [{s.severity}] {s.file}:{s.line} {s.type} — {s.reason}
                            </div>
                          ))}
                        </div>
                      </div>
                    </div>
                  </CardContent>
                </Card>
              )}

              {/* Developer Review Bar */}
              <Card>
                <CardHeader>
                  <div>
                    <CardTitle>Developer Review &amp; Decision</CardTitle>
                    <CardDescription>
                      Accept exports a `.patch` file and optional branch in a repository copy; original analyzed clones are never modified unless explicitly confirmed.
                    </CardDescription>
                  </div>
                </CardHeader>
                <CardContent className="space-y-4">
                  <div className="grid grid-cols-1 md:grid-cols-2 gap-3">
                    <Input
                      aria-label="Review note"
                      value={reviewNote}
                      onChange={(e) => setReviewNote(e.target.value)}
                      placeholder="Optional review note (logged with decision)..."
                      className="text-xs"
                    />
                    <div className="flex flex-wrap items-center gap-4 text-xs text-foreground">
                      <label className="inline-flex items-center gap-1.5 cursor-pointer">
                        <input
                          type="checkbox"
                          checked={createBranch}
                          onChange={(e) => setCreateBranch(e.target.checked)}
                          className="accent-[var(--accent)]"
                        />
                        Create local git branch in copy
                      </label>
                      <label className="inline-flex items-center gap-1.5 cursor-pointer text-[var(--risk-med)]">
                        <input
                          type="checkbox"
                          checked={applyToWorkingCopy}
                          onChange={(e) => setApplyToWorkingCopy(e.target.checked)}
                          className="accent-[var(--accent)]"
                        />
                        Apply to working copy (asks confirmation)
                      </label>
                    </div>
                  </div>

                  <div className="flex flex-wrap items-center gap-2.5">
                    <Button
                      variant="primary"
                      onClick={() => handleDecision("accept")}
                      loading={deciding}
                      disabled={activeProposal.status === "invalid"}
                    >
                      <CheckCircle2 className="w-3.5 h-3.5" />
                      Accept &amp; Export
                    </Button>
                    <Button
                      variant="outline"
                      onClick={() => {
                        if (!editingDiff) {
                          setEditedDiffText(activeProposal.diff || "");
                        }
                        setEditingDiff((v) => !v);
                      }}
                      disabled={deciding}
                    >
                      <Edit3 className="w-3.5 h-3.5" />
                      Edit Diff
                    </Button>
                    <Button
                      variant="outline"
                      onClick={() => handleDecision("reject")}
                      loading={deciding}
                    >
                      <XCircle className="w-3.5 h-3.5" />
                      Reject
                    </Button>
                  </div>

                  {acceptedDecision?.artifacts && (
                    <div className="rounded-lg border border-[var(--risk-low-border)] bg-[var(--risk-low-bg)] p-3 text-xs text-[var(--risk-low)] space-y-1 font-mono">
                      <div className="font-sans font-semibold flex items-center gap-1.5">
                        <GitBranch className="w-3.5 h-3.5" /> Exported Artifacts
                      </div>
                      <div>Patch: {String(acceptedDecision.artifacts.patch_file || "")}</div>
                      <div>Summary: {String(acceptedDecision.artifacts.summary_file || "")}</div>
                      {Boolean(acceptedDecision.artifacts.branch_name) && (
                        <div>
                          Branch copy: {String(acceptedDecision.artifacts.branch_name)} ({String(acceptedDecision.artifacts.commit_sha || "")}) at{" "}
                          {String(acceptedDecision.artifacts.branch_copy_dir || "")}
                        </div>
                      )}
                    </div>
                  )}
                </CardContent>
              </Card>
            </div>
          ) : (
            <EmptyState
              icon={<Info className="w-6 h-6" />}
              title="No code proposals yet"
              description="Describe a change request above and click Retrieve Context or Generate Proposal to inspect diffs and validation checks."
            />
          )}

          {/* Proposal & Decision History */}
          {proposals.length > 0 && (
            <Card>
              <CardHeader>
                <div>
                  <CardTitle className="flex items-center gap-2">
                    <History className="w-4 h-4 text-[var(--accent)]" />
                    Proposal History ({proposals.length})
                  </CardTitle>
                  <CardDescription>
                    Click any proposal to inspect its diff, validation report, revisions, and logged decisions.
                  </CardDescription>
                </div>
              </CardHeader>
              <CardContent>
                <Table>
                  <TableHeader>
                    <TableRow>
                      <TableHead>ID</TableHead>
                      <TableHead>Request</TableHead>
                      <TableHead>Status</TableHead>
                      <TableHead>Rev</TableHead>
                      <TableHead>Files</TableHead>
                      <TableHead>Validation</TableHead>
                    </TableRow>
                  </TableHeader>
                  <TableBody>
                    {proposals.map((p) => (
                      <TableRow
                        key={p.proposal_id}
                        onClick={() => {
                          setActiveProposal(p);
                          setEditingDiff(false);
                        }}
                        className={cn(
                          "cursor-pointer",
                          activeProposal?.proposal_id === p.proposal_id && "bg-[var(--accent-soft)]"
                        )}
                      >
                        <TableCell className="font-mono text-xs text-[var(--accent-text)]">
                          {p.proposal_id}
                        </TableCell>
                        <TableCell className="text-xs text-foreground max-w-md truncate">
                          {p.request}
                        </TableCell>
                        <TableCell>
                          <Badge variant={proposalStatusVariant(p.status)}>{p.status}</Badge>
                        </TableCell>
                        <TableCell className="font-mono text-xs">r{p.revision}</TableCell>
                        <TableCell className="font-mono text-xs text-muted-foreground">
                          {p.changed_files.length}
                        </TableCell>
                        <TableCell className="text-xs text-muted-foreground">
                          {p.validation ? p.validation.overall_status : "Not run"}
                        </TableCell>
                      </TableRow>
                    ))}
                  </TableBody>
                </Table>
              </CardContent>
            </Card>
          )}
        </>
      )}
    </div>
  );
}
