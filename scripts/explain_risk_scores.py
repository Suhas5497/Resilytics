"""
Validate new business-standard risk index formulas (v2) against the CSV.

Mirrors the exact logic now in:
  hierarchical_risk_service.py  (4 risk indices)
  kpi_engine.py                 (daily_revenue_series, margin_metrics)
  scoring_engine.py             (component scores — unchanged)
"""
from __future__ import annotations

import csv
import math
import statistics
from collections import defaultdict
from pathlib import Path

CSV_PATH = Path(__file__).parent / "test_data" / "resilytics_decision_grade_sales_demo.csv"

# ── helpers (mirror backend) ───────────────────────────────────────────────────

def clamp(v, lo=0.0, hi=100.0):
    return max(lo, min(hi, v))

def hhi(shares):
    return sum(s * s for s in shares)

def cv(values):
    if len(values) < 2:
        return 0.0
    mean = sum(values) / len(values)
    if mean == 0:
        return 0.0
    return (statistics.pstdev(values) / mean) * 100

def var95_ratio(values):
    if len(values) < 2:
        return 0.0
    mean = sum(values) / len(values)
    if mean == 0:
        return 0.0
    std = statistics.pstdev(values)
    return max(0.0, (mean - (mean - 1.645 * std)) / mean * 100)

def hhi_score(raw_hhi):
    return min(100.0, (raw_hhi / 2500.0) * 100.0)

def linear_trend_slope(values):
    n = len(values)
    if n < 2:
        return 0.0
    xm = (n - 1) / 2.0
    ym = sum(values) / n
    num = sum((i - xm) * (v - ym) for i, v in enumerate(values))
    den = sum((i - xm) ** 2 for i in range(n))
    if den == 0:
        return 0.0
    return (num / den) / max(1.0, abs(ym))

def risk_label(s):
    if s < 25:   return "Low"
    if s < 40:   return "Moderate"
    if s < 60:   return "Elevated"
    return "High"

# ── load CSV ───────────────────────────────────────────────────────────────────

rows = []
with open(CSV_PATH, newline="", encoding="utf-8") as f:
    for row in csv.DictReader(f):
        rows.append(row)

print(f"Loaded {len(rows)} rows.\n")

# ── STEP 1: monthly trend ──────────────────────────────────────────────────────

monthly = defaultdict(float)
for r in rows:
    monthly[r["date"][:7]] += float(r["revenue"])
months_sorted = sorted(monthly.keys())
monthly_revenues = [monthly[m] for m in months_sorted]

growth_rates = []
for i in range(1, len(monthly_revenues)):
    p, c = monthly_revenues[i-1], monthly_revenues[i]
    if p and p != 0:
        growth_rates.append(((c - p) / p) * 100)

avg_growth     = sum(growth_rates) / len(growth_rates)
growth_std     = statistics.pstdev(growth_rates)
positive_ratio = (sum(1 for g in growth_rates if g > 0) / len(growth_rates)) * 100

# Q4 revenue pct
total_rev = sum(monthly_revenues)
q4_rev    = sum(monthly[m] for m in months_sorted if int(m[5:7]) in (10, 11, 12))
q4_pct    = q4_rev / total_rev * 100

# Linear trend slope (normalized by mean)
trend_slope = linear_trend_slope(monthly_revenues)

print("=" * 60)
print("STEP 1 — growth_metrics")
print("=" * 60)
print(f"  average_monthly_growth  = {avg_growth:.4f}%")
print(f"  growth_std_dev          = {growth_std:.4f}%")
print(f"  positive_ratio          = {positive_ratio:.4f}%")
print(f"  Q4 revenue pct          = {q4_pct:.4f}%")
print(f"  linear_trend_slope      = {trend_slope:.6f}")

# ── STEP 2: product concentration ─────────────────────────────────────────────

prod_rev = defaultdict(float)
for r in rows:
    prod_rev[r["sku_id"]] += float(r["revenue"])

prod_sorted  = sorted(prod_rev.items(), key=lambda x: x[1], reverse=True)
prod_shares  = [(rev / total_rev) * 100 for _, rev in prod_sorted]
product_hhi_raw = hhi(prod_shares)

