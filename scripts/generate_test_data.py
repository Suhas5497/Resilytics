"""
Generate comprehensive test datasets for Resilytics.

Output: scripts/test_data/
  - sales_data.csv
  - customers.csv
  - products.csv
  - monthly_kpis.csv
  - resilytics_decision_grade_sales_demo.csv
"""
from __future__ import annotations

import csv
import math
import os
import random
from datetime import date, timedelta
from pathlib import Path

SEED = 42
random.seed(SEED)


def _generate_timestamp(d: date) -> str:
    """Random business-hours timestamp (08:00–20:59) for a given date."""
    hour   = random.randint(8, 20)
    minute = random.randint(0, 59)
    second = random.randint(0, 59)
    return f"{d.isoformat()} {hour:02d}:{minute:02d}:{second:02d}"

OUT_DIR = Path(__file__).parent / "test_data"
OUT_DIR.mkdir(parents=True, exist_ok=True)

# ── Constants ─────────────────────────────────────────────────────────────────

REGIONS   = ["North", "South", "East", "West"]
CHANNELS  = ["Online", "Retail", "Wholesale"]
INDUSTRIES = ["Retail", "Manufacturing", "Tech", "Healthcare"]
PAYMENT_TERMS = ["Net30", "Net60", "Net90"]
CHURN_RISK    = ["Low", "Medium", "High"]

CITIES = [
    ("Mumbai", "Maharashtra"), ("Delhi", "Delhi"), ("Bangalore", "Karnataka"),
    ("Hyderabad", "Telangana"), ("Chennai", "Tamil Nadu"), ("Kolkata", "West Bengal"),
    ("Pune", "Maharashtra"), ("Ahmedabad", "Gujarat"), ("Jaipur", "Rajasthan"),
    ("Surat", "Gujarat"), ("Lucknow", "Uttar Pradesh"), ("Kanpur", "Uttar Pradesh"),
    ("Nagpur", "Maharashtra"), ("Indore", "Madhya Pradesh"), ("Bhopal", "Madhya Pradesh"),
    ("Visakhapatnam", "Andhra Pradesh"), ("Patna", "Bihar"), ("Vadodara", "Gujarat"),
    ("Ludhiana", "Punjab"), ("Agra", "Uttar Pradesh"),
]

COMPANY_NAMES = [
    "Apex Ventures", "BlueStar Industries", "Cascade Systems", "DeltaForce Tech",
    "Emerald Solutions", "Falcon Enterprises", "GlobalEdge Corp", "HorizonPeak Ltd",
    "Innovate Hub", "Jetstream Analytics", "Keystone Partners", "Luminary Tech",
    "Momentum Group", "NexGen Solutions", "Orbit Technologies", "Pinnacle Services",
    "QuantumLeap Inc", "Radiant Systems", "Stellar Commerce", "TurboGrowth Ltd",
    "Unified Dynamics", "Vertex Analytics", "Waveform Tech", "Xenith Corp",
    "Yield Masters", "Zenith Consulting", "Alphanet Systems", "Brightway Corp",
    "Clearview Tech", "DataStream Inc", "EfficientOps Ltd", "Frontline Solutions",
    "GrowthAxis Corp", "Highpoint Analytics", "Infinity Systems", "JetAge Tech",
    "KineticForce Ltd", "LaunchPad Inc", "MegaCorp Solutions", "NorthStar Tech",
    "Openwave Systems", "Pathfinder Corp", "QualityFirst Ltd", "RapidGrowth Inc",
    "SmartEdge Tech", "TechBridge Corp", "UrbanWave Ltd", "VantagePoint Inc",
    "Westside Systems", "XcelRate Corp",
]

PRODUCT_NAMES = [
    ("Decision OS Platform", "Software"), ("Risk Analytics Engine", "Software"),
    ("Executive Dashboard", "Software"), ("Shock Simulator Pro", "Software"),
    ("Intelligence API", "Software"), ("Data Connector Suite", "Hardware"),
    ("Analytics Workstation", "Hardware"), ("Edge Processing Unit", "Hardware"),
    ("Implementation Services", "Services"), ("Custom Integration", "Services"),
    ("Data Migration Service", "Services"), ("Training & Onboarding", "Services"),
    ("Premier Support Plan", "Support"), ("Enterprise SLA Pack", "Support"),
    ("24x7 Monitoring", "Support"), ("Compliance Audit Service", "Services"),
    ("Forecasting Module", "Software"), ("Scenario Planner", "Software"),
    ("KPI Builder", "Software"), ("Reporting Toolkit", "Software"),
]


