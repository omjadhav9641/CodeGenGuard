"use client";

import React, { Suspense, useCallback, useEffect, useMemo, useState } from "react";
import { useParams, useSearchParams } from "next/navigation";
import {
  AlertTriangle,
  ChevronDown,
  ChevronRight,
  FileCode,
  RefreshCw,
  Route,
  Search,
  Zap,
} from "lucide-react";
import RepoNav from "@/components/RepoNav";
import DependencyGraphCanvas from "@/components/DependencyGraphCanvas";
import {
  ApiError,
  FileRisk,
  getApiBaseUrl,
  getRepoFiles,
  getRepoGraph,
  getRepoImpact,
  GraphData,
  ImpactEntry,
  ImpactResult,
} from "@/lib/api";
import {
  Badge,
  Button,
  Card,
  CardContent,
  CardDescription,
  CardHeader,
  CardTitle,
  EmptyState,
  Input,
  Skeleton,
  SkeletonCard,
  StatCard,
  Tooltip,
} from "@/components/ui";

function ImpactTreeSection({
  title,
  entries,
  badgeVariant,
  defaultOpen,
  onSelectFile,
}: {
  title: string;
  entries: ImpactEntry[];
  badgeVariant: "high" | "accent";
  defaultOpen: boolean;
  onSelectFile: (file: string) => void;
}) {
  const [open, setOpen] = useState(defaultOpen);

  return (
    <div className="rounded-xl border border-border bg-card overflow-hidden">
      <button
        type="button"
        onClick={() => setOpen((prev) => !prev)}
        className="w-full px-4 py-3 flex items-center justify-between text-xs font-semibold text-foreground hover:bg-muted/60 transition-colors cursor-pointer"
      >
        <span className="flex items-center gap-2">
          {open ? <ChevronDown className="w-4 h-4" /> : <ChevronRight className="w-4 h-4" />}
          {title}
        </span>
        <Badge variant={badgeVariant} className="font-mono">
          {entries.length}
        </Badge>
      </button>

      {open && (
        <div className="border-t border-border divide-y divide-border max-h-72 overflow-y-auto">
          {entries.length === 0 ? (
            <div className="p-4 text-xs text-muted-foreground">None at this traversal depth.</div>
          ) : (
            entries.map((entry) => (
              <div key={entry.file} className="p-3 space-y-1.5 hover:bg-muted/40 transition-colors">
                <div className="flex items-center justify-between gap-2">
                  <button
                    type="button"
                    onClick={() => onSelectFile(entry.file)}
                    className="font-mono text-xs font-semibold text-[var(--accent-text)] hover:underline truncate cursor-pointer text-left"
                  >
                    {entry.file}
                  </button>
                  <Badge variant="default" className="font-mono">
                    depth {entry.depth}
                  </Badge>
                </div>
                <div className="text-[11px] font-mono text-muted-foreground bg-muted px-2.5 py-1.5 rounded-lg flex items-center gap-1.5 overflow-x-auto">
                  <Route className="w-3 h-3 shrink-0" />
                  <span className="whitespace-nowrap">{entry.path_str}</span>
                </div>
              </div>
            ))
          )}
        </div>
      )}
    </div>
  );
}

