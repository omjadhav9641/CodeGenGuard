"use client";

import React, { useEffect, useMemo, useRef, useState } from "react";
import cytoscape, { Core, EventObject } from "cytoscape";
import { RotateCcw } from "lucide-react";
import { FileRisk, GraphData, ImpactResult } from "@/lib/api";
import { useThemePalette } from "@/lib/useThemeColors";
import { Button } from "@/components/ui";

const MAX_GRAPH_NODES = 220;

export default function DependencyGraphCanvas({
  graphData,
  filesRisk,
  selectedNode,
  onSelectNode,
  impactData,
  highlightCycles,
  heightClass = "h-[600px]",
}: {
  graphData: GraphData;
  filesRisk?: FileRisk[];
  selectedNode: string | null;
  onSelectNode: (nodeId: string) => void;
  impactData?: ImpactResult | null;
  highlightCycles: boolean;
  heightClass?: string;
}) {
  const containerRef = useRef<HTMLDivElement>(null);
  const cyRef = useRef<Core | null>(null);
  const palette = useThemePalette();

  const [hoveredNode, setHoveredNode] = useState<{
    id: string;
    pagerank: number;
    inDegree: number;
    riskScore?: number;
    riskCategory?: string;
    x: number;
    y: number;
  } | null>(null);

  const riskByFile = useMemo(() => {
    const map = new Map<string, FileRisk>();
    for (const f of filesRisk || []) {
      map.set(f.file, f);
    }
    return map;
  }, [filesRisk]);

  const cycleNodeSet = useMemo(() => {
    const set = new Set<string>();
    for (const group of graphData.circular_dependencies || []) {
      for (const id of group) set.add(id);
    }
    return set;
  }, [graphData.circular_dependencies]);

  const displayGraph = useMemo(() => {
    let nodes = graphData.nodes;
    if (nodes.length > MAX_GRAPH_NODES) {
      nodes = [...nodes]
        .sort((a, b) => (b.pagerank || 0) - (a.pagerank || 0))
        .slice(0, MAX_GRAPH_NODES);
    }
    const allowed = new Set(nodes.map((n) => n.id));
    const links = (graphData.links || graphData.edges || []).filter(
      (l) => allowed.has(String(l.source)) && allowed.has(String(l.target))
    );
    return { nodes, links };
  }, [graphData]);

  useEffect(() => {
    if (!containerRef.current || displayGraph.nodes.length === 0) return;

    const elements = [
      ...displayGraph.nodes.map((n) => {
        const risk = riskByFile.get(n.id);
        const cat = risk?.risk_category || "Low";
        const baseColor =
          cat === "High"
            ? palette.riskHigh
            : cat === "Medium"
            ? palette.riskMedium
            : palette.riskLow;

        return {
          data: {
            id: n.id,
            label: n.name || n.id.split("/").pop() || n.id,
            pagerank: n.pagerank || 0.01,
            in_degree: n.in_degree || 0,
            riskScore: risk?.risk_score,
            riskCategory: cat,
            riskColor: baseColor,
            size: Math.min(46, Math.max(18, 16 + (n.in_degree || 0) * 2.5 + (n.pagerank || 0) * 90)),
          },
        };
      }),
      ...displayGraph.links.map((l, idx) => ({
        data: {
          id: `e-${idx}`,
          source: String(l.source),
          target: String(l.target),
        },
      })),
    ];

    const cy = cytoscape({
      container: containerRef.current,
      elements,
      wheelSensitivity: 0.25,
      style: [
        {
          selector: "node",
          style: {
            "background-color": "data(riskColor)",
            label: "data(label)",
            color: palette.graphNodeText,
            "font-size": "10px",
            "font-family": "var(--font-jetbrains-mono), monospace",
            "text-valign": "bottom",
            "text-margin-y": 4,
            "text-outline-color": palette.graphBg,
            "text-outline-width": 2,
            width: "data(size)",
            height: "data(size)",
            "border-width": 2,
            "border-color": palette.card,
          },
        },
        {
          selector: "edge",
          style: {
            width: 1.2,
            "line-color": palette.graphEdge,
            "target-arrow-color": palette.graphEdge,
            "target-arrow-shape": "triangle",
            "curve-style": "bezier",
            opacity: 0.65,
            "arrow-scale": 0.75,
          },
        },
        {
          selector: "node.cycle-node",
          style: {
            "border-width": 3,
            "border-color": palette.riskMedium,
            "border-style": "dashed",
          },
        },
        {
          selector: "edge.cycle-edge",
          style: {
            width: 2.2,
            "line-color": palette.riskMedium,
            "target-arrow-color": palette.riskMedium,
            opacity: 0.95,
          },
        },
        {
          selector: "node.target-node",
          style: {
            "border-width": 4,
            "border-color": palette.accent,
            "z-index": 999,
          },
        },
        {
          selector: "node.impact-direct",
          style: {
            "border-width": 3,
            "border-color": palette.riskHigh,
            "z-index": 900,
          },
        },
        {
          selector: "node.impact-indirect",
          style: {
            "border-width": 2.5,
            "border-color": palette.accent,
            "z-index": 850,
          },
        },
        {
          selector: "node.dimmed",
          style: {
            opacity: 0.18,
            label: "",
          },
        },
        {
          selector: "edge.impact-edge",
          style: {
            width: 2.5,
            "line-color": palette.riskHigh,
            "target-arrow-color": palette.riskHigh,
            opacity: 0.95,
            "z-index": 850,
          },
        },
        {
          selector: "edge.dimmed",
          style: {
            opacity: 0.08,
          },
        },
      ],
      layout: {
        name: "preset",
      },
    });

    const layout = cy.layout({
      name: "cose",
      animate: false,
      numIter: displayGraph.nodes.length > 120 ? 140 : 240,
      idealEdgeLength: () => 64,
      nodeOverlap: 18,
      fit: true,
      padding: 32,
      nodeRepulsion: () => 350000,
    });
    layout.run();

    cy.on("tap", "node", (evt: EventObject) => {
      onSelectNode(evt.target.id());
    });

    cy.on("mouseover", "node", (evt: EventObject) => {
      const n = evt.target;
      const pos = evt.renderedPosition || { x: 20, y: 20 };
      setHoveredNode({
        id: n.id(),
        pagerank: Number(n.data("pagerank") || 0),
        inDegree: Number(n.data("in_degree") || 0),
        riskScore: n.data("riskScore"),
        riskCategory: n.data("riskCategory"),
        x: pos.x,
        y: pos.y,
      });
    });

    cy.on("mouseout", "node", () => {
      setHoveredNode(null);
    });

    cyRef.current = cy;
    return () => {
      cyRef.current = null;
      try {
        layout.stop();
        cy.stop();
        cy.destroy();
      } catch {
        // ignore teardown race
      }
    };
  }, [displayGraph, palette, riskByFile, onSelectNode]);

  // Apply impact + cycle highlights
  useEffect(() => {
    const cy = cyRef.current;
    if (!cy || cy.destroyed()) return;

    cy.batch(() => {
      cy.elements().removeClass([
        "target-node",
        "impact-direct",
        "impact-indirect",
        "dimmed",
        "impact-edge",
        "cycle-node",
        "cycle-edge",
      ]);

      if (highlightCycles) {
        cycleNodeSet.forEach((id) => cy.$(`node[id = "${id}"]`).addClass("cycle-node"));
        cy.edges().forEach((edge) => {
          if (
            cycleNodeSet.has(edge.source().id()) &&
            cycleNodeSet.has(edge.target().id())
          ) {
            edge.addClass("cycle-edge");
          }
        });
      }

      if (!selectedNode) return;

      const targetEl = cy.$(`node[id = "${selectedNode}"]`);
      if (!impactData || impactData.total_impacted === 0) {
        targetEl.addClass("target-node");
        return;
      }

      cy.elements().addClass("dimmed");
      targetEl.removeClass("dimmed").addClass("target-node");

      const activeIds = new Set<string>([selectedNode]);
      for (const d of impactData.direct) {
        activeIds.add(d.file);
        cy.$(`node[id = "${d.file}"]`).removeClass("dimmed").addClass("impact-direct");
      }
      for (const ind of impactData.indirect) {
        activeIds.add(ind.file);
        cy.$(`node[id = "${ind.file}"]`).removeClass("dimmed").addClass("impact-indirect");
      }

      cy.edges().forEach((edge) => {
        if (activeIds.has(edge.source().id()) && activeIds.has(edge.target().id())) {
          edge.removeClass("dimmed").addClass("impact-edge");
        }
      });
    });
  }, [selectedNode, impactData, highlightCycles, cycleNodeSet]);

  return (
    <div
      className={`relative rounded-2xl border border-border overflow-hidden shadow-sm ${heightClass}`}
      style={{ backgroundColor: palette.graphBg }}
    >
      {/* Legend */}
      <div className="absolute top-3 left-3 z-10 p-3 rounded-xl bg-card/90 border border-border backdrop-blur text-[11px] space-y-1.5 shadow-sm pointer-events-none">
        <div className="font-semibold text-foreground uppercase tracking-wider text-[10px]">
          Risk & Size Legend
        </div>
        <div className="flex items-center gap-2 text-muted-foreground">
          <span className="w-2.5 h-2.5 rounded-full bg-[var(--risk-high)]" />
          <span>High Risk</span>
        </div>
        <div className="flex items-center gap-2 text-muted-foreground">
          <span className="w-2.5 h-2.5 rounded-full bg-[var(--risk-medium)]" />
          <span>Medium Risk</span>
        </div>
        <div className="flex items-center gap-2 text-muted-foreground">
          <span className="w-2.5 h-2.5 rounded-full bg-[var(--risk-low)]" />
          <span>Low Risk</span>
        </div>
        <div className="text-[10px] text-muted-foreground pt-1 border-t border-border">
          Size = PageRank + fan-in · Edge A → B: A imports B
        </div>
      </div>

      {/* Fit to Screen Button */}
      <div className="absolute top-3 right-3 z-10">
        <Button
          size="sm"
          variant="secondary"
          aria-label="Fit graph to screen"
          onClick={() => cyRef.current?.fit(undefined, 32)}
        >
          <RotateCcw className="w-3.5 h-3.5" /> Fit to Screen
        </Button>
      </div>

      {/* Hover Tooltip */}
      {hoveredNode && (
        <div
          className="absolute z-20 pointer-events-none px-3 py-2 rounded-lg bg-popover border border-border shadow-lg text-[11px] space-y-0.5 max-w-xs"
          style={{
            left: Math.min(hoveredNode.x + 14, 420),
            top: Math.max(hoveredNode.y - 10, 12),
          }}
        >
          <div className="font-mono font-semibold text-foreground truncate">{hoveredNode.id}</div>
          <div className="text-muted-foreground font-mono">
            PR {hoveredNode.pagerank.toFixed(4)} · {hoveredNode.inDegree} dependents
            {hoveredNode.riskScore !== undefined
              ? ` · Risk ${hoveredNode.riskScore.toFixed(2)} (${hoveredNode.riskCategory})`
              : ""}
          </div>
        </div>
      )}

      <div ref={containerRef} className="w-full h-full cursor-grab active:cursor-grabbing" />
    </div>
  );
}