print("\n" + "=" * 60)
print("STEP 2 — product concentration")
print("=" * 60)
print(f"  Products:              {len(prod_shares)}")
print(f"  Top-1 share:           {prod_shares[0]:.4f}%")
print(f"  Top-3 share:           {sum(prod_shares[:3]):.4f}%")
print(f"  Raw HHI (% shares^2):  {product_hhi_raw:.2f}")
print(f"  HHI score (HHI/2500):  {hhi_score(product_hhi_raw):.2f}")

# ── STEP 3: customer concentration ────────────────────────────────────────────

cust_rev = defaultdict(float)
for r in rows:
    cust_rev[r["customer_id"]] += float(r["revenue"])

cust_sorted   = sorted(cust_rev.items(), key=lambda x: x[1], reverse=True)
cust_shares   = [(rev / total_rev) * 100 for _, rev in cust_sorted]
customer_hhi_raw   = hhi(cust_shares)
top_10_pct    = sum(cust_shares[:10])

print("\n" + "=" * 60)
print("STEP 3 — customer concentration")
print("=" * 60)
print(f"  Customers:             {len(cust_shares)}")
for i, ((cid, rev), sh) in enumerate(zip(cust_sorted[:5], cust_shares[:5]), 1):
    print(f"    #{i}  {cid}  {sh:.2f}%")
print(f"  Top-3 share:           {sum(cust_shares[:3]):.4f}%")
print(f"  Top-10 share:          {top_10_pct:.4f}%")
print(f"  Raw HHI (% shares^2):  {customer_hhi_raw:.2f}")
print(f"  HHI score (HHI/2500):  {hhi_score(customer_hhi_raw):.2f}")

# ── STEP 4: daily revenues ─────────────────────────────────────────────────────

daily_rev = defaultdict(float)
for r in rows:
    daily_rev[r["date"][:10]] += float(r["revenue"])

daily_revenues = sorted(daily_rev.values())
daily_cv      = cv(daily_revenues)
daily_var_r   = var95_ratio(daily_revenues)
base_vol      = clamp(daily_cv * 0.6 + daily_var_r * 0.4)

print("\n" + "=" * 60)
print("STEP 4 — daily revenue series (Operational Volatility inputs)")
print("=" * 60)
print(f"  Days:         {len(daily_revenues)}")
print(f"  Mean/day:     Rs. {sum(daily_revenues)/len(daily_revenues):>12,.2f}")
print(f"  Std/day:      Rs. {statistics.pstdev(daily_revenues):>12,.2f}")
print(f"  Daily CV:     {daily_cv:.4f}%")
print(f"  VaR-95 ratio: {daily_var_r:.4f}%   (= 1.645 x CV)")
print(f"  base_vol:     {base_vol:.4f}   (CV x 0.6 + VaR x 0.4)")

# ── STEP 5: hourly distribution ────────────────────────────────────────────────

hourly_rev = defaultdict(float)
for r in rows:
    # Extract hour from "2025-01-01 14:30:00" -> 14
    ts = r["date"]
    if len(ts) > 10:
        hour = int(ts[11:13])
    else:
        hour = 0
    hourly_rev[hour] += float(r["revenue"])

hourly_revenues = list(hourly_rev.values())
hourly_buckets  = len(hourly_revenues)
h_avg           = sum(hourly_revenues) / hourly_buckets
h_std           = statistics.pstdev(hourly_revenues) if hourly_buckets > 1 else 0.0
h_vol           = h_std / h_avg if h_avg else 0.0

print("\n" + "=" * 60)
print("STEP 5 — hourly distribution (bonus signal)")
print("=" * 60)
print(f"  Distinct hour buckets:    {hourly_buckets}  (was 1 before timestamp fix)")
print(f"  hourly_std_dev:           {h_std:.2f}")
print(f"  revenue_volatility_index: {h_vol:.4f}")

# ── STEP 6: margin metrics ─────────────────────────────────────────────────────

daily_margin = defaultdict(float)
for r in rows:
    daily_margin[r["date"][:10]] += float(r["margin"])