function RepoImpactContent() {
  const params = useParams();
  const searchParams = useSearchParams();
  const repoId = Array.isArray(params?.id) ? params.id[0] : (params?.id as string);
  const initialFile = searchParams?.get("file");

  const [graphData, setGraphData] = useState<GraphData | null>(null);
  const [filesRisk, setFilesRisk] = useState<FileRisk[]>([]);
  const [selectedFile, setSelectedFile] = useState<string | null>(initialFile || null);
  const [maxDepth, setMaxDepth] = useState<number>(3);
  const [impactData, setImpactData] = useState<ImpactResult | null>(null);

  const [query, setQuery] = useState(initialFile || "");
  const [showDropdown, setShowDropdown] = useState(false);

  const [loading, setLoading] = useState(true);
  const [loadingImpact, setLoadingImpact] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [errorUrl, setErrorUrl] = useState<string | null>(null);

  const [refreshTick, setRefreshTick] = useState(0);

  const loadBase = useCallback(() => {
    setLoading(true);
    setError(null);
    setErrorUrl(null);
    setRefreshTick((t) => t + 1);
  }, []);

  useEffect(() => {
    if (!repoId) return;
    let cancelled = false;
    Promise.all([getRepoGraph(repoId), getRepoFiles(repoId)])
      .then(([gData, fData]) => {
        if (cancelled) return;
        setGraphData(gData);
        setFilesRisk(fData);
        setError(null);
        setSelectedFile((prev) => {
          if (prev || gData.nodes.length === 0) return prev;
          const sorted = [...gData.nodes].sort((a, b) => (b.in_degree || 0) - (a.in_degree || 0));
          setQuery(sorted[0].id);
          return sorted[0].id;
        });
      })
      .catch((err: unknown) => {
        if (cancelled) return;
        if (err instanceof ApiError) {
          setError(err.message);
          setErrorUrl(err.apiUrl);
        } else {
          setError("Failed to load change impact graph.");
          setErrorUrl(`${getApiBaseUrl()}/repos/${repoId}/graph`);
        }
      })
      .finally(() => {
        if (!cancelled) setLoading(false);
      });
    return () => {
      cancelled = true;
    };
  }, [repoId, refreshTick]);

  useEffect(() => {
    if (!repoId || !selectedFile) return;
    let cancelled = false;
    getRepoImpact(repoId, selectedFile, maxDepth)
      .then((res) => {
        if (!cancelled) setImpactData(res);
      })
      .catch(() => {
        if (!cancelled) setImpactData(null);
      })
      .finally(() => {
        if (!cancelled) setLoadingImpact(false);
      });
    return () => {
      cancelled = true;
    };
  }, [repoId, selectedFile, maxDepth]);

  const autocompleteMatches = useMemo(() => {
    if (!graphData) return [];
    const q = query.trim().toLowerCase();
    const list = q
      ? graphData.nodes.filter((n) => n.id.toLowerCase().includes(q))
      : [...graphData.nodes].sort((a, b) => (b.in_degree || 0) - (a.in_degree || 0));
    return list.slice(0, 20);
  }, [graphData, query]);

  const handleSelectTarget = (file: string) => {
    setSelectedFile(file);
    setQuery(file);
    setShowDropdown(false);
  };

  return (
    <div className="space-y-6">
      <RepoNav repoId={repoId} active="impact" />

      <div>
        <h1 className="text-2xl font-bold text-foreground tracking-tight flex items-center gap-2">
          <span>Change Impact & Blast Radius</span>
          <Tooltip content="Blast radius traces upstream files that directly (1-hop) or transitively (2+ hops) import the target file, revealing what could break when it changes." />
        </h1>
        <p className="text-xs text-muted-foreground mt-0.5">
          Pick a target file to inspect direct and indirect dependents with exact import evidence paths.
        </p>
      </div>

      {error && (
        <Card className="border-[var(--risk-high-border)] bg-[var(--risk-high-bg)]">
          <CardContent className="p-4 flex items-start gap-3 text-xs text-[var(--risk-high)]">
            <AlertTriangle className="w-5 h-5 shrink-0 mt-0.5" />
            <div className="space-y-1.5 flex-1">
              <div className="font-semibold">Failed to load impact data</div>
              <p>{error}</p>
              {errorUrl && (
                <p className="font-mono bg-card/70 px-2 py-1 rounded border border-[var(--risk-high-border)] inline-block">
                  Target URL: {errorUrl}
                </p>
              )}
              <div>
                <Button size="sm" variant="outline" onClick={loadBase}>
                  <RefreshCw className="w-3 h-3" /> Retry
                </Button>
              </div>
            </div>
          </CardContent>
        </Card>
      )}

      {/* Autocomplete File Selector & Depth Control */}
      <Card>
        <CardContent className="p-4 flex flex-col sm:flex-row items-stretch sm:items-center gap-3">
          <div className="relative flex-1">
            <Input
              aria-label="Choose target file"
              value={query}
              onFocus={() => setShowDropdown(true)}
              onChange={(e) => {
                setQuery(e.target.value);
                setShowDropdown(true);
              }}
              placeholder="Autocomplete: type a file path..."
              leftIcon={<Search className="w-4 h-4" />}
              className="font-mono"
            />
            {showDropdown && autocompleteMatches.length > 0 && (
              <div className="absolute left-0 right-0 top-full mt-1 max-h-60 overflow-y-auto bg-popover border border-border rounded-xl shadow-xl z-40 divide-y divide-border text-xs font-mono">
                {autocompleteMatches.map((n) => (
                  <button
                    key={n.id}
                    type="button"
                    onClick={() => handleSelectTarget(n.id)}
                    className="w-full text-left px-3 py-2 hover:bg-muted text-foreground flex items-center justify-between cursor-pointer"
                  >
                    <span className="truncate">{n.id}</span>
                    <span className="text-[10px] text-muted-foreground ml-2">
                      {n.in_degree || 0} dependents
                    </span>
                  </button>
                ))}
              </div>
            )}
          </div>

          <div className="flex items-center gap-2">
            <label htmlFor="impact-depth" className="text-xs text-muted-foreground whitespace-nowrap">
              Max Depth:
            </label>
            <select
              id="impact-depth"
              value={maxDepth}
              onChange={(e) => setMaxDepth(Number(e.target.value))}
              className="h-9 px-3 rounded-lg bg-card border border-border text-xs font-mono text-foreground focus:outline-none focus:ring-2 focus:ring-[var(--accent)]"
            >
              {[1, 2, 3, 4, 5].map((d) => (
                <option key={d} value={d}>
                  {d} {d === 1 ? "hop" : "hops"}
                </option>
              ))}
            </select>
          </div>
        </CardContent>
      </Card>

      {loading ? (
        <div className="space-y-4">
          <div className="grid grid-cols-3 gap-3">
            <SkeletonCard />
            <SkeletonCard />
            <SkeletonCard />
          </div>
          <Skeleton className="h-[540px] w-full rounded-2xl" />
        </div>
      ) : !graphData || graphData.nodes.length === 0 ? (
        <EmptyState
          icon={<FileCode className="w-5 h-5" />}
          title="No graph available"
          description="Analyze a Python repository with internal imports to inspect change impact."
        />
      ) : (
        <div className="grid grid-cols-1 lg:grid-cols-12 gap-6 items-start">
          {/* Expandable Tree + Counts */}
          <div className="lg:col-span-5 space-y-4">
            <div className="grid grid-cols-3 gap-3">
              <StatCard label="Total Impacted" value={impactData?.total_impacted || 0} />
              <StatCard label="Direct (1-hop)" value={impactData?.direct_count || 0} tone="high" />
              <StatCard label="Indirect" value={impactData?.indirect_count || 0} tone="accent" />
            </div>

            <Card>
              <CardHeader>
                <div>
                  <CardTitle className="flex items-center gap-2">
                    <Zap className="w-4 h-4 text-[var(--accent)]" />
                    Impacted Files Tree
                  </CardTitle>
                  <CardDescription className="font-mono truncate">
                    Target: {selectedFile || "None"} {loadingImpact ? "(updating...)" : ""}
                  </CardDescription>
                </div>
              </CardHeader>
              <CardContent className="space-y-3">
                <ImpactTreeSection
                  title="Direct Dependents (1-hop)"
                  entries={impactData?.direct || []}
                  badgeVariant="high"
                  defaultOpen={true}
                  onSelectFile={handleSelectTarget}
                />
                <ImpactTreeSection
                  title="Indirect Dependents (2+ hops)"
                  entries={impactData?.indirect || []}
                  badgeVariant="accent"
                  defaultOpen={true}
                  onSelectFile={handleSelectTarget}
                />
              </CardContent>
            </Card>
          </div>

          {/* Highlighted Graph */}
          <div className="lg:col-span-7">
            <DependencyGraphCanvas
              graphData={graphData}
              filesRisk={filesRisk}
              selectedNode={selectedFile}
              onSelectNode={handleSelectTarget}
              impactData={impactData}
              highlightCycles={false}
              heightClass="h-[580px]"
            />
          </div>
        </div>
      )}
    </div>
  );
}

export default function RepoImpactPage() {
  return (
    <Suspense fallback={<Skeleton className="h-[580px] w-full rounded-2xl" />}>
      <RepoImpactContent />
    </Suspense>
  );
}
