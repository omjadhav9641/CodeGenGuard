# CodeGenGuard Theme Token Guide

All UI surfaces, text, borders, badges, charts, and dependency graph colors must use semantic CSS tokens defined in `src/app/globals.css` (and mapped in `@theme inline`). **Never** hardcode `text-white`, `bg-slate-*`, `text-slate-*`, `bg-gray-*`, `bg-black`, or raw hex colors in components or pages.

---

## Core Surface & Text Tokens

| CSS Variable | Tailwind Class | Light (`:root`) | Dark (`.dark`) | Usage |
|---|---|---|---|---|
| `--background` | `bg-background` | `#f8fafc` | `#0b0f17` | Page canvas |
| `--foreground` | `text-foreground` | `#0f172a` | `#f1f5f9` | Primary headings & body text |
| `--card` | `bg-card` | `#ffffff` | `#111622` | Cards, panels, tables |
| `--card-foreground` | `text-card-foreground` | `#0f172a` | `#f1f5f9` | Text inside cards |
| `--popover` | `bg-popover` | `#ffffff` | `#111622` | Dropdowns, tooltips, command palette |
| `--muted` | `bg-muted` | `#f1f5f9` | `#181f2e` | Secondary containers, inputs, table headers |
| `--muted-foreground` | `text-muted-foreground` | `#475569` | `#94a3b8` | Labels, captions, secondary text (WCAG AA) |
| `--border` | `border-border` | `#e2e8f0` | `#1f2739` | Card/table/input 1px borders |
| `--border-strong` | `border-[var(--border-strong)]` | `#cbd5e1` | `#303b54` | Hover borders, scrollbars |
| `--primary` | `bg-primary` | `#4f46e5` | `#6366f1` | Primary CTA buttons |
| `--primary-foreground` | `text-primary-foreground` | `#ffffff` | `#ffffff` | Text on primary CTA buttons |
| `--accent-soft` | `bg-[var(--accent-soft)]` | `rgba(79,70,229,0.10)` | `rgba(99,102,241,0.16)` | Active sidebar item, chips |
| `--accent-text` | `text-[var(--accent-text)]` | `#4338ca` | `#a5b4fc` | Accent links & active labels (WCAG AA) |
| `--bg-code` | `bg-[var(--bg-code)]` | `#f1f5f9` | `#0d121d` | Code blocks & evidence snippets |

## Semantic Risk Tokens

Use `<Badge variant="low" | "medium" | "high">` or these variables:
- **Low Risk:** `--risk-low`, `--risk-low-bg`, `--risk-low-border`
- **Medium Risk:** `--risk-medium`, `--risk-medium-bg`, `--risk-med-border`
- **High Risk:** `--risk-high`, `--risk-high-bg`, `--risk-high-border`

## Charts & Dependency Graph (`useThemePalette()`)

Read dynamic chart and Cytoscape colors via `useThemePalette()` from `src/lib/useThemeColors.ts`, which resolves `--chart-grid`, `--chart-axis`, `--chart-1..5`, `--graph-bg`, `--graph-node`, `--graph-node-border`, `--graph-node-text`, and `--graph-edge` whenever `next-themes` changes themes.

## Automated Guardrail

Run `npm run check-theme` inside `frontend/` to verify zero hardcoded `text-white`, `bg-slate-*`, `text-slate-*`, `bg-gray-*`, `bg-black`, or raw hex colors exist in `src/`.