margin_values = sorted(daily_margin.values())
margin_cv     = cv(margin_values)
margin_stab   = clamp(100 - margin_cv * 2)

print("\n" + "=" * 60)
print("STEP 6 — margin_metrics")
print("=" * 60)
print(f"  Days with margin data: {len(margin_values)}")
print(f"  Avg daily margin:      Rs. {sum(margin_values)/len(margin_values):>12,.2f}")
print(f"  margin_cv:             {margin_cv:.4f}%")
print(f"  margin_stability:      clamp(100 - {margin_cv:.2f}*2) = {margin_stab:.2f}")

# ── STEP 7: compute 4 new risk indices ────────────────────────────────────────

print("\n" + "=" * 60)
print("STEP 7 — Business-Standard Risk Indices (v2)")
print("=" * 60)

# 1. Concentration Risk (DOJ HHI)
prod_hhi_s  = hhi_score(product_hhi_raw)
cust_hhi_s  = hhi_score(customer_hhi_raw)
concentration_risk = clamp(cust_hhi_s * 0.6 + prod_hhi_s * 0.4)

print(f"""
1. CONCENTRATION RISK (DOJ HHI):
   product_hhi_score  = min(100, {product_hhi_raw:.2f}/2500*100) = {prod_hhi_s:.2f}
   customer_hhi_score = min(100, {customer_hhi_raw:.2f}/2500*100) = {cust_hhi_s:.2f}
   concentration_risk = clamp({cust_hhi_s:.2f}*0.6 + {prod_hhi_s:.2f}*0.4)
                      = clamp({cust_hhi_s*0.6:.2f} + {prod_hhi_s*0.4:.2f})
                      = {concentration_risk:.2f}  [{risk_label(concentration_risk)}]""")

# 2. Operational Volatility (daily CV + VaR-95 + hourly bonus)
hourly_bonus = clamp(h_vol * 100)
operational_vol = clamp(base_vol * 0.75 + hourly_bonus * 0.25)

print(f"""2. OPERATIONAL VOLATILITY (Basel III daily CV + VaR-95):
   daily_cv    = {daily_cv:.2f}%
   var_ratio   = 1.645 x CV = {daily_var_r:.2f}%
   base_vol    = {daily_cv:.2f}*0.6 + {daily_var_r:.2f}*0.4 = {base_vol:.2f}
   hourly_bonus = {h_vol:.4f}*100 = {hourly_bonus:.2f}  (real timestamps -> {hourly_buckets} hour buckets)
   operational  = clamp({base_vol:.2f}*0.75 + {hourly_bonus:.2f}*0.25)
               = {operational_vol:.2f}  [{risk_label(operational_vol)}]""")

# 3. Structural Risk (Modified Altman for SaaS)
rev_growth_score = clamp(avg_growth * 5)
trend_score      = clamp(50 + trend_slope * 1000)
quality          = (rev_growth_score * 0.30 + margin_stab * 0.25
                    + positive_ratio * 0.25 + trend_score * 0.20)
structural_risk  = clamp(100 - quality)

print(f"""3. STRUCTURAL RISK (Modified Altman for SaaS):
   revenue_growth_score = clamp({avg_growth:.2f}*5) = {rev_growth_score:.2f}
   margin_stability     = {margin_stab:.2f}
   mom_consistency      = {positive_ratio:.2f}%
   trend_slope          = {trend_slope:.6f}  ->  trend_score = clamp(50 + {trend_slope*1000:.2f}) = {trend_score:.2f}
   quality_score = {rev_growth_score:.2f}*0.30 + {margin_stab:.2f}*0.25 + {positive_ratio:.2f}*0.25 + {trend_score:.2f}*0.20
                 = {quality:.2f}
   structural_risk = clamp(100 - {quality:.2f}) = {structural_risk:.2f}  [{risk_label(structural_risk)}]""")

# 4. Growth Fragility (a16z / Sequoia)
growth_vol   = clamp(growth_std * 2)
seasonal_dep = clamp((q4_pct - 25) * 2, 0, 100)
customer_dep = clamp(top_10_pct)
growth_frag  = clamp(
    growth_vol * 0.35
    + (100 - positive_ratio) * 0.25
    + seasonal_dep * 0.20
    + customer_dep * 0.20
)

