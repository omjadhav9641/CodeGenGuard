"use client";

import React, { Suspense, useCallback, useEffect, useMemo, useState } from "react";
import Link from "next/link";
import { useParams } from "next/navigation";
import { AlertTriangle, FileWarning, Info, RefreshCw, Search } from "lucide-react";
import RepoNav from "@/components/RepoNav";
import {
  ApiError,
  getApiBaseUrl,
  getRepoQuality,
  QualitySmell,
  RepoQualityReport,
} from "@/lib/api";
import {
  Badge,
  Button,
  Card,
  CardContent,
  CardHeader,
  CardTitle,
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

function RepoQualityContent() {
  const params = useParams();
  const repoId = Array.isArray(params?.id) ? params.id[0] : (params?.id as string);

  const [report, setReport] = useState<RepoQualityReport | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [errorUrl, setErrorUrl] = useState<string | null>(null);

  const [severityFilter, setSeverityFilter] = useState<"ALL" | "High" | "Medium" | "Low">("ALL");
  const [typeFilter, setTypeFilter] = useState<string>("ALL");
  const [search, setSearch] = useState("");

  const [refreshTick, setRefreshTick] = useState(0);

  const loadQuality = useCallback(() => {
    setLoading(true);
    setError(null);
    setErrorUrl(null);
    setRefreshTick((t) => t + 1);
  }, []);

  useEffect(() => {
    if (!repoId) return;
    let cancelled = false;
    getRepoQuality(repoId)
      .then((data) => {
        if (cancelled) return;
        setReport(data);
        setError(null);
      })
      .catch((err: unknown) => {
        if (cancelled) return;
        if (err instanceof ApiError) {
          setError(err.message);
          setErrorUrl(err.apiUrl);
        } else {
          setError("Failed to load code quality indicators.");
          setErrorUrl(`${getApiBaseUrl()}/repos/${repoId}/quality`);
        }
      })
      .finally(() => {
        if (!cancelled) setLoading(false);
      });
    return () => {
      cancelled = true;
    };
  }, [repoId, refreshTick]);

  const allSmells = useMemo(() => {
    if (!report) return [];
    const items: (QualitySmell & { tech_debt_score: number })[] = [];
    for (const f of report.files) {
      for (const s of f.smells) {
        items.push({ ...s, tech_debt_score: f.tech_debt_score });
      }
    }
    const order = { High: 0, Medium: 1, Low: 2 };
    return items.sort(
      (a, b) =>
        (order[a.severity] ?? 3) - (order[b.severity] ?? 3) ||
        b.tech_debt_score - a.tech_debt_score ||
        a.file.localeCompare(b.file)
    );
  }, [report]);

  const smellTypes = useMemo(() => {
    if (!report) return [];
    return Object.keys(report.summary.smell_type_counts || {}).sort();
  }, [report]);

  const filteredSmells = useMemo(() => {
    return allSmells.filter((s) => {
      if (severityFilter !== "ALL" && s.severity !== severityFilter) return false;
      if (typeFilter !== "ALL" && s.type !== typeFilter) return false;
      if (search.trim()) {
        const q = search.toLowerCase();
        const hay = `${s.file} ${s.symbol || ""} ${s.reason} ${s.type}`.toLowerCase();
        if (!hay.includes(q)) return false;
      }
      return true;
    });
  }, [allSmells, severityFilter, typeFilter, search]);

  return (
    <div className="space-y-6">
      <RepoNav repoId={repoId} active="quality" />

      <div>
        <h1 className="text-2xl font-bold text-foreground tracking-tight flex items-center gap-2">
          <span>Code Quality & Technical Debt</span>
          <Tooltip content="Rule-based AST quality audit covering function length, class size, complexity, parameters, nesting depth, circular imports, duplicate 6-line windows, and docstring coverage." />
        </h1>
        <p className="text-xs text-muted-foreground mt-0.5">
          Filter detected code smells by severity, rule type, or file path.
        </p>
      </div>

      {error && (
        <Card className="border-[var(--risk-high-border)] bg-[var(--risk-high-bg)]">
          <CardContent className="p-4 flex items-start gap-3 text-xs text-[var(--risk-high)]">
            <AlertTriangle className="w-5 h-5 shrink-0 mt-0.5" />
            <div className="space-y-1.5 flex-1">
              <div className="font-semibold">Failed to load code quality report</div>
              <p>{error}</p>
              {errorUrl && (
                <p className="font-mono bg-card/70 px-2 py-1 rounded border border-[var(--risk-high-border)] inline-block">
                  Target URL: {errorUrl}
                </p>
              )}
              <div>
                <Button size="sm" variant="outline" onClick={loadQuality}>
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
      ) : !report ? (
        <EmptyState
          icon={<FileWarning className="w-5 h-5" />}
          title="No quality report available"
          description="Analyze this repository first to compute AST smells and technical debt scores."
          action={
            <Link href="/">
              <Button variant="primary" size="sm">
                Go to Home
              </Button>
            </Link>
          }
        />
      ) : (
        <>
          <div className="grid grid-cols-2 sm:grid-cols-5 gap-3">
            <StatCard label="Total Smells" value={report.summary.total_smells} />
            <StatCard
              label="High Severity"
              value={report.summary.severity_counts.High || 0}
              tone="high"
            />
            <StatCard
              label="Medium Severity"
              value={report.summary.severity_counts.Medium || 0}
              tone="medium"
            />
            <StatCard
              label="Avg Debt Indicator"
              value={`${report.summary.avg_tech_debt_score}/100`}
              tone="accent"
              tooltip="Deterministic 0..100 rule-based indicator (not hours of debt)."
            />
            <StatCard
              label="Duplicate Clusters"
              value={report.summary.duplicate_clusters}
              tooltip="Normalized 6-line code windows appearing 2+ times across the repo."
            />
          </div>

          <Card className="bg-muted/70">
            <CardContent className="p-3.5 text-xs text-muted-foreground flex items-start gap-2.5">
              <Info className="w-4 h-4 text-[var(--accent)] shrink-0 mt-0.5" />
              <div>
                <span className="font-semibold text-foreground">Debt Formula: </span>
                <span>{report.scoring_formula}</span>
              </div>
            </CardContent>
          </Card>

          {/* Filters */}
          <div className="flex flex-col lg:flex-row items-stretch lg:items-center justify-between gap-3">
            <div className="w-full lg:max-w-md">
              <Input
                placeholder="Filter by file, symbol, or reason..."
                value={search}
                onChange={(e) => setSearch(e.target.value)}
                leftIcon={<Search className="w-4 h-4" />}
                className="font-mono"
              />
            </div>

            <div className="flex flex-wrap items-center gap-2.5">
              <Tabs
                value={severityFilter}
                onChange={setSeverityFilter}
                options={[
                  { value: "ALL", label: "All", count: allSmells.length },
                  { value: "High", label: "High", count: report.summary.severity_counts.High || 0 },
                  { value: "Medium", label: "Medium", count: report.summary.severity_counts.Medium || 0 },
                  { value: "Low", label: "Low", count: report.summary.severity_counts.Low || 0 },
                ]}
              />

              <select
                aria-label="Filter by smell type"
                value={typeFilter}
                onChange={(e) => setTypeFilter(e.target.value)}
                className="h-9 px-3 rounded-lg bg-card border border-border text-xs text-foreground focus:outline-none focus:ring-2 focus:ring-[var(--accent)]"
              >
                <option value="ALL">All Smell Types</option>
                {smellTypes.map((t) => (
                  <option key={t} value={t}>
                    {t} ({report.summary.smell_type_counts[t]})
                  </option>
                ))}
              </select>
            </div>
          </div>

          {/* Smells Table */}
          <Card className="overflow-hidden">
            <CardHeader>
              <CardTitle className="flex items-center gap-2">
                <FileWarning className="w-4 h-4 text-[var(--risk-medium)]" />
                Detected Code Smells
              </CardTitle>
              <span className="text-xs font-mono text-muted-foreground">
                Showing {filteredSmells.length} of {allSmells.length}
              </span>
            </CardHeader>

            {filteredSmells.length === 0 ? (
              <CardContent className="p-6">
                <EmptyState
                  icon={<FileWarning className="w-5 h-5" />}
                  title="No smells matched your filters"
                  description="Reset the severity, type, or file search filters to inspect all quality findings."
                  action={
                    <Button
                      size="sm"
                      variant="secondary"
                      onClick={() => {
                        setSeverityFilter("ALL");
                        setTypeFilter("ALL");
                        setSearch("");
                      }}
                    >
                      Reset Filters
                    </Button>
                  }
                />
              </CardContent>
            ) : (
              <>
                <Table>
                  <TableHeader>
                    <TableRow className="hover:bg-transparent">
                      <TableHead>Severity</TableHead>
                      <TableHead>Smell Type</TableHead>
                      <TableHead>File & Line</TableHead>
                      <TableHead>Symbol</TableHead>
                      <TableHead>Reason</TableHead>
                    </TableRow>
                  </TableHeader>
                  <TableBody>
                    {filteredSmells.slice(0, 250).map((s, idx) => (
                      <TableRow key={`${s.file}-${s.type}-${s.line}-${idx}`}>
                        <TableCell className="whitespace-nowrap">
                          <Badge variant={riskToBadgeVariant(s.severity)}>{s.severity}</Badge>
                        </TableCell>
                        <TableCell className="font-mono text-foreground whitespace-nowrap">
                          {s.type}
                        </TableCell>
                        <TableCell className="font-mono text-[var(--accent-text)] whitespace-nowrap">
                          {s.file}:{s.line}
                          {s.end_line && s.end_line !== s.line ? `-${s.end_line}` : ""}
                        </TableCell>
                        <TableCell className="font-mono text-muted-foreground whitespace-nowrap">
                          {s.symbol || "—"}
                        </TableCell>
                        <TableCell className="text-foreground">{s.reason}</TableCell>
                      </TableRow>
                    ))}
                  </TableBody>
                </Table>
                {filteredSmells.length > 250 && (
                  <div className="px-4 py-2.5 text-[11px] text-muted-foreground border-t border-border">
                    Showing first 250 smells. Narrow your filter to inspect specific files or types.
                  </div>
                )}
              </>
            )}
          </Card>
        </>
      )}
    </div>
  );
}

export default function RepoQualityPage() {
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
      <RepoQualityContent />
    </Suspense>
  );
}
