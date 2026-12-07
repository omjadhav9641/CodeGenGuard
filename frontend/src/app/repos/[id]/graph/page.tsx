"use client";

import React, { Suspense, useCallback, useEffect, useMemo, useState } from "react";
import Link from "next/link";
import { useParams, useSearchParams } from "next/navigation";
import { AlertTriangle, Layers, RefreshCw, Search, Zap } from "lucide-react";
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
  ImpactResult,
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
  Skeleton,
} from "@/components/ui";

function RepoGraphContent() {
  const params = useParams();
  const searchParams = useSearchParams();
  const repoId = Array.isArray(params?.id) ? params.id[0] : (params?.id as string);
  const initialFile = searchParams?.get("file");

  const [graphData, setGraphData] = useState<GraphData | null>(null);
  const [filesRisk, setFilesRisk] = useState<FileRisk[]>([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [errorUrl, setErrorUrl] = useState<string | null>(null);

  const [selectedNode, setSelectedNode] = useState<string | null>(initialFile || null);
  const [impactData, setImpactData] = useState<ImpactResult | null>(null);
  const [searchTarget, setSearchTarget] = useState("");
  const [highlightCycles, setHighlightCycles] = useState(true);

  const [refreshTick, setRefreshTick] = useState(0);

  const loadGraph = useCallback(() => {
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
        setSelectedNode((prev) => {
          if (prev || gData.nodes.length === 0) return prev;
          const sorted = [...gData.nodes].sort((a, b) => (b.in_degree || 0) - (a.in_degree || 0));
          return sorted[0].id;
        });
      })
      .catch((err: unknown) => {
        if (cancelled) return;
        if (err instanceof ApiError) {
          setError(err.message);
          setErrorUrl(err.apiUrl);
        } else {
          setError("Failed to fetch dependency graph.");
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
    if (!repoId || !selectedNode) return;
    let cancelled = false;
    getRepoImpact(repoId, selectedNode, 3)
      .then((res) => {
        if (!cancelled) setImpactData(res);
      })
      .catch(() => {
        if (!cancelled) setImpactData(null);
      });
    return () => {
      cancelled = true;
    };
  }, [repoId, selectedNode]);

  const candidateNodes = useMemo(() => {
    if (!graphData || !searchTarget.trim()) return [];
    const q = searchTarget.toLowerCase();
    return graphData.nodes.filter((n) => n.id.toLowerCase().includes(q)).slice(0, 15);
  }, [graphData, searchTarget]);

  const cyclesCount = graphData?.circular_dependencies?.length || 0;

  return (
    <div className="space-y-6">
      <RepoNav repoId={repoId} active="graph" />

      <div className="flex flex-wrap items-center justify-between gap-3">
        <div>
          <h1 className="text-2xl font-bold text-foreground tracking-tight">
            Dependency Graph
          </h1>
          <p className="text-xs text-muted-foreground mt-0.5">
            Node size reflects PageRank importance; node color reflects risk category. Click any node to inspect dependents.
          </p>
        </div>

        <div className="flex flex-wrap items-center gap-2 no-print">
          <Button
            size="sm"
            variant={highlightCycles ? "primary" : "outline"}
            onClick={() => setHighlightCycles((prev) => !prev)}
          >
            {highlightCycles ? "Cycles Highlighted" : "Highlight Cycles"} ({cyclesCount})
          </Button>
          {selectedNode && (
            <Link
              href={`/repos/${encodeURIComponent(repoId)}/impact?file=${encodeURIComponent(selectedNode)}`}
            >
              <Button size="sm" variant="secondary">
                <Zap className="w-3.5 h-3.5" /> Open Change Impact
              </Button>
            </Link>
          )}
        </div>
      </div>

      {error && (
        <Card className="border-[var(--risk-high-border)] bg-[var(--risk-high-bg)]">
          <CardContent className="p-4 flex items-start gap-3 text-xs text-[var(--risk-high)]">
            <AlertTriangle className="w-5 h-5 shrink-0 mt-0.5" />
            <div className="space-y-1.5 flex-1">
              <div className="font-semibold">Failed to load dependency graph</div>
              <p>{error}</p>
              {errorUrl && (
                <p className="font-mono bg-card/70 px-2 py-1 rounded border border-[var(--risk-high-border)] inline-block">
                  Target URL: {errorUrl}
                </p>
              )}
              <div>
                <Button size="sm" variant="outline" onClick={loadGraph}>
                  <RefreshCw className="w-3 h-3" /> Retry
                </Button>
              </div>
            </div>
          </CardContent>
        </Card>
      )}

      {/* Search & Status Toolbar */}
      <Card>
        <CardContent className="p-3.5 flex flex-wrap items-center justify-between gap-3">
          <div className="relative flex-1 min-w-[240px] max-w-md">
            <Input
              placeholder="Search node by file path..."
              value={searchTarget}
              onChange={(e) => setSearchTarget(e.target.value)}
              leftIcon={<Search className="w-4 h-4" />}
              className="font-mono"
            />
            {candidateNodes.length > 0 && (
              <div className="absolute left-0 right-0 top-full mt-1 max-h-52 overflow-y-auto bg-popover border border-border rounded-xl shadow-xl z-40 divide-y divide-border text-xs font-mono">
                {candidateNodes.map((n) => (
                  <button
                    key={n.id}
                    type="button"
                    onClick={() => {
                      setSelectedNode(n.id);
                      setSearchTarget("");
                    }}
                    className="w-full text-left px-3 py-2 hover:bg-muted text-foreground flex items-center justify-between cursor-pointer"
                  >
                    <span className="truncate">{n.id}</span>
                    <span className="text-[10px] text-muted-foreground ml-2">
                      in={n.in_degree || 0}
                    </span>
                  </button>
                ))}
              </div>
            )}
          </div>

          <div className="flex flex-wrap items-center gap-2 text-xs font-mono text-muted-foreground">
            {selectedNode && (
              <Badge variant="accent" className="max-w-[260px] truncate">
                Selected: {selectedNode}
              </Badge>
            )}
            {graphData && (
              <span>
                {Math.min(graphData.nodes.length, 220)}/{graphData.nodes.length} nodes ·{" "}
                {(graphData.links || graphData.edges || []).length} edges
              </span>
            )}
          </div>
        </CardContent>
      </Card>

      {loading ? (
        <Skeleton className="h-[600px] w-full rounded-2xl" />
      ) : !graphData || graphData.nodes.length === 0 ? (
        <EmptyState
          icon={<Layers className="w-5 h-5" />}
          title="No graph nodes available"
          description="This repository has no internal Python dependency graph nodes."
        />
      ) : (
        <div className="grid grid-cols-1 lg:grid-cols-12 gap-6 items-start">
          <div className="lg:col-span-8">
            <DependencyGraphCanvas
              graphData={graphData}
              filesRisk={filesRisk}
              selectedNode={selectedNode}
              onSelectNode={setSelectedNode}
              impactData={impactData}
              highlightCycles={highlightCycles}
              heightClass="h-[600px]"
            />
          </div>

          {/* Right Summary Card */}
          <Card className="lg:col-span-4">
            <CardHeader>
              <CardTitle className="flex items-center gap-2">
                <Zap className="w-4 h-4 text-[var(--accent)]" /> Selected Module
              </CardTitle>
            </CardHeader>
            <CardContent className="space-y-4 text-xs">
              <div className="font-mono font-semibold text-foreground break-all">
                {selectedNode || "Click any node on the graph"}
              </div>

              {impactData && (
                <div className="grid grid-cols-3 gap-2 text-center">
                  <div className="p-2.5 rounded-lg bg-muted border border-border">
                    <div className="text-[10px] text-muted-foreground">Total</div>
                    <div className="text-lg font-bold font-mono text-foreground">
                      {impactData.total_impacted}
                    </div>
                  </div>
                  <div className="p-2.5 rounded-lg bg-[var(--risk-high-bg)] border border-[var(--risk-high-border)]">
                    <div className="text-[10px] text-[var(--risk-high)]">Direct</div>
                    <div className="text-lg font-bold font-mono text-[var(--risk-high)]">
                      {impactData.direct_count}
                    </div>
                  </div>
                  <div className="p-2.5 rounded-lg bg-[var(--accent-soft)] border border-[var(--accent)]/30">
                    <div className="text-[10px] text-[var(--accent-text)]">Indirect</div>
                    <div className="text-lg font-bold font-mono text-[var(--accent-text)]">
                      {impactData.indirect_count}
                    </div>
                  </div>
                </div>
              )}

              {cyclesCount > 0 && (
                <div className="p-3 rounded-xl bg-[var(--risk-med-bg)] border border-[var(--risk-med-border)] space-y-1.5">
                  <div className="font-semibold text-[var(--risk-medium)]">
                    Circular Import Cycles ({cyclesCount})
                  </div>
                  <div className="space-y-1 font-mono text-[11px] text-[var(--risk-medium)] max-h-36 overflow-y-auto">
                    {graphData.circular_dependencies?.map((c, idx) => (
                      <div key={idx} className="truncate" title={c.join(" <-> ")}>
                        #{idx + 1}: {c.join(" <-> ")}
                      </div>
                    ))}
                  </div>
                </div>
              )}

              {selectedNode && (
                <Link
                  href={`/repos/${encodeURIComponent(repoId)}/impact?file=${encodeURIComponent(selectedNode)}`}
                >
                  <Button variant="primary" size="sm" className="w-full">
                    Open Full Evidence Tree
                  </Button>
                </Link>
              )}
            </CardContent>
          </Card>
        </div>
      )}
    </div>
  );
}

export default function RepoGraphPage() {
  return (
    <Suspense fallback={<Skeleton className="h-[600px] w-full rounded-2xl" />}>
      <RepoGraphContent />
    </Suspense>
  );
}