print(f"""4. GROWTH FRAGILITY (a16z / Sequoia):
   growth_volatility = clamp({growth_std:.2f}*2) = {growth_vol:.2f}
   momentum_gap      = 100 - {positive_ratio:.2f} = {100-positive_ratio:.2f}
   seasonal_dep      = clamp(({q4_pct:.2f}-25)*2) = {seasonal_dep:.2f}
   customer_dep      = top_10_pct = {top_10_pct:.2f}%
   growth_fragility  = {growth_vol:.2f}*0.35 + {100-positive_ratio:.2f}*0.25 + {seasonal_dep:.2f}*0.20 + {top_10_pct:.2f}*0.20
                     = {growth_vol*0.35:.2f} + {(100-positive_ratio)*0.25:.2f} + {seasonal_dep*0.20:.2f} + {top_10_pct*0.20:.2f}
                     = {growth_frag:.2f}  [{risk_label(growth_frag)}]""")

# 5. Portfolio Risk (Bessemer)
portfolio = round(
    concentration_risk * 0.30
    + operational_vol  * 0.25
    + structural_risk  * 0.25
    + growth_frag      * 0.20,
    2,
)
rdi = round(clamp(100 - portfolio), 2)

print(f"""5. PORTFOLIO RISK (Bessemer ARR framework):
   = {concentration_risk:.2f}*0.30 + {operational_vol:.2f}*0.25 + {structural_risk:.2f}*0.25 + {growth_frag:.2f}*0.20
   = {concentration_risk*0.30:.2f} + {operational_vol*0.25:.2f} + {structural_risk*0.25:.2f} + {growth_frag*0.20:.2f}
   = {portfolio:.2f}  [{risk_label(portfolio)}]

   RDI (Revenue Durability Index) = 100 - {portfolio:.2f} = {rdi:.2f}""")

# ── SUMMARY TABLE ──────────────────────────────────────────────────────────────

print("\n" + "=" * 70)
print("FINAL SCORES — Before vs After")
print("=" * 70)

old = {
    "Concentration Risk": 31.94,
    "Operational Vol":     0.00,
    "Structural Risk":    38.71,
    "Growth Fragility":   63.03,
    "Portfolio Risk":     33.42,
}
new_scores = {
    "Concentration Risk": concentration_risk,
    "Operational Vol":    operational_vol,
    "Structural Risk":    structural_risk,
    "Growth Fragility":   growth_frag,
    "Portfolio Risk":     portfolio,
}

print(f"\n  {'Index':<25} {'Old':>7} {'Label':>12}  {'New':>7} {'Label':>12}  {'Change':>8}")
print(f"  {'-'*70}")
for name in old:
    o  = old[name]
    n  = round(new_scores[name], 2)
    ol = risk_label(o) if name != "Portfolio Risk" else risk_label(o)
    nl = risk_label(n)
    ch = f"{n-o:+.2f}"
    print(f"  {name:<25} {o:>7.2f} {ol:>12}  {n:>7.2f} {nl:>12}  {ch:>8}")

print(f"\n  {'RDI (durability)':25} {'(old ScoringEngine)':>20}  {rdi:>7.2f}")

print(f"""
KEY IMPROVEMENTS:
  - Operational Volatility: 0.00 -> {operational_vol:.2f} (daily CV+VaR, no longer zero)
  - Growth Fragility: 63.03 -> {growth_frag:.2f} (realistic, a16z framework)
  - Concentration Risk: now uses HHI for BOTH customer and product dependency
  - Structural Risk: now uses 4 independent revenue-health signals
""")

# ── SCALE INTERPRETATION ───────────────────────────────────────────────────────
print("=" * 70)
print("SCALE INTERPRETATION (all indices)")
print("=" * 70)
print("   0 - 24   Low        (healthy, no action needed)")
print("  25 - 39   Moderate   (watch carefully, minor mitigations)")
print("  40 - 59   Elevated   (active mitigation recommended)")
print("  60 - 100  High       (urgent action required)")
