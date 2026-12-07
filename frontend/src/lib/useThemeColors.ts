"use client";

import { useMemo } from "react";
import { useTheme } from "next-themes";

export interface ThemePalette {
  background: string;
  card: string;
  border: string;
  foreground: string;
  mutedForeground: string;
  chartGrid: string;
  chartAxis: string;
  chart1: string;
  chart2: string;
  chart3: string;
  chart4: string;
  chart5: string;
  graphBg: string;
  graphNode: string;
  graphNodeBorder: string;
  graphNodeText: string;
  graphEdge: string;
  riskLow: string;
  riskMedium: string;
  riskHigh: string;
  accent: string;
}

const LIGHT_FALLBACK: ThemePalette = {
  background: "#f8fafc",
  card: "#ffffff",
  border: "#e2e8f0",
  foreground: "#0f172a",
  mutedForeground: "#475569",
  chartGrid: "#e2e8f0",
  chartAxis: "#475569",
  chart1: "#059669",
  chart2: "#0284c7",
  chart3: "#d97706",
  chart4: "#e11d48",
  chart5: "#4f46e5",
  graphBg: "#f8fafc",
  graphNode: "#475569",
  graphNodeBorder: "#cbd5e1",
  graphNodeText: "#0f172a",
  graphEdge: "#cbd5e1",
  riskLow: "#15803d",
  riskMedium: "#b45309",
  riskHigh: "#be123c",
  accent: "#4f46e5",
};

const DARK_FALLBACK: ThemePalette = {
  background: "#0b0f17",
  card: "#111622",
  border: "#1f2739",
  foreground: "#f1f5f9",
  mutedForeground: "#94a3b8",
  chartGrid: "#1f2739",
  chartAxis: "#94a3b8",
  chart1: "#10b981",
  chart2: "#06b6d4",
  chart3: "#f59e0b",
  chart4: "#f43f5e",
  chart5: "#8b5cf6",
  graphBg: "#0b0f17",
  graphNode: "#334155",
  graphNodeBorder: "#475569",
  graphNodeText: "#cbd5e1",
  graphEdge: "#334155",
  riskLow: "#4ade80",
  riskMedium: "#fbbf24",
  riskHigh: "#fb7185",
  accent: "#6366f1",
};

function readVar(styles: CSSStyleDeclaration, name: string, fallback: string): string {
  const val = styles.getPropertyValue(name).trim();
  return val || fallback;
}

export function useThemePalette(): ThemePalette {
  const { resolvedTheme } = useTheme();

  return useMemo(() => {
    const base = resolvedTheme === "light" ? LIGHT_FALLBACK : DARK_FALLBACK;
    if (typeof window === "undefined") return base;
    const styles = getComputedStyle(document.documentElement);
    return {
      background: readVar(styles, "--background", base.background),
      card: readVar(styles, "--card", base.card),
      border: readVar(styles, "--border", base.border),
      foreground: readVar(styles, "--foreground", base.foreground),
      mutedForeground: readVar(styles, "--muted-foreground", base.mutedForeground),
      chartGrid: readVar(styles, "--chart-grid", base.chartGrid),
      chartAxis: readVar(styles, "--chart-axis", base.chartAxis),
      chart1: readVar(styles, "--chart-1", base.chart1),
      chart2: readVar(styles, "--chart-2", base.chart2),
      chart3: readVar(styles, "--chart-3", base.chart3),
      chart4: readVar(styles, "--chart-4", base.chart4),
      chart5: readVar(styles, "--chart-5", base.chart5),
      graphBg: readVar(styles, "--graph-bg", base.graphBg),
      graphNode: readVar(styles, "--graph-node", base.graphNode),
      graphNodeBorder: readVar(styles, "--graph-node-border", base.graphNodeBorder),
      graphNodeText: readVar(styles, "--graph-node-text", base.graphNodeText),
      graphEdge: readVar(styles, "--graph-edge", base.graphEdge),
      riskLow: readVar(styles, "--risk-low", base.riskLow),
      riskMedium: readVar(styles, "--risk-medium", base.riskMedium),
      riskHigh: readVar(styles, "--risk-high", base.riskHigh),
      accent: readVar(styles, "--accent", base.accent),
    };
  }, [resolvedTheme]);
}
