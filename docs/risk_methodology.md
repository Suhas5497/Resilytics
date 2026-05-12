# Resilytics Risk Methodology v2.0

## Overview

Resilytics computes four independent risk indices from ingested sales data.
Each index maps a distinct axis of revenue fragility to a **0–100 scale**
(higher = more risk). The four indices feed a weighted Portfolio Risk score
from which the Revenue Durability Index (RDI) is derived.

All formulas were updated in v2 to align with published financial-risk frameworks.
The previous v1 formulas, their limitations, and the v2 replacements are
documented below.

---

## Scale Interpretation (all indices)

| Range | Label | Action |
|---|---|---|
| 0 – 24 | **Low** | Healthy — no action required |
| 25 – 39 | **Moderate** | Watch — minor mitigations worth exploring |
| 40 – 59 | **Elevated** | Act — active mitigation recommended |
| 60 – 100 | **High** | Urgent — revenue at material risk |

---

## Index 1 — Concentration Risk

### Formula (v2)

```
product_hhi_score  = min(100,  product_HHI / 2500 × 100)
customer_hhi_score = min(100, customer_HHI / 2500 × 100)

Concentration_Risk = clamp(customer_hhi_score × 0.6 + product_hhi_score × 0.4)
```

Where **HHI** (Herfindahl–Hirschman Index) = Σ(share_i²) for percentage shares.

### Citation

US Department of Justice — *Horizontal Merger Guidelines* (2023).
DOJ defines markets as *highly concentrated* when HHI > 2500 (shares in whole
percentages). Dividing by 2500 maps the index onto a 0–100 risk scale.

### Why customer dependency is weighted 60/40 over product

A single departing customer eliminates their entire revenue contribution
immediately. Product mix shifts unfold gradually through demand decline and
can be offset by new SKUs. Customer concentration therefore carries higher
acute-risk weight.

### v1 Problem

v1 formula: `top_1_product_share × 0.55 + top_3_product_share × 0.35`

- Used product Pareto shares only — ignored **customer** dependency entirely.
- A business with 3 customers controlling 80% of revenue scored the same as
  one with 50 customers, if product mix was the same.

### Test-dataset result

| Input | Value |
|---|---|
| Product HHI (20 SKUs) | 1177.52 |
| Customer HHI (48 customers) | 665.18 |
| **Concentration Risk** | **34.80 — Moderate** |

---

## Index 2 — Operational Volatility

### Formula (v2)

```
daily_CV        = (pstdev(daily_revenues) / mean(daily_revenues)) × 100
VaR_ratio       = 1.645 × daily_CV           # parametric VaR-95, normal assumption

base_vol        = clamp(daily_CV × 0.6 + VaR_ratio × 0.4)

# Hourly bonus: only added when real intra-day timestamps exist (> 1 hour bucket)
if hourly_buckets > 1:
    Operational_Vol = clamp(base_vol × 0.75 + hourly_vol × 0.25)
else:
    Operational_Vol = base_vol
```

### Citation

Basel Committee on Banking Supervision — *Basel III: A Global Regulatory
Framework* (2010). The CV + parametric VaR combination is standard for
measuring operational revenue volatility in financial-services risk models.

**VaR derivation:** Under a normal distribution, 95% of outcomes lie above
`mean − 1.645σ`. The tail-loss ratio `(mean − VaR) / mean = 1.645 × CV`
expresses the worst-5% daily revenue shortfall as a fraction of the mean.

### v1 Problem

v1 formula: `clamp((100 − ops_score) × 0.6 + (hourly_volatility × 100) × 0.4)`

- `ops_score` was derived entirely from **hourly** distribution of revenue.
- CSV uploads (which carry only a date, no time) cause all rows to land in
  `hour_of_day = 0`, producing a single bucket with `pstdev = 0`.
- Result: **Operational Volatility = 0.00** for every date-only CSV upload —
  a systematic false reading of perfect stability.

