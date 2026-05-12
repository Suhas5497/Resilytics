# Resilytics Frontend UI Audit Report

**Date:** 2026-05-12  
**Build status:** ✓ 0 errors, 0 warnings  
**Scope:** All Decision OS pages, shared components, layout system

---

## Summary

Six issues were found and fixed. One design system file was created. The build remains clean.

---

## Issues Fixed

### Priority 1 — Critical

| # | File | Issue | Fix |
|---|------|-------|-----|
| 1 | `components/decisionos/InsightPanel.tsx:94` | `space-y-4.5` is not in Tailwind's default spacing scale — no spacing between Decision Insight sections in default density mode | Changed to `space-y-5` |
| 2 | `components/decisionos/KpiCard.tsx:18` | Long string values (e.g. "Revenue Decline", "Directional only") at 34px font with `leading-none` could overflow card boundaries | Added `break-words` and changed `leading-none` to `leading-tight` |
| 3 | `pages/dashboard/decisionos/ShockSimulatorPage.tsx:299` | "Run Shock Simulation" button missing `w-full` — button shrinks to content width in the form grid | Added `w-full` |
| 4 | `components/layout/Topbar.tsx:146` | Email display had no width constraint or truncation — long emails overflow the topbar right section | Added `max-w-[200px] truncate` |

### Priority 2 — High

| # | File | Issue | Fix |
|---|------|-------|-----|
| 5 | `pages/dashboard/decisionos/RiskDriversPage.tsx:177` | 5 KPI cards in `md:grid-cols-2 xl:grid-cols-3` grid produces an uneven 3+2 row at xl breakpoint | Changed to `md:grid-cols-3 xl:grid-cols-5` — all 5 cards in one row on xl |
| 6 | `pages/dashboard/decisionos/AskResilyticsPage.tsx:325` | On mobile the question input panel renders below all conversation content — users must scroll to the bottom of the page to ask a follow-up | Added `order-first xl:order-none` to the input column — input appears first on mobile, right side on xl |

---

## Design System Created

`frontend/src/lib/theme.ts` — Centralises all design tokens used across the UI:
- **colors** — bg, border, text, and status token groups
- **typography** — label, body, metric, and heading class strings
- **radius** — named border-radius values (card 22px, cardLg 24px, chip, button)
- **shadow** — card shadow token
- **spacing** — card padding, section gap, grid gap
- **components** — pre-composed class strings for card, input, button (primary / secondary / ghost / accent), and inline label

Import from `@/lib/theme` or `../../lib/theme` when building new components.

---

## Known Non-Fixes

| Item | Reason not fixed |
|------|-----------------|
| `App.css` / `App.tsx` dead code | Orphaned Vite scaffold, never imported. Removing it is safe but is a housekeeping task separate from the UI audit. |
| `StrategyRankingTable` no scroll indicator | Horizontal scroll exists via `overflow-x-auto`; a scroll indicator requires a JS IntersectionObserver or a CSS-only fade mask — out of scope for this pass. |

---

## Build Verification

```
vite v7.3.1 building client environment for production...
✓ 3202 modules transformed.
✓ built in 11.94s
```

Zero TypeScript errors. Zero ESLint errors. All 6 fixes included in the production bundle.