# ── Revenue weight helpers ────────────────────────────────────────────────────

def _day_multiplier(d: date) -> float:
    """Combine weekend dip + monthly seasonality + Q4 spike."""
    mult = 1.0
    # Weekend dip
    if d.weekday() >= 5:
        mult *= 0.80
    # Monthly seasonality: peaks mid-month and end of month (billing cycles)
    dom = d.day
    if dom in range(13, 18) or dom in range(27, 32):
        mult *= 1.12
    # Q4 holiday spike (Nov + Dec)
    if d.month in (11, 12):
        mult *= 1.30
    # Slight Q3 dip (summer slowdown Jul-Aug)
    if d.month in (7, 8):
        mult *= 0.92
    return mult


def _build_customer_weights(n_customers: int = 50) -> list[float]:
    """Top 3 customers = ~40 % of total revenue."""
    weights = [random.uniform(0.5, 1.5) for _ in range(n_customers)]
    # Boost top 3
    top3_target = 0.40
    for i in range(3):
        weights[i] = sum(weights) * (top3_target / 3) / (1 - top3_target + top3_target / 3)
    total = sum(weights)
    return [w / total for w in weights]


def _build_product_weights(n_products: int = 20) -> list[float]:
    """Top 2 products = ~50 % of total revenue."""
    weights = [random.uniform(0.3, 1.0) for _ in range(n_products)]
    top2_target = 0.50
    for i in range(2):
        weights[i] = sum(weights) * (top2_target / 2) / (1 - top2_target + top2_target / 2)
    total = sum(weights)
    return [w / total for w in weights]


# ── Generate customers.csv ────────────────────────────────────────────────────

def generate_customers() -> list[dict]:
    customers = []
    for i in range(50):
        cid = f"C{i+1:03d}"
        city, state = CITIES[i % len(CITIES)]
        start = date(2022, random.randint(1, 12), random.randint(1, 28))
        end   = date(2026, random.randint(1, 12), random.randint(1, 28))
        monthly_rev = round(random.uniform(10_000, 200_000), 2)
        customers.append({
            "customer_id":       cid,
            "company_name":      COMPANY_NAMES[i],
            "industry":          random.choice(INDUSTRIES),
            "city":              city,
            "state":             state,
            "monthly_revenue":   monthly_rev,
            "contract_start_date": start.isoformat(),
            "contract_end_date":   end.isoformat(),
            "churn_risk":        random.choice(CHURN_RISK),
            "payment_terms":     random.choice(PAYMENT_TERMS),
        })
    return customers


# ── Generate products.csv ─────────────────────────────────────────────────────

def generate_products() -> list[dict]:
    products = []
    for i, (name, category) in enumerate(PRODUCT_NAMES):
        pid        = f"P{i+1:03d}"
        unit_price = round(random.uniform(500, 25_000), 2)
        cost_price = round(unit_price * random.uniform(0.35, 0.60), 2)
        margin     = round((unit_price - cost_price) / unit_price * 100, 1)
        units_ytd  = random.randint(50, 2000)
        rev_ytd    = round(units_ytd * unit_price, 2)
        growth     = round(random.uniform(-5, 40), 1)
        products.append({
            "product_id":     pid,
            "product_name":   name,
            "category":       category,
            "unit_price":     unit_price,
            "cost_price":     cost_price,
            "margin_pct":     margin,
            "units_sold_ytd": units_ytd,
            "revenue_ytd":    rev_ytd,
            "growth_rate":    growth,
        })
    return products


# ── Generate sales_data.csv ───────────────────────────────────────────────────

def generate_sales(customer_weights: list[float], product_weights: list[float]) -> list[dict]:
    rows = []
    start = date(2025, 1, 1)
    for day_offset in range(365):
        d = start + timedelta(days=day_offset)
        mult = _day_multiplier(d)
        base_rev = random.uniform(50_000, 150_000) * mult

        # Pick customer and product proportionally
        cust_idx = random.choices(range(50), weights=customer_weights, k=1)[0]
        prod_idx = random.choices(range(20), weights=product_weights, k=1)[0]

        revenue  = round(base_rev, 2)
        cost_pct = random.uniform(0.60, 0.70)
        cost     = round(revenue * cost_pct, 2)
        profit   = round(revenue - cost, 2)
        units    = random.randint(100, 500)

        rows.append({
            "date":        d.isoformat(),
            "revenue":     revenue,
            "units_sold":  units,
            "customer_id": f"C{cust_idx+1:03d}",
            "product_id":  f"P{prod_idx+1:03d}",
            "region":      random.choice(REGIONS),
            "channel":     random.choice(CHANNELS),
            "cost":        cost,
            "profit":      profit,
        })
    return rows