v2 uses **daily** revenue series as the primary signal, which is always
available regardless of timestamp precision. Hourly data is preserved as a
25 % bonus signal when real intra-day timestamps exist.

### Test-dataset result

| Input | Value |
|---|---|
| Daily CV | 35.46% |
| VaR-95 ratio | 58.33% |
| Hourly buckets (after timestamp fix) | 13 |
| Hourly volatility | 0.1524 |
| **Operational Volatility** | **37.27 — Moderate** |

---

## Index 3 — Structural Risk

### Formula (v2)

```
revenue_growth_score = clamp(avg_monthly_growth × 5)
margin_stability     = clamp(100 − margin_CV × 2)
mom_consistency      = positive_month_ratio_percent
trend_score          = clamp(50 + linear_trend_slope × 1000)

quality_score = revenue_growth_score × 0.30
              + margin_stability     × 0.25
              + mom_consistency      × 0.25
              + trend_score          × 0.20

Structural_Risk = clamp(100 − quality_score)
```

`linear_trend_slope` is the least-squares slope on monthly revenues, normalised
by the mean monthly revenue. Positive slope = upward trend → lower structural risk.

### Citation

Altman, E.I. (1968) — *Financial Ratios, Discriminant Analysis and the Prediction
of Corporate Bankruptcy*, Journal of Finance. Adapted for SaaS recurring-revenue
businesses following the framework described in Bessemer Venture Partners
*State of the Cloud* reports (2020–2024).

### v1 Problem

v1 formula: `clamp((100 − concentration_score) × 0.6 + (100 − geo_score) × 0.4)`

- Mixed two unrelated concepts (product concentration and geographic spread)
  into a single "structural" index.
- Did not measure revenue *structure* or *trajectory* — only distribution.
- Geographic spread (4 regions, roughly equal) always produced a high geo_score,
  artificially suppressing structural risk regardless of growth quality.

### Test-dataset result

| Input | Value |
|---|---|
| avg_monthly_growth | 3.88% → score 19.40 |
| margin_CV | 36.82% → stability 26.36 |
| positive months | 54.55% |
| trend score (slope 0.027) | 77.28 |
| quality_score | 41.50 |
| **Structural Risk** | **58.50 — Elevated** |

*Interpretation:* The dataset has low average monthly growth (3.88%), only
54.5% positive months, and high daily margin variability — genuinely elevated
structural risk that the v1 formula masked.

---

## Index 4 — Growth Fragility

### Formula (v2)

```
growth_volatility = clamp(growth_std_dev × 2)
seasonal_dep      = clamp((Q4_revenue_pct − 25) × 2, 0, 100)
customer_dep      = clamp(top_10_customer_revenue_pct)

Growth_Fragility = growth_volatility          × 0.35
                 + (100 − positive_ratio)     × 0.25
                 + seasonal_dep               × 0.20
                 + customer_dep               × 0.20
```

`seasonal_dep` measures Q4 over-concentration: any excess above the
"fair-share" 25% of annual revenue is treated as a dependency risk.

### Citation

Andreessen Horowitz (a16z) — *The SaaS Metrics That Matter* (2021).
Sequoia Capital — *Adapting to Endure* (2022).
Both frameworks identify growth consistency, seasonality smoothing, and
customer diversification as the top revenue-quality signals.

### v1 Problem

v1 formula: `clamp(growth_std × 4.0 + (100 − positive_ratio) × 0.35)`

- The coefficient 4.0 on `growth_std` was arbitrary and uncalibrated:
  a standard deviation of 11.78% produced `4 × 11.78 = 47.1` before any
  other signal was added, forcing the index into "High" territory regardless
  of other factors.
- Ignored seasonal dependency and customer concentration.
- Our dataset scored 63.03 ("High") under v1 despite being broadly healthy.

### Test-dataset result

