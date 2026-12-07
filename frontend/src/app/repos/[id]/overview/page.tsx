"use client";

import React, { Suspense, useCallback, useEffect, useMemo, useState } from "react";
import Link from "next/link";
import { useParams } from "next/navigation";
import {
  AlertTriangle,
  Code2,
  FileCode,
  GitCommit,
  Layers,
  Printer,
  RefreshCw,
  ShieldAlert,
  Users,
} from "lucide-react";
import {
  Area,
  AreaChart,
  Bar,
  BarChart,
  CartesianGrid,
  Cell,
  ResponsiveContainer,
  Tooltip as RechartsTooltip,
  XAxis,
  YAxis,
} from "recharts";
import RepoNav from "@/components/RepoNav";
import {
  ApiError,
  FileRisk,
  getApiBaseUrl,
  getRepoFiles,
  getRepoOverview,
  RepoOverview,
} from "@/lib/api";
import { useThemePalette } from "@/lib/useThemeColors";
import {
  Badge,
  Button,
  Card,
  CardContent,
  CardDescription,
  CardHeader,
  CardTitle,
  EmptyState,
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
  Tooltip,
} from "@/components/ui";

function RepoOverviewContent() {
  const params = useParams();
  const repoId = Array.isArray(params?.id) ? params.id[0] : (params?.id as string);
  const palette = useThemePalette();

  const [overview, setOverview] = useState<RepoOverview | null>(null);
  const [files, setFiles] = useState<FileRisk[]>([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [errorUrl, setErrorUrl] = useState<string | null>(null);

  const [refreshTick, setRefreshTick] = useState(0);

  const loadData = useCallback(() => {
    setLoading(true);
    setError(null);
    setErrorUrl(null);
    setRefreshTick((t) => t + 1);
  }, []);

  useEffect(() => {
    if (!repoId) return;
    let cancelled = false;
    Promise.all([getRepoOverview(repoId), getRepoFiles(repoId)])
      .then(([ov, allFiles]) => {
        if (cancelled) return;
        setOverview(ov);
        setFiles(allFiles);
        setError(null);
      })
      .catch((err: unknown) => {
        if (cancelled) return;
        if (err instanceof ApiError) {
          setError(err.message);
          setErrorUrl(err.apiUrl);
        } else {
          setError("Failed to load repository overview.");
          setErrorUrl(`${getApiBaseUrl()}/repos/${repoId}/overview`);
        }
      })
      .finally(() => {
        if (!cancelled) setLoading(false);
      });
    return () => {
      cancelled = true;
    };
  }, [repoId, refreshTick]);

  const peakContributors = useMemo(() => {
    if (files.length === 0) return 0;
    return Math.max(...files.map((f) => f.contributor_count || 0));
  }, [files]);

  const top10Risky = useMemo(() => {
    if (files.length > 0) return files.slice(0, 10);
    return overview?.top_risky_files || [];
  }, [files, overview]);

  const chartColors = [palette.chart1, palette.chart2, palette.chart3, palette.chart4];
  const commitMonths = overview?.commits_over_time || [];
  const limitedHistory = commitMonths.length <= 1;

  return (
    <div className="space-y-6">
      <RepoNav repoId={repoId} active="overview" />

      <div className="flex flex-wrap items-center justify-between gap-3">
        <div>
          <h1 className="text-2xl font-bold text-foreground font-mono tracking-tight">
            {repoId}
          </h1>
          <p className="text-xs text-muted-foreground mt-0.5">
            Repository summary, complexity profile, commit timeline, and top 10 highest-risk files.
          </p>
        </div>
        <div className="flex items-center gap-2 no-print">
          <Button variant="outline" size="sm" onClick={() => window.print()}>
            <Printer className="w-3.5 h-3.5" /> Export Report
          </Button>
          <Link href={`/repos/${encodeURIComponent(repoId)}`}>
            <Button variant="primary" size="sm">
              View Full Risk Table
            </Button>
          </Link>
        </div>
      </div>

      {error && (
        <Card className="border-[var(--risk-high-border)] bg-[var(--risk-high-bg)]">
          <CardContent className="p-4 flex items-start gap-3 text-xs text-[var(--risk-high)]">
            <AlertTriangle className="w-5 h-5 shrink-0 mt-0.5" />
            <div className="space-y-1.5 flex-1">
              <div className="font-semibold">Failed to load repository overview</div>
              <p>{error}</p>
              {errorUrl && (
                <p className="font-mono bg-card/70 px-2 py-1 rounded border border-[var(--risk-high-border)] inline-block">
                  Target URL: {errorUrl}
                </p>
              )}
              <div>
                <Button size="sm" variant="outline" onClick={loadData}>
                  <RefreshCw className="w-3 h-3" /> Retry
                </Button>
              </div>
            </div>
          </CardContent>
        </Card>
      )}

      {loading ? (
        <div className="space-y-6">
          <div className="grid grid-cols-2 sm:grid-cols-3 lg:grid-cols-5 gap-3">
            <SkeletonCard />
            <SkeletonCard />
            <SkeletonCard />
            <SkeletonCard />
            <SkeletonCard />
          </div>
          <SkeletonTable rows={6} />
        </div>
      ) : !overview ? (
        <EmptyState
          icon={<FileCode className="w-5 h-5" />}
          title="No overview data found"
          description="Run analysis on this repository first to inspect its metrics and charts."
          action={
            <Link href="/">
              <Button variant="primary" size="sm">
                Analyze Repository
              </Button>
            </Link>
          }
        />
      ) : (
        <>
          {/* KPI Stat Cards */}
          <div className="grid grid-cols-2 sm:grid-cols-3 lg:grid-cols-5 gap-3">
            <StatCard
              label="Language"
              value={overview.language}
              subtext={`${overview.total_functions} funcs · ${overview.total_classes} classes`}
              icon={<Code2 className="w-4 h-4" />}
            />
            <StatCard
              label="Source Files"
              value={overview.file_count}
              subtext={`Avg CC ${overview.avg_cc} · Max CC ${overview.max_cc}`}
              tooltip="Total analyzed source files excluding virtualenvs, node_modules, caches, and >1MB test fixtures."
              icon={<FileCode className="w-4 h-4" />}
            />
            <StatCard
              label="Total LOC"
              value={overview.total_loc.toLocaleString()}
              subtext={`Lines of ${overview.language} code`}
            />
            <StatCard
              label="Contributors"
              value={peakContributors}
              subtext="Max distinct authors on a file"
              tooltip="Peak distinct Git commit authors recorded for any tracked source file in repository history."
              icon={<Users className="w-4 h-4" />}
            />
            <StatCard
              label="High Risk Files"
              value={overview.risk_counts.High}
              tone={overview.risk_counts.High > 0 ? "high" : "low"}
              subtext={
                overview.risk_counts.High === 0
                  ? "No file reached the 0.66 threshold"
                  : `${overview.risk_counts.Medium} medium · ${overview.risk_counts.Low} low`
              }
              tooltip="Files with normalized heuristic risk score >= 0.66."
              icon={<ShieldAlert className="w-4 h-4" />}
            />
          </div>

          {/* Charts Row */}
          <div className="grid grid-cols-1 lg:grid-cols-2 gap-6">
            {/* Complexity Distribution */}
            <Card>
              <CardHeader>
                <div>
                  <CardTitle className="flex items-center gap-1.5">
                    Cyclomatic Complexity Distribution
                    <Tooltip content="Cyclomatic complexity (CC) counts independent execution paths inside a file via Radon. Higher CC indicates harder-to-test branching logic." />
                  </CardTitle>
                  <CardDescription>
                    File count grouped by peak Radon cyclomatic complexity (CC max)
                  </CardDescription>
                </div>
              </CardHeader>
              <CardContent>
                <div className="h-72 w-full">
                  <ResponsiveContainer width="100%" height="100%">
                    <BarChart
                      data={overview.complexity_distribution}
                      margin={{ top: 10, right: 16, left: -12, bottom: 5 }}
                    >
                      <CartesianGrid strokeDasharray="3 3" stroke={palette.chartGrid} />
                      <XAxis dataKey="bucket" tick={{ fill: palette.chartAxis, fontSize: 11 }} />
                      <YAxis tick={{ fill: palette.chartAxis, fontSize: 11 }} allowDecimals={false} />
                      <RechartsTooltip
                        contentStyle={{
                          backgroundColor: palette.card,
                          borderColor: palette.border,
                          borderRadius: "0.75rem",
                          color: palette.foreground,
                          fontSize: "12px",
                        }}
                      />
                      <Bar dataKey="count" name="Files" radius={[6, 6, 0, 0]}>
                        {overview.complexity_distribution.map((_, idx) => (
                          <Cell key={idx} fill={chartColors[idx % chartColors.length]} />
                        ))}
                      </Bar>
                    </BarChart>
                  </ResponsiveContainer>
                </div>
              </CardContent>
            </Card>

            {/* Commits Over Time */}
            <Card>
              <CardHeader>
                <div>
                  <CardTitle className="flex items-center gap-2">
                    <GitCommit className="w-4 h-4 text-[var(--accent)]" />
                    Commits Over Time
                  </CardTitle>
                  <CardDescription>
                    Monthly commit frequency across repository history
                  </CardDescription>
                </div>
                <Badge variant="default" className="font-mono">
                  {commitMonths.length} {commitMonths.length === 1 ? "month" : "months"}
                </Badge>
              </CardHeader>
              <CardContent className="space-y-3">
                {limitedHistory && (
                  <div className="px-3 py-2 rounded-lg bg-[var(--risk-med-bg)] border border-[var(--risk-med-border)] text-[11px] text-[var(--risk-medium)]">
                    Limited history: only {commitMonths.length} commit month(s) found. Repository may be newly created or shallowly cloned.
                  </div>
                )}

                <div className="h-72 w-full">
                  {commitMonths.length === 0 ? (
                    <div className="h-full flex items-center justify-center text-xs text-muted-foreground">
                      No Git commit history found for this repository.
                    </div>
                  ) : limitedHistory ? (
                    <ResponsiveContainer width="100%" height="100%">
                      <BarChart
                        data={commitMonths}
                        margin={{ top: 10, right: 16, left: -12, bottom: 5 }}
                      >
                        <CartesianGrid strokeDasharray="3 3" stroke={palette.chartGrid} />
                        <XAxis dataKey="month" tick={{ fill: palette.chartAxis, fontSize: 11 }} />
                        <YAxis tick={{ fill: palette.chartAxis, fontSize: 11 }} allowDecimals={false} />
                        <RechartsTooltip
                          contentStyle={{
                            backgroundColor: palette.card,
                            borderColor: palette.border,
                            borderRadius: "0.75rem",
                            color: palette.foreground,
                            fontSize: "12px",
                          }}
                        />
                        <Bar
                          dataKey="commits"
                          name="Commits"
                          fill={palette.chart1}
                          barSize={56}
                          radius={[6, 6, 0, 0]}
                        />
                      </BarChart>
                    </ResponsiveContainer>
                  ) : (
                    <ResponsiveContainer width="100%" height="100%">
                      <AreaChart
                        data={commitMonths}
                        margin={{ top: 10, right: 16, left: -12, bottom: 5 }}
                      >
                        <defs>
                          <linearGradient id="overviewCommitGrad" x1="0" y1="0" x2="0" y2="1">
                            <stop offset="5%" stopColor={palette.chart1} stopOpacity={0.35} />
                            <stop offset="95%" stopColor={palette.chart1} stopOpacity={0.02} />
                          </linearGradient>
                        </defs>
                        <CartesianGrid strokeDasharray="3 3" stroke={palette.chartGrid} />
                        <XAxis
                          dataKey="month"
                          tick={{ fill: palette.chartAxis, fontSize: 11 }}
                          minTickGap={24}
                        />
                        <YAxis tick={{ fill: palette.chartAxis, fontSize: 11 }} allowDecimals={false} />
                        <RechartsTooltip
                          contentStyle={{
                            backgroundColor: palette.card,
                            borderColor: palette.border,
                            borderRadius: "0.75rem",
                            color: palette.foreground,
                            fontSize: "12px",
                          }}
                        />
                        <Area
                          type="monotone"
                          dataKey="commits"
                          name="Commits"
                          stroke={palette.chart1}
                          strokeWidth={2}
                          fill="url(#overviewCommitGrad)"
                        />
                      </AreaChart>
                    </ResponsiveContainer>
                  )}
                </div>
              </CardContent>
            </Card>
          </div>

          {/* Top 10 Risky Files */}
          <Card>
            <CardHeader>
              <div>
                <CardTitle>Top 10 Risky Files</CardTitle>
                <CardDescription>
                  Ranked by normalized heuristic risk across complexity, churn, dependents, bug fixes, and contributors.
                </CardDescription>
              </div>
              <Link
                href={`/repos/${encodeURIComponent(repoId)}`}
                className="text-xs font-semibold text-[var(--accent-text)] hover:underline"
              >
                Open Risk Table →
              </Link>
            </CardHeader>
            <Table>
              <TableHeader>
                <TableRow className="hover:bg-transparent">
                  <TableHead>File</TableHead>
                  <TableHead className="text-right">Risk Score</TableHead>
                  <TableHead className="text-right">LOC</TableHead>
                  <TableHead className="text-right">CC Max</TableHead>
                  <TableHead className="text-right">
                    <span className="inline-flex items-center gap-1 justify-end">
                      Churn
                      <Tooltip content="Total lines added + deleted across Git commit history." />
                    </span>
                  </TableHead>
                  <TableHead className="text-right">Dependents</TableHead>
                  <TableHead className="text-right no-print">Impact</TableHead>
                </TableRow>
              </TableHeader>
              <TableBody>
                {top10Risky.map((f) => (
                  <TableRow key={f.file}>
                    <TableCell className="font-mono text-foreground">{f.file}</TableCell>
                    <TableCell className="text-right font-mono">
                      <Badge variant={riskToBadgeVariant(f.risk_category)}>
                        {f.risk_score.toFixed(3)} ({f.risk_category})
                      </Badge>
                    </TableCell>
                    <TableCell className="text-right font-mono text-muted-foreground">{f.loc}</TableCell>
                    <TableCell className="text-right font-mono text-muted-foreground">{f.cc_max}</TableCell>
                    <TableCell className="text-right font-mono text-muted-foreground">
                      {f.churn.toLocaleString()}
                    </TableCell>
                    <TableCell className="text-right font-mono text-muted-foreground">{f.in_degree}</TableCell>
                    <TableCell className="text-right no-print">
                      <Link
                        href={`/repos/${encodeURIComponent(repoId)}/impact?file=${encodeURIComponent(f.file)}`}
                        className="inline-flex items-center gap-1 text-xs font-semibold text-[var(--accent-text)] hover:underline"
                      >
                        <Layers className="w-3.5 h-3.5" /> Blast Radius
                      </Link>
                    </TableCell>
                  </TableRow>
                ))}
              </TableBody>
            </Table>
          </Card>
        </>
      )}
    </div>
  );
}

export default function RepoOverviewPage() {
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
          <SkeletonTable rows={6} />
        </div>
      }
    >
      <RepoOverviewContent />
    </Suspense>
  );
}