# ── Generate monthly_kpis.csv ─────────────────────────────────────────────────

def generate_monthly_kpis(sales_rows: list[dict]) -> list[dict]:
    from collections import defaultdict

    monthly: dict[str, dict] = defaultdict(lambda: {
        "revenue": 0.0, "cost": 0.0, "customers": set(),
    })

    for row in sales_rows:
        m = row["date"][:7]
        monthly[m]["revenue"]   += row["revenue"]
        monthly[m]["cost"]      += row["cost"]
        monthly[m]["customers"].add(row["customer_id"])

    months = sorted(monthly.keys())
    prev_rev = None
    kpis = []
    for i, m in enumerate(months):
        rev      = round(monthly[m]["revenue"], 2)
        cost     = round(monthly[m]["cost"], 2)
        profit   = round(rev - cost, 2)
        margin   = round(profit / rev * 100, 1) if rev else 0
        cust_cnt = len(monthly[m]["customers"])
        new_cust = random.randint(1, 5)
        churned  = random.randint(0, 2)
        arpc     = round(rev / cust_cnt, 2) if cust_cnt else 0
        mom      = round((rev - prev_rev) / prev_rev * 100, 1) if prev_rev else 0.0
        yoy      = round(random.uniform(8, 35), 1)
        op_cost  = round(cost * random.uniform(0.10, 0.18), 2)
        mkt      = round(rev * random.uniform(0.04, 0.08), 2)
        headcount = random.randint(8, 20)
        top_cust_conc = round(random.uniform(35, 50), 1)
        top_prod_conc = round(random.uniform(45, 60), 1)

        kpis.append({
            "month":                          m,
            "total_revenue":                  rev,
            "total_cost":                     cost,
            "gross_profit":                   profit,
            "gross_margin_pct":               margin,
            "customer_count":                 cust_cnt,
            "new_customers":                  new_cust,
            "churned_customers":              churned,
            "avg_revenue_per_customer":       arpc,
            "revenue_growth_mom":             mom,
            "revenue_growth_yoy":             yoy,
            "top_customer_concentration_pct": top_cust_conc,
            "top_product_concentration_pct":  top_prod_conc,
            "operational_cost":               op_cost,
            "marketing_spend":                mkt,
            "sales_headcount":                headcount,
        })
        prev_rev = rev

    return kpis


# ── Generate decision-grade demo CSV ─────────────────────────────────────────

def generate_decision_grade(sales_rows: list[dict]) -> list[dict]:
    """
    Columns are chosen to match ColumnMappingRegistry.DEFAULT_MAPPINGS["csv"]:
      date           -> timestamp  (alias "date")
      sku_id         -> sku_id     (exact canonical name)
      quantity       -> quantity   (exact canonical name)
      price_per_unit -> price_per_unit (exact canonical name)
      revenue        -> revenue_amount (alias "revenue")
      margin         -> margin     (alias "margin", stored as absolute Rs amount)
      region         -> region
      channel        -> channel
      customer_id    -> customer_id
    All 7 REQUIRED_CANONICAL_COLUMNS are covered.
    """
    rows = []
    for r in sales_rows:
        gross_profit   = round(r["revenue"] - r["cost"], 2)
        price_per_unit = round(r["revenue"] / r["units_sold"], 2) if r["units_sold"] else 0.0
        rows.append({
            # Timestamp with random business hour → hour_of_day spread across 8–20
            "date":           _generate_timestamp(date.fromisoformat(r["date"])),
            "sku_id":         r["product_id"],
            "quantity":       r["units_sold"],
            "price_per_unit": price_per_unit,
            "revenue":        r["revenue"],
            "margin":         gross_profit,
            "region":         r["region"],
            "channel":        r["channel"],
            "customer_id":    r["customer_id"],
        })
    return rows


# ── CSV writer ────────────────────────────────────────────────────────────────

def write_csv(filename: str, rows: list[dict]) -> Path:
    path = OUT_DIR / filename
    with open(path, "w", newline="", encoding="utf-8") as f:
        writer = csv.DictWriter(f, fieldnames=list(rows[0].keys()))
        writer.writeheader()
        writer.writerows(rows)
    return path


