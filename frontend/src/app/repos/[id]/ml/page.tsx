"use client";

import React, { Suspense, useCallback, useEffect, useMemo, useState } from "react";
import { useParams } from "next/navigation";
import { AlertTriangle, BrainCircuit, Info, RefreshCw } from "lucide-react";
import {
  Bar,
  BarChart,
  CartesianGrid,
  ResponsiveContainer,
  Tooltip as RechartsTooltip,
  XAxis,
  YAxis,
} from "recharts";
import RepoNav from "@/components/RepoNav";
import {
  ApiError,
  getApiBaseUrl,
  getMlExperiments,
  getRepoMlRisk,
  MlExperimentsResponse,
  RepoMlRiskResponse,
} from "@/lib/api";
import { cn } from "@/lib/cn";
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
  Table,
  TableBody,
  TableCell,
  TableHead,
  TableHeader,
  TableRow,
  Tooltip,
} from "@/components/ui";

function RepoMlContent() {
  const params = useParams();
  const repoId = Array.isArray(params?.id) ? params.id[0] : (params?.id as string);
  const palette = useThemePalette();

  const [experiments, setExperiments] = useState<MlExperimentsResponse | null>(null);
  const [mlRisk, setMlRisk] = useState<RepoMlRiskResponse | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [errorUrl, setErrorUrl] = useState<string | null>(null);
  const [selectedVariantIdx, setSelectedVariantIdx] = useState<number>(0);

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
    Promise.all([getMlExperiments(), getRepoMlRisk(repoId)])
      .then(([expRes, riskRes]) => {
        if (cancelled) return;
        setExperiments(expRes);
        setMlRisk(riskRes);
        setError(null);
        if (expRes.comparisons && expRes.best_model) {
          const bestIdx = expRes.comparisons.findIndex(
            (c) =>
              c.variant === expRes.best_model?.variant &&
              c.model_name === expRes.best_model?.model_name
          );
          if (bestIdx >= 0) setSelectedVariantIdx(bestIdx);
        }
      })
      .catch((err: unknown) => {
        if (cancelled) return;
        if (err instanceof ApiError) {
          setError(err.message);
          setErrorUrl(err.apiUrl);
        } else {
          setError("Failed to load ML risk results.");
          setErrorUrl(`${getApiBaseUrl()}/repos/${repoId}/risk-ml`);
        }
      })
      .finally(() => {
        if (!cancelled) setLoading(false);
      });
    return () => {
      cancelled = true;
    };
  }, [repoId, refreshTick]);

  const featureChartData = useMemo(() => {
    const selected = experiments?.comparisons?.[selectedVariantIdx];
    const importances =
      selected?.feature_importances || mlRisk?.model_info?.feature_importances || {};
    return Object.entries(importances)
      .map(([feature, importance]) => ({
        feature,
        importance: Number((importance * 100).toFixed(2)),
      }))
      .sort((a, b) => b.importance - a.importance);
  }, [experiments, selectedVariantIdx, mlRisk]);

  return (
    <div className="space-y-6">
      <RepoNav repoId={repoId} active="ml" />

      <div>
        <h1 className="text-2xl font-bold text-foreground tracking-tight flex items-center gap-2">
          <span>ML Bug-Fix Risk Prediction</span>
          <Tooltip content="Models predict the probability that a file receives a bug-fix commit in the next 90 days, evaluated using strict chronological splits with a 90-day embargo." />
        </h1>
        <p className="text-xs text-muted-foreground mt-0.5">
          Compare feature variants (A/B/C/D), inspect feature importances, and view per-file model estimates next to the heuristic score.
        </p>
      </div>

      {error && (
        <Card className="border-[var(--risk-high-border)] bg-[var(--risk-high-bg)]">
          <CardContent className="p-4 flex items-start gap-3 text-xs text-[var(--risk-high)]">
            <AlertTriangle className="w-5 h-5 shrink-0 mt-0.5" />
            <div className="space-y-1.5 flex-1">
              <div className="font-semibold">Failed to load ML risk analysis</div>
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
          <div className="grid grid-cols-1 md:grid-cols-2 gap-4">
            <SkeletonCard />
            <SkeletonCard />
          </div>
          <SkeletonTable rows={8} />
        </div>
      ) : (
        <>
          {/* Plain-language Interpretation & Limitations */}
          <Card className="bg-muted/70 border-[var(--accent)]/30">
            <CardContent className="p-4 text-xs space-y-2">
              <div className="font-semibold text-[var(--accent-text)] flex items-center gap-1.5">
                <Info className="w-4 h-4 shrink-0" />
                What These Numbers Mean & Limitations (Model Estimate)
              </div>
              <p className="text-foreground leading-relaxed">
                <strong>Model estimates are probabilities, not guarantees:</strong> Models are trained on historical snapshots using future 90-day bug-fix commit keywords (<code className="font-mono">fix</code>, <code className="font-mono">bug</code>, <code className="font-mono">patch</code>, <code className="font-mono">error</code>, <code className="font-mono">issue</code>). Because bug-fix commits are rare (~6–10% positive rate), <strong>PR-AUC</strong> and <strong>ROC-AUC</strong> measure ranking quality better than raw accuracy. Adding Git + Graph features often improves cross-repo generalization, while the per-repo normalized Heuristic baseline remains strong across repositories of different ages.
              </p>
              {experiments?.temporal_split && (
                <p className="text-muted-foreground font-mono text-[11px]">
                  Train: {experiments.temporal_split.training_repos.join(", ")} ({experiments.temporal_split.train_samples} samples) · Temporal Test: {experiments.temporal_split.temporal_test_samples} samples
                  {experiments.temporal_split.unseen_test_repo
                    ? ` · Unseen Repo: ${experiments.temporal_split.unseen_test_repo} (${experiments.temporal_split.unseen_test_samples} samples)`
                    : ""}
                </p>
              )}
            </CardContent>
          </Card>

          {experiments?.available && experiments.comparisons ? (
            <div className="grid grid-cols-1 xl:grid-cols-12 gap-6">
              {/* Comparison Table */}
              <Card className="xl:col-span-8 overflow-hidden">
                <CardHeader>
                  <div>
                    <CardTitle className="flex items-center gap-2">
                      <BrainCircuit className="w-4 h-4 text-[var(--accent)]" />
                      Model Comparison (Variants A / B / C / D)
                    </CardTitle>
                    <CardDescription>
                      Click any row to inspect its normalized feature importances. Highlighted row is the saved best model.
                    </CardDescription>
                  </div>
                </CardHeader>
                <Table>
                  <TableHeader>
                    <TableRow className="hover:bg-transparent">
                      <TableHead>Variant</TableHead>
                      <TableHead>Model</TableHead>
                      <TableHead className="text-right">Temp Prec</TableHead>
                      <TableHead className="text-right">Temp Rec</TableHead>
                      <TableHead className="text-right">Temp F1</TableHead>
                      <TableHead className="text-right">Temp ROC</TableHead>
                      <TableHead className="text-right">Temp PR-AUC</TableHead>
                      <TableHead className="text-right">Unseen ROC</TableHead>
                      <TableHead className="text-right">Unseen PR</TableHead>
                    </TableRow>
                  </TableHeader>
                  <TableBody>
                    {experiments.comparisons.map((row, idx) => {
                      const isBest =
                        experiments.best_model?.variant === row.variant &&
                        experiments.best_model?.model_name === row.model_name;
                      const isSelected = idx === selectedVariantIdx;
                      return (
                        <TableRow
                          key={`${row.variant}-${row.model_name}`}
                          onClick={() => setSelectedVariantIdx(idx)}
                          className={cn(
                            "cursor-pointer",
                            isBest && "bg-[var(--risk-low-bg)]/50",
                            isSelected && "ring-1 ring-inset ring-[var(--accent)]"
                          )}
                        >
                          <TableCell className="font-medium text-foreground whitespace-nowrap">
                            <span>{row.variant_label}</span>
                            {isBest && (
                              <Badge variant="low" className="ml-2">
                                Best
                              </Badge>
                            )}
                          </TableCell>
                          <TableCell className="font-mono text-muted-foreground">
                            {row.model_name}
                          </TableCell>
                          <TableCell className="text-right font-mono text-foreground">
                            {row.temporal_test.precision.toFixed(3)}
                          </TableCell>
                          <TableCell className="text-right font-mono text-foreground">
                            {row.temporal_test.recall.toFixed(3)}
                          </TableCell>
                          <TableCell className="text-right font-mono text-foreground">
                            {row.temporal_test.f1.toFixed(3)}
                          </TableCell>
                          <TableCell className="text-right font-mono text-[var(--accent-text)]">
                            {row.temporal_test.roc_auc.toFixed(3)}
                          </TableCell>
                          <TableCell className="text-right font-mono font-bold text-[var(--risk-low)]">
                            {row.temporal_test.pr_auc.toFixed(3)}
                          </TableCell>
                          <TableCell className="text-right font-mono text-muted-foreground">
                            {row.unseen_repo_test ? row.unseen_repo_test.roc_auc.toFixed(3) : "—"}
                          </TableCell>
                          <TableCell className="text-right font-mono text-muted-foreground">
                            {row.unseen_repo_test ? row.unseen_repo_test.pr_auc.toFixed(3) : "—"}
                          </TableCell>
                        </TableRow>
                      );
                    })}
                  </TableBody>
                </Table>
              </Card>

              {/* Feature Importance Bar Chart */}
              <Card className="xl:col-span-4">
                <CardHeader>
                  <div>
                    <CardTitle>Feature Importance (%)</CardTitle>
                    <CardDescription>
                      {experiments.comparisons[selectedVariantIdx]?.variant_label} ·{" "}
                      {experiments.comparisons[selectedVariantIdx]?.model_name}
                    </CardDescription>
                  </div>
                </CardHeader>
                <CardContent>
                  <div className="h-72 w-full">
                    <ResponsiveContainer width="100%" height="100%">
                      <BarChart
                        data={featureChartData}
                        layout="vertical"
                        margin={{ top: 5, right: 20, left: 20, bottom: 5 }}
                      >
                        <CartesianGrid strokeDasharray="3 3" stroke={palette.chartGrid} />
                        <XAxis
                          type="number"
                          tick={{ fill: palette.chartAxis, fontSize: 11 }}
                          unit="%"
                        />
                        <YAxis
                          type="category"
                          dataKey="feature"
                          width={105}
                          tick={{ fill: palette.foreground, fontSize: 11 }}
                        />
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
                          dataKey="importance"
                          name="Importance (%)"
                          fill={palette.chart5}
                          radius={[0, 6, 6, 0]}
                        />
                      </BarChart>
                    </ResponsiveContainer>
                  </div>
                </CardContent>
              </Card>
            </div>
          ) : (
            <EmptyState
              icon={<BrainCircuit className="w-5 h-5" />}
              title="No ML experiment results found"
              description={experiments?.message || "Run the ML training script to populate data/experiments/results.json."}
            />
          )}

          {/* Per-File ML Risk Predictions */}
          {!mlRisk?.model_available ? (
            <EmptyState
              icon={<BrainCircuit className="w-5 h-5" />}
              title="No trained ML model available"
              description={mlRisk?.message || "Train the ML pipeline before requesting per-file estimates."}
            />
          ) : (
            <Card className="overflow-hidden">
              <CardHeader>
                <div>
                  <CardTitle>Per-File ML Risk Estimate vs Heuristic Score</CardTitle>
                  <CardDescription>
                    Model: {mlRisk.model_info?.model_name} ({mlRisk.model_info?.variant_label}) · {mlRisk.files.length} files
                  </CardDescription>
                </div>
                <Badge variant="accent">Model Estimate</Badge>
              </CardHeader>
              <Table>
                <TableHeader>
                  <TableRow className="hover:bg-transparent">
                    <TableHead>File</TableHead>
                    <TableHead className="text-right">ML Probability (Estimate)</TableHead>
                    <TableHead className="text-right">ML Category</TableHead>
                    <TableHead className="text-right">Heuristic Score</TableHead>
                    <TableHead className="text-right">Heuristic Category</TableHead>
                  </TableRow>
                </TableHeader>
                <TableBody>
                  {mlRisk.files.map((f) => (
                    <TableRow key={f.file}>
                      <TableCell className="font-mono text-foreground">{f.file}</TableCell>
                      <TableCell className="text-right font-mono font-bold text-[var(--accent-text)]">
                        {(f.ml_probability * 100).toFixed(1)}%
                      </TableCell>
                      <TableCell className="text-right">
                        <Badge variant={riskToBadgeVariant(f.ml_category)}>
                          {f.ml_category}
                        </Badge>
                      </TableCell>
                      <TableCell className="text-right font-mono text-muted-foreground">
                        {f.heuristic_score !== null ? f.heuristic_score.toFixed(4) : "—"}
                      </TableCell>
                      <TableCell className="text-right text-muted-foreground">
                        {f.heuristic_category || "—"}
                      </TableCell>
                    </TableRow>
                  ))}
                </TableBody>
              </Table>
            </Card>
          )}
        </>
      )}
    </div>
  );
}

export default function RepoMlPage() {
  return (
    <Suspense
      fallback={
        <div className="space-y-4">
          <div className="grid grid-cols-1 md:grid-cols-2 gap-4">
            <SkeletonCard />
            <SkeletonCard />
          </div>
          <SkeletonTable rows={8} />
        </div>
      }
    >
      <RepoMlContent />
    </Suspense>
  );
}
