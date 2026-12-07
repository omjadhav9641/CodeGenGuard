"use client";

import React, { Suspense, useCallback, useEffect, useMemo, useState } from "react";
import Link from "next/link";
import { useParams } from "next/navigation";
import {
  AlertTriangle,
  ArrowDown,
  ArrowUp,
  Bug,
  ExternalLink,
  FileCode,
  Flame,
  GitCommit,
  HelpCircle,
  Layers,
  RefreshCw,
  Search,
  Users,
  Zap,
} from "lucide-react";
import RepoNav from "@/components/RepoNav";
import { ApiError, FileRisk, getApiBaseUrl, getRepoFiles } from "@/lib/api";
import { cn } from "@/lib/cn";
import {
  Badge,
  Button,
  Card,
  CardContent,
  Drawer,
  EmptyState,
  Input,
  riskToBadgeVariant,
  SkeletonCard,
  SkeletonTable,
  StatCard,
  Table,
  TableBody,
  TableCell,
  TableHead,
  TableHeader,
  TableRow,
  Tabs,
  Tooltip,
} from "@/components/ui";

type SortField =
  | "risk_score"
  | "file"
  | "cc_max"
  | "churn"
  | "in_degree"
  | "bug_fix_commits"
  | "contributor_count";

function FactorMiniBar({ file }: { file: FileRisk }) {
  const f = file.risk_factors;
  if (!f) return null;
  const total = Math.max(file.risk_score, 0.0001);
  const segs = [
    { key: "complexity", val: f.complexity?.impact || 0, color: "bg-[var(--chart-2)]", label: "Complexity" },
    { key: "churn", val: f.churn?.impact || 0, color: "bg-[var(--chart-3)]", label: "Churn" },
    { key: "dependents", val: f.dependents?.impact || 0, color: "bg-[var(--chart-5)]", label: "Dependents" },
    { key: "bugs", val: f.bug_fix_commits?.impact || 0, color: "bg-[var(--chart-4)]", label: "Bug fixes" },
    { key: "contrib", val: f.contributors?.impact || 0, color: "bg-[var(--chart-1)]", label: "Contributors" },
  ];

  return (
    <div
      className="w-24 h-1.5 rounded-full bg-muted overflow-hidden flex border border-border"
      title={segs.map((s) => `${s.label}: +${s.val.toFixed(3)}`).join(" | ")}
    >
      {segs.map((s) => (
        <div
          key={s.key}
          className={s.color}
          style={{ width: `${Math.min(100, (s.val / total) * 100)}%` }}
        />
      ))}
    </div>
  );
}