# ── Summary stats ─────────────────────────────────────────────────────────────

def print_summary(sales: list[dict], customers: list[dict], products: list[dict], kpis: list[dict]) -> None:
    from collections import defaultdict

    total_rev = sum(r["revenue"] for r in sales)
    print(f"\n{'='*60}")
    print("  RESILYTICS TEST DATASET — SUMMARY")
    print(f"{'='*60}")
    print(f"\n  Total 2025 Revenue:  Rs.{total_rev:>15,.0f}")
    print(f"  Sales rows:          {len(sales):>6,}  (365 daily records)")
    print(f"  Customers:           {len(customers):>6,}")
    print(f"  Products:            {len(products):>6,}")
    print(f"  Monthly KPI rows:    {len(kpis):>6,}")

    # Top 5 customers
    cust_rev: dict[str, float] = defaultdict(float)
    for r in sales:
        cust_rev[r["customer_id"]] += r["revenue"]
    top_custs = sorted(cust_rev.items(), key=lambda x: x[1], reverse=True)[:5]
    cust_map  = {c["customer_id"]: c["company_name"] for c in customers}

    print(f"\n  Top 5 Customers by Revenue")
    print(f"  {'ID':<7} {'Company':<30} {'Revenue':>15}  {'Share':>6}")
    print(f"  {'-'*62}")
    for cid, rev in top_custs:
        share = rev / total_rev * 100
        print(f"  {cid:<7} {cust_map.get(cid, cid):<30} Rs.{rev:>13,.0f}  {share:>5.1f}%")

    top3_share = sum(r for _, r in top_custs[:3]) / total_rev * 100
    print(f"\n  Top-3 customer concentration: {top3_share:.1f}%")

    # Top 5 products
    prod_rev: dict[str, float] = defaultdict(float)
    for r in sales:
        prod_rev[r["product_id"]] += r["revenue"]
    top_prods = sorted(prod_rev.items(), key=lambda x: x[1], reverse=True)[:5]
    prod_map  = {p["product_id"]: p["product_name"] for p in products}

    print(f"\n  Top 5 Products by Revenue")
    print(f"  {'ID':<7} {'Product':<35} {'Revenue':>15}  {'Share':>6}")
    print(f"  {'-'*67}")
    for pid, rev in top_prods:
        share = rev / total_rev * 100
        print(f"  {pid:<7} {prod_map.get(pid, pid):<35} Rs.{rev:>13,.0f}  {share:>5.1f}%")

    top2_share = sum(r for _, r in top_prods[:2]) / total_rev * 100
    print(f"\n  Top-2 product concentration: {top2_share:.1f}%")

    # Monthly revenue trend
    from collections import defaultdict as dd
    monthly_rev: dict[str, float] = dd(float)
    for r in sales:
        monthly_rev[r["date"][:7]] += r["revenue"]

    print(f"\n  Monthly Revenue Trend")
    print(f"  {'Month':<10} {'Revenue':>15}  {'Bar'}")
    print(f"  {'-'*50}")
    max_rev = max(monthly_rev.values())
    for m in sorted(monthly_rev):
        rev = monthly_rev[m]
        bar = "#" * int(rev / max_rev * 30)
        print(f"  {m:<10} Rs.{rev:>13,.0f}  {bar}")

    print(f"\n{'='*60}\n")


# ── Main ──────────────────────────────────────────────────────────────────────

def main() -> None:
    print("Generating test data...")

    cust_weights = _build_customer_weights()
    prod_weights = _build_product_weights()

    customers = generate_customers()
    products  = generate_products()
    sales     = generate_sales(cust_weights, prod_weights)
    kpis      = generate_monthly_kpis(sales)
    decision  = generate_decision_grade(sales)

    write_csv("customers.csv", customers)
    print("  +customers.csv")

    write_csv("products.csv", products)
    print("  +products.csv")

    write_csv("sales_data.csv", sales)
    print("  +sales_data.csv")

    write_csv("monthly_kpis.csv", kpis)
    print("  +monthly_kpis.csv")

    write_csv("resilytics_decision_grade_sales_demo.csv", decision)
    print("  +resilytics_decision_grade_sales_demo.csv")

    print_summary(sales, customers, products, kpis)

    print(f"All files saved to: {OUT_DIR.resolve()}\n")


if __name__ == "__main__":
    main()