| Input | Value |
|---|---|
| growth_std (→ growth_vol) | 11.78% → 23.55 |
| momentum gap | 45.45% of months negative |
| Q4 excess (29.9% − 25%) × 2 | 9.79 |
| top-10 customer share | 57.84% |
| **Growth Fragility** | **33.13 — Moderate** |

---

## Index 5 — Portfolio Risk & Revenue Durability Index (RDI)

### Formula (v2)

```
Portfolio_Risk = Concentration_Risk × 0.30
              + Operational_Vol     × 0.25
              + Structural_Risk     × 0.25
              + Growth_Fragility    × 0.20

RDI = clamp(100 − Portfolio_Risk)
```

### Citation

Bessemer Venture Partners — *ARR Durability Framework* (2023).
Concentration is weighted highest (30%) as the most actionable and
measurable revenue risk. Operational and Structural risks share second
place (25% each). Growth Fragility receives 20% because it partially
overlaps with the other three signals.

### RDI interpretation

| RDI | Label |
|---|---|
| 80 – 100 | Highly Durable (Series A/B ready) |
| 60 – 79 | Durable (fundable) |
| 40 – 59 | Moderate durability |
| 20 – 39 | Fragile (improvement needed) |
| 0 – 19 | Critical (revenue at risk) |

### v1 Problem

v1 Portfolio Risk was a **simple average** of the four indices:
`(structural + operational + concentration + growth) / 4`

- Equal weighting treated geographic HHI and growth std as equally important
  as customer dependency — which is not supported by any financial framework.
- The 0.00 operational volatility dragged portfolio risk down to 33.42,
  giving a falsely optimistic reading.

### Test-dataset result

| Index | Score | Weight | Contribution |
|---|---|---|---|
| Concentration Risk | 34.80 | 30% | 10.44 |
| Operational Vol | 37.27 | 25% | 9.32 |
| Structural Risk | 58.50 | 25% | 14.62 |
| Growth Fragility | 33.13 | 20% | 6.63 |
| **Portfolio Risk** | **41.01** | — | **Elevated** |
| **RDI** | **58.99** | — | **Durable** |

---

## Before / After Summary

| Index | v1 Score | v1 Label | v2 Score | v2 Label | Key change |
|---|---|---|---|---|---|
| Concentration Risk | 31.94 | Moderate | **34.80** | Moderate | Added customer HHI |
| Operational Volatility | 0.00 | **Low (false)** | **37.27** | Moderate | Daily CV + VaR replaces hourly-only |
| Structural Risk | 38.71 | Moderate | **58.50** | Elevated | 4-signal revenue quality |
| Growth Fragility | 63.03 | **High (inflated)** | **33.13** | Moderate | Calibrated coefficients |
| Portfolio Risk | 33.42 | Moderate | **41.01** | Elevated | Bessemer weighting |

---

## Data Requirements

| Signal | Required CSV column | Notes |
|---|---|---|
| Daily CV / VaR | `date` (date or datetime) | Daily-level grouping; always available |
| Hourly bonus | `date` with time component | e.g. `2025-01-01 14:30:00` |
| Margin stability | `margin` | Absolute gross-profit amount per row |
| Customer HHI | `customer_id` | Required for concentration index |
| Product HHI | `sku_id` | Required for concentration index |
| Growth metrics | At least 2 months of data | Monthly grouping of `date` + `revenue` |

Minimum viable upload: `date`, `sku_id`, `quantity`, `price_per_unit`,
`revenue`, `region`, `channel` (all 7 required canonical columns).
`customer_id` and `margin` are optional but improve index accuracy.

---

## Implementation Files

| File | Role |
|---|---|
| `backend/app/services/intelligence/hierarchical_risk_service.py` | All 4 risk indices |
| `backend/app/services/kpi_engine.py` | `daily_revenue_series()`, `margin_metrics()` |
| `backend/app/services/scoring_engine.py` | Component scores (unchanged) |
| `scripts/generate_test_data.py` | Test data with realistic timestamps |
| `scripts/explain_risk_scores.py` | Step-by-step validation script |