function RepoRiskContent() {
  const params = useParams();
  const repoId = Array.isArray(params?.id) ? params.id[0] : (params?.id as string);

  const [files, setFiles] = useState<FileRisk[]>([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [errorUrl, setErrorUrl] = useState<string | null>(null);

  const [search, setSearch] = useState("");
  const [categoryFilter, setCategoryFilter] = useState<"ALL" | "High" | "Medium" | "Low">("ALL");
  const [sortField, setSortField] = useState<SortField>("risk_score");
  const [sortAsc, setSortAsc] = useState(false);

  const [selectedFile, setSelectedFile] = useState<FileRisk | null>(null);

  const [refreshTick, setRefreshTick] = useState(0);

  const loadFiles = useCallback(() => {
    setLoading(true);
    setError(null);
    setErrorUrl(null);
    setRefreshTick((t) => t + 1);
  }, []);

  useEffect(() => {
    if (!repoId) return;
    let cancelled = false;
    getRepoFiles(repoId)
      .then((data) => {
        if (cancelled) return;
        setFiles(data);
        setError(null);
      })
      .catch((err: unknown) => {
        if (cancelled) return;
        if (err instanceof ApiError) {
          setError(err.message);
          setErrorUrl(err.apiUrl);
        } else {
          setError("Failed to fetch repository files.");
          setErrorUrl(`${getApiBaseUrl()}/repos/${repoId}/files`);
        }
      })
      .finally(() => {
        if (!cancelled) setLoading(false);
      });
    return () => {
      cancelled = true;
    };
  }, [repoId, refreshTick]);

  const handleSort = (field: SortField) => {
    if (sortField === field) {
      setSortAsc((prev) => !prev);
    } else {
      setSortField(field);
      setSortAsc(field === "file");
    }
  };

  const filteredAndSortedFiles = useMemo(() => {
    return files
      .filter((f) => {
        const matchesSearch = f.file.toLowerCase().includes(search.toLowerCase());
        const matchesCategory =
          categoryFilter === "ALL" ? true : f.risk_category === categoryFilter;
        return matchesSearch && matchesCategory;
      })
      .sort((a, b) => {
        if (sortField === "file") {
          return sortAsc ? a.file.localeCompare(b.file) : b.file.localeCompare(a.file);
        }
        const valA = Number(a[sortField] ?? 0);
        const valB = Number(b[sortField] ?? 0);
        return sortAsc ? valA - valB : valB - valA;
      });
  }, [files, search, categoryFilter, sortField, sortAsc]);

  const stats = useMemo(() => {
    const total = files.length;
    const high = files.filter((f) => f.risk_category === "High").length;
    const medium = files.filter((f) => f.risk_category === "Medium").length;
    const low = files.filter((f) => f.risk_category === "Low").length;
    const avgCC =
      total > 0 ? (files.reduce((acc, f) => acc + (f.cc_max || 0), 0) / total).toFixed(1) : "0.0";
    return { total, high, medium, low, avgCC };
  }, [files]);

  const renderSortIcon = (field: SortField) => {
    if (sortField !== field) return null;
    return sortAsc ? (
      <ArrowUp className="w-3 h-3 text-[var(--accent)]" />
    ) : (
      <ArrowDown className="w-3 h-3 text-[var(--accent)]" />
    );
  };

  const singleCommitHint =
    selectedFile &&
    (selectedFile.commit_count <= 1 ||
      (selectedFile.loc > 0 && selectedFile.churn === selectedFile.loc));

  return (
    <div className="space-y-6">
      <RepoNav repoId={repoId} active="risk" />

      <div className="flex flex-wrap items-center justify-between gap-3">
        <div>
          <h1 className="text-2xl font-bold text-foreground tracking-tight flex items-center gap-2.5">
            <span>Heuristic Risk Analysis</span>
            <Tooltip content="Score = 0.30*Complexity + 0.25*Churn + 0.20*Dependents + 0.15*BugFixes + 0.10*Contributors (min-max normalized per repository)." />
          </h1>
          <p className="text-xs text-muted-foreground mt-0.5">
            Click any file row to open its factor-by-factor risk explanation drawer.
          </p>
        </div>
        <Link href={`/repos/${encodeURIComponent(repoId)}/graph`} className="no-print">
          <Button variant="primary" size="sm">
            <Layers className="w-3.5 h-3.5" /> Dependency Graph
          </Button>
        </Link>
      </div>

      {error && (
        <Card className="border-[var(--risk-high-border)] bg-[var(--risk-high-bg)]">
          <CardContent className="p-4 flex items-start gap-3 text-xs text-[var(--risk-high)]">
            <AlertTriangle className="w-5 h-5 shrink-0 mt-0.5" />
            <div className="space-y-1.5 flex-1">
              <div className="font-semibold">Failed to load repository files</div>
              <p>{error}</p>
              {errorUrl && (
                <p className="font-mono bg-card/70 px-2 py-1 rounded border border-[var(--risk-high-border)] inline-block">
                  Target URL: {errorUrl}
                </p>
              )}
              <div>
                <Button size="sm" variant="outline" onClick={loadFiles}>
                  <RefreshCw className="w-3 h-3" /> Retry
                </Button>
              </div>
            </div>
          </CardContent>
        </Card>
      )}

      {loading ? (
        <div className="space-y-6">
          <div className="grid grid-cols-2 sm:grid-cols-5 gap-3">
            <SkeletonCard />
            <SkeletonCard />
            <SkeletonCard />
            <SkeletonCard />
            <SkeletonCard />
          </div>
          <SkeletonTable rows={8} />
        </div>
      ) : (
        <>
          <div className="grid grid-cols-2 sm:grid-cols-5 gap-3">
            <StatCard label="Total Files" value={stats.total} />
            <StatCard
              label="High Risk"
              value={stats.high}
              tone={stats.high > 0 ? "high" : "low"}
              subtext={stats.high === 0 ? "No file reached 0.66" : "Score >= 0.66"}
            />
            <StatCard label="Medium Risk" value={stats.medium} tone="medium" subtext="0.33 - 0.65" />
            <StatCard label="Low Risk" value={stats.low} tone="low" subtext="Score < 0.33" />
            <StatCard label="Avg Max CC" value={stats.avgCC} tone="accent" />
          </div>

          {/* Controls */}
          <div className="flex flex-col sm:flex-row items-stretch sm:items-center justify-between gap-3">
            <div className="w-full sm:w-80">
              <Input
                placeholder="Filter files by path..."
                value={search}
                onChange={(e) => setSearch(e.target.value)}
                leftIcon={<Search className="w-4 h-4" />}
                className="font-mono"
              />
            </div>

            <Tabs
              value={categoryFilter}
              onChange={setCategoryFilter}
              options={[
                { value: "ALL", label: "All", count: stats.total },
                { value: "High", label: "High", count: stats.high },
                { value: "Medium", label: "Medium", count: stats.medium },
                { value: "Low", label: "Low", count: stats.low },
              ]}
            />
          </div>

          {/* Risk Table */}
          <Card className="overflow-hidden">
            {filteredAndSortedFiles.length === 0 ? (
              <CardContent className="p-6">
                <EmptyState
                  icon={<FileCode className="w-5 h-5" />}
                  title="No files matched your filters"
                  description="Clear your search text or select All risk levels to inspect every Python file."
                  action={
                    <Button
                      size="sm"
                      variant="secondary"
                      onClick={() => {
                        setSearch("");
                        setCategoryFilter("ALL");
                      }}
                    >
                      Reset Filters
                    </Button>
                  }
                />
              </CardContent>
            ) : (
              <Table>
                <TableHeader>
                  <TableRow className="hover:bg-transparent">
                    <TableHead
                      onClick={() => handleSort("file")}
                      className="cursor-pointer select-none hover:text-foreground"
                    >
                      <span className="inline-flex items-center gap-1">
                        File Path {renderSortIcon("file")}
                      </span>
                    </TableHead>
                    <TableHead
                      onClick={() => handleSort("risk_score")}
                      className="cursor-pointer select-none text-right hover:text-foreground"
                    >
                      <span className="inline-flex items-center justify-end gap-1">
                        Risk & Breakdown {renderSortIcon("risk_score")}
                      </span>
                    </TableHead>
                    <TableHead
                      onClick={() => handleSort("cc_max")}
                      className="cursor-pointer select-none text-right hidden sm:table-cell hover:text-foreground"
                    >
                      <span className="inline-flex items-center justify-end gap-1">
                        Max CC {renderSortIcon("cc_max")}
                      </span>
                    </TableHead>
                    <TableHead
                      onClick={() => handleSort("churn")}
                      className="cursor-pointer select-none text-right hidden md:table-cell hover:text-foreground"
                    >
                      <span className="inline-flex items-center justify-end gap-1">
                        Churn {renderSortIcon("churn")}
                      </span>
                    </TableHead>
                    <TableHead
                      onClick={() => handleSort("in_degree")}
                      className="cursor-pointer select-none text-right hidden lg:table-cell hover:text-foreground"
                    >
                      <span className="inline-flex items-center justify-end gap-1">
                        Dependents {renderSortIcon("in_degree")}
                      </span>
                    </TableHead>
                    <TableHead
                      onClick={() => handleSort("bug_fix_commits")}
                      className="cursor-pointer select-none text-right hidden lg:table-cell hover:text-foreground"
                    >
                      <span className="inline-flex items-center justify-end gap-1">
                        Bug Fixes {renderSortIcon("bug_fix_commits")}
                      </span>
                    </TableHead>
                  </TableRow>
                </TableHeader>
                <TableBody className="font-mono">
                  {filteredAndSortedFiles.map((f) => {
                    const isSelected = selectedFile?.file === f.file;
                    return (
                      <TableRow
                        key={f.file}
                        onClick={() => setSelectedFile(f)}
                        className={cn(
                          "cursor-pointer",
                          isSelected && "bg-[var(--accent-soft)]"
                        )}
                      >
                        <TableCell>
                          <div className="flex items-center gap-2">
                            <FileCode className="w-3.5 h-3.5 text-muted-foreground shrink-0" />
                            <span
                              className="truncate max-w-[200px] sm:max-w-[300px] text-foreground"
                              title={f.file}
                            >
                              {f.file}
                            </span>
                          </div>
                        </TableCell>
                        <TableCell className="text-right">
                          <div className="inline-flex flex-col items-end gap-1">
                            <div className="flex items-center gap-2">
                              <Badge variant={riskToBadgeVariant(f.risk_category)}>
                                {f.risk_category}
                              </Badge>
                              <span className="font-bold text-foreground">
                                {f.risk_score.toFixed(3)}
                              </span>
                            </div>
                            <FactorMiniBar file={f} />
                          </div>
                        </TableCell>
                        <TableCell className="text-right hidden sm:table-cell">
                          <span className="text-foreground">{f.cc_max}</span>
                          <span className="text-[10px] text-muted-foreground ml-1">
                            (avg {f.cc_avg})
                          </span>
                        </TableCell>
                        <TableCell className="text-right hidden md:table-cell text-muted-foreground">
                          {f.churn.toLocaleString()}
                        </TableCell>
                        <TableCell className="text-right hidden lg:table-cell text-muted-foreground">
                          {f.in_degree}
                        </TableCell>
                        <TableCell className="text-right hidden lg:table-cell text-muted-foreground">
                          {f.bug_fix_commits}
                        </TableCell>
                      </TableRow>
                    );
                  })}
                </TableBody>
              </Table>
            )}
          </Card>
        </>
      )}

      {/* Slide-over Explanation Drawer */}
      <Drawer
        open={Boolean(selectedFile)}
        onClose={() => setSelectedFile(null)}
        subtitle="Why is this file risky?"
        title={selectedFile?.file}
      >
        {selectedFile && (
          <div className="space-y-5">
            <div className="flex items-center justify-between gap-2">
              <div className="flex items-baseline gap-2">
                <span className="text-3xl font-extrabold font-mono text-foreground">
                  {selectedFile.risk_score.toFixed(4)}
                </span>
                <span className="text-xs text-muted-foreground">/ 1.0000</span>
              </div>
              <Badge variant={riskToBadgeVariant(selectedFile.risk_category)}>
                {selectedFile.risk_category} Risk
              </Badge>
            </div>

            {singleCommitHint && (
              <div className="p-3 rounded-xl bg-[var(--risk-med-bg)] border border-[var(--risk-med-border)] text-xs text-[var(--risk-medium)]">
                <strong>Limited history:</strong> This file has {selectedFile.commit_count} commit(s) recorded
                {selectedFile.churn === selectedFile.loc ? " (churn equals initial LOC)" : ""}, so churn-based signals are less informative.
              </div>
            )}

            <div className="p-3.5 rounded-xl bg-muted border border-border space-y-1.5">
              <div className="text-[11px] font-semibold uppercase tracking-wider text-[var(--accent-text)] flex items-center gap-1.5">
                <HelpCircle className="w-3.5 h-3.5" /> Plain-Language Explanation
              </div>
              <p className="text-xs text-foreground leading-relaxed">{selectedFile.explanation}</p>
            </div>

            <div className="space-y-3.5">
              <div className="text-xs font-semibold uppercase tracking-wider text-muted-foreground">
                Individual Factor Breakdown (Normalized 0..1)
              </div>

              {[
                {
                  label: "Complexity (Max CC)",
                  weight: "30%",
                  raw: `${selectedFile.cc_max} max CC`,
                  factor: selectedFile.risk_factors?.complexity,
                  barColor: "bg-[var(--chart-2)]",
                  icon: <FileCode className="w-3.5 h-3.5 text-[var(--chart-2)]" />,
                },
                {
                  label: "Code Churn (Added + Deleted)",
                  weight: "25%",
                  raw: `${selectedFile.churn.toLocaleString()} lines`,
                  factor: selectedFile.risk_factors?.churn,
                  barColor: "bg-[var(--chart-3)]",
                  icon: <Flame className="w-3.5 h-3.5 text-[var(--chart-3)]" />,
                },
                {
                  label: "Dependents (Fan-In)",
                  weight: "20%",
                  raw: `${selectedFile.in_degree} files`,
                  factor: selectedFile.risk_factors?.dependents,
                  barColor: "bg-[var(--chart-5)]",
                  icon: <Layers className="w-3.5 h-3.5 text-[var(--chart-5)]" />,
                },
                {
                  label: "Bug-Fix Commits",
                  weight: "15%",
                  raw: `${selectedFile.bug_fix_commits} commits`,
                  factor: selectedFile.risk_factors?.bug_fix_commits,
                  barColor: "bg-[var(--chart-4)]",
                  icon: <Bug className="w-3.5 h-3.5 text-[var(--chart-4)]" />,
                },
                {
                  label: "Contributors",
                  weight: "10%",
                  raw: `${selectedFile.contributor_count} authors`,
                  factor: selectedFile.risk_factors?.contributors,
                  barColor: "bg-[var(--chart-1)]",
                  icon: <Users className="w-3.5 h-3.5 text-[var(--chart-1)]" />,
                },
              ].map((item) => {
                const norm = item.factor?.normalized ?? 0;
                const impact = item.factor?.impact ?? 0;
                return (
                  <div key={item.label} className="space-y-1 text-xs">
                    <div className="flex items-center justify-between text-foreground">
                      <span className="flex items-center gap-1.5 font-medium">
                        {item.icon} {item.label}
                      </span>
                      <span className="font-mono text-muted-foreground">
                        {item.raw} ({(norm * 100).toFixed(0)}%)
                      </span>
                    </div>
                    <div className="h-2 rounded-full bg-muted overflow-hidden border border-border">
                      <div
                        className={cn("h-full rounded-full transition-all", item.barColor)}
                        style={{ width: `${Math.min(100, Math.max(2, norm * 100))}%` }}
                      />
                    </div>
                    <div className="text-[10px] text-muted-foreground flex justify-between">
                      <span>Weight: {item.weight}</span>
                      <span className="font-mono">Impact: +{impact.toFixed(3)}</span>
                    </div>
                  </div>
                );
              })}
            </div>

            <div className="grid grid-cols-3 gap-2 pt-2 border-t border-border text-center text-xs">
              <div className="p-2.5 rounded-lg bg-muted border border-border">
                <div className="text-[10px] text-muted-foreground">LOC</div>
                <div className="font-mono font-semibold text-foreground">{selectedFile.loc}</div>
              </div>
              <div className="p-2.5 rounded-lg bg-muted border border-border">
                <div className="text-[10px] text-muted-foreground">Commits</div>
                <div className="font-mono font-semibold text-foreground flex items-center justify-center gap-1">
                  <GitCommit className="w-3 h-3" /> {selectedFile.commit_count}
                </div>
              </div>
              <div className="p-2.5 rounded-lg bg-muted border border-border">
                <div className="text-[10px] text-muted-foreground">PageRank</div>
                <div className="font-mono font-semibold text-foreground">
                  {selectedFile.pagerank.toFixed(4)}
                </div>
              </div>
            </div>

            <div className="flex flex-col gap-2 pt-2">
              <Link
                href={`/repos/${encodeURIComponent(repoId)}/impact?file=${encodeURIComponent(selectedFile.file)}`}
              >
                <Button variant="primary" className="w-full">
                  <Zap className="w-3.5 h-3.5" /> Inspect Change Impact Tree
                </Button>
              </Link>
              <Link
                href={`/repos/${encodeURIComponent(repoId)}/graph?file=${encodeURIComponent(selectedFile.file)}`}
              >
                <Button variant="outline" className="w-full">
                  <ExternalLink className="w-3.5 h-3.5" /> Highlight in Dependency Graph
                </Button>
              </Link>
            </div>
          </div>
        )}
      </Drawer>
    </div>
  );
}

export default function RepoRiskPage() {
  return (
    <Suspense
      fallback={
        <div className="space-y-4">
          <div className="grid grid-cols-2 sm:grid-cols-5 gap-3">
            <SkeletonCard />
            <SkeletonCard />
            <SkeletonCard />
            <SkeletonCard />
            <SkeletonCard />
          </div>
          <SkeletonTable rows={8} />
        </div>
      }
    >
      <RepoRiskContent />
    </Suspense>
  );
}
