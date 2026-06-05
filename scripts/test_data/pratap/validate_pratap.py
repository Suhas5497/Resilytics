"""
Validation for Pratap Auto Parts dataset.
Checks revenue targets, concentration, seasonality, returns, messiness, data integrity.
"""

import csv
from pathlib import Path
from collections import defaultdict
from datetime import date

DATA_DIR = Path(__file__).parent
PASS = "[PASS]"
FAIL = "[FAIL]"
WARN = "[WARN]"

errors   = []
warnings = []
passes   = []

def check(cond, label, detail="", is_warn=False):
    if cond:
        passes.append(f"  {PASS}  {label}")
    else:
        msg = f"  {FAIL}  {label}"
        if detail:
            msg += f"  — {detail}"
        if is_warn:
            warnings.append(msg.replace(FAIL, WARN))
        else:
            errors.append(msg)


def load_csv(path: Path) -> list[dict]:
    with open(path, encoding="utf-8") as f:
        return list(csv.DictReader(f))


def revenue(row):
    try:
        return float(row["revenue"])
    except (ValueError, KeyError):
        return 0.0


def is_return(row):
    return row.get("return_flag", "").strip().lower() in ("true", "1", "yes")


# ─────────────────────────────────────────────────────────────────────────────
print("=" * 64)
print("  PRATAP AUTO PARTS — DATASET VALIDATION")
print("=" * 64)

# ── 1. All required files exist ───────────────────────────────────────────────
print("\n[1] FILE EXISTENCE")
required_files = [
    "pratap_2019.csv", "pratap_2020.csv", "pratap_2021.csv",
    "pratap_2022.csv", "pratap_2023.csv", "pratap_2024.csv",
    "pratap_2019_2022_combined.csv", "pratap_2023_2024_combined.csv",
    "pratap_all_years.csv", "data_story.md",
]
for fname in required_files:
    exists = (DATA_DIR / fname).exists()
    check(exists, f"File exists: {fname}")

# ── 2. Load all FY files ──────────────────────────────────────────────────────
fy_data = {}
for fy in range(2019, 2025):
    path = DATA_DIR / f"pratap_{fy}.csv"
    if path.exists():
        fy_data[fy] = load_csv(path)

# ── 3. Revenue targets ────────────────────────────────────────────────────────
print("\n[2] REVENUE TARGETS (gross, non-return rows)")

TARGETS = {
    2019: (1.75e7, 2.00e7),   # ~1.82 Cr
    2020: (1.00e7, 1.25e7),   # ~1.08–1.12 Cr
    2021: (2.65e7, 2.95e7),   # ~2.81 Cr
    2022: (3.70e7, 4.30e7),   # ~4.02 Cr (C001 crisis reduces from 4.21Cr)
    2023: (1.85e7, 2.20e7),   # ~2.03 Cr
    2024: (3.10e7, 3.70e7),   # ~3.44 Cr
}

for fy, rows in fy_data.items():
    gross = sum(revenue(r) for r in rows if not is_return(r) and revenue(r) > 0)
    lo, hi = TARGETS[fy]
    check(lo <= gross <= hi,
          f"FY{fy} revenue in target range",
          f"Rs {gross/1e7:.4f} Cr  (expected Rs {lo/1e7:.2f}–{hi/1e7:.2f} Cr)")

# ── 4. Customer concentration ─────────────────────────────────────────────────
print("\n[3] CUSTOMER CONCENTRATION")

CONC_TARGETS = {
    2019: ("C001", 10.0, 15.0),   # C001 12%, warn if outside 10–15%
    2020: ("C001", 25.0, 33.0),   # C001 28–30%
    2021: ("C001", 33.0, 40.0),   # C001 36–38%
    2022: ("C001", 36.0, 43.0),   # C001 38–41%
    2023: ("C002", 13.0, 19.0),   # C002 is now top, C001 collapsed
    2024: ("C002", 12.0, 18.0),   # No single customer >18%
}

for fy, rows in fy_data.items():
    normal = [r for r in rows if not is_return(r) and revenue(r) > 0 and r.get("customer_id")]
    total_rev = sum(revenue(r) for r in normal)
    cust_rev = defaultdict(float)
    for r in normal:
        cid = r["customer_id"].replace("-", "")
        cust_rev[cid] += revenue(r)
    sorted_c = sorted(cust_rev.items(), key=lambda x: -x[1])

    expected_top, lo_pct, hi_pct = CONC_TARGETS[fy]
    top_cid, top_rev = sorted_c[0]
    actual_pct = top_rev / total_rev * 100
    check(lo_pct <= actual_pct <= hi_pct,
          f"FY{fy} top customer concentration",
          f"{top_cid} = {actual_pct:.1f}%  (expected {expected_top} {lo_pct:.0f}–{hi_pct:.0f}%)")

    # FY2023+: no single customer >25%
    if fy >= 2023:
        check(actual_pct < 25.0,
              f"FY{fy} no dangerously high concentration",
              f"Top = {top_cid} at {actual_pct:.1f}%")

    # FY2024: top 3 combined < 45%
    if fy == 2024:
        top3_pct = sum(v for _, v in sorted_c[:3]) / total_rev * 100
        check(top3_pct < 45.0,
              f"FY2024 top-3 combined < 45%",
              f"Top-3 = {top3_pct:.1f}%")

# ── 5. COVID collapse ─────────────────────────────────────────────────────────
print("\n[4] COVID LOCKDOWN PATTERN (FY2020-21)")

if 2020 in fy_data:
    rows_2020 = fy_data[2020]
    lockdown_rev = sum(
        revenue(r) for r in rows_2020
        if not is_return(r) and r["date"][:7] in ("2020-04", "2020-05", "2020-06")
    )
    check(lockdown_rev < 800_000,
          "Apr–Jun 2020 near-zero (lockdown)",
          f"Total Apr+May+Jun = Rs {lockdown_rev/1e5:.1f}L  (expected < Rs 8L)")

    # Active customers should be 16
    active = {r["customer_id"].replace("-","") for r in rows_2020
              if not is_return(r) and revenue(r) > 0 and r.get("customer_id")}
    check(14 <= len(active) <= 18,
          "FY2020 active customers ~16",
          f"Found {len(active)} active customers")

# ── 6. C001 crisis Jan–Mar 2023 ───────────────────────────────────────────────
print("\n[5] C001 CRISIS (Jan–Mar 2023, inside FY2022 file)")

if 2022 in fy_data:
    rows_2022 = fy_data[2022]
    c001_jan_mar = sum(
        revenue(r) for r in rows_2022
        if not is_return(r)
        and r["customer_id"].replace("-","") == "C001"
        and r["date"][:7] in ("2023-01", "2023-02", "2023-03")
    )
    c001_aug_sep = sum(
        revenue(r) for r in rows_2022
        if not is_return(r)
        and r["customer_id"].replace("-","") == "C001"
        and r["date"][:7] in ("2022-08", "2022-09")
    )
    ratio = c001_jan_mar / max(c001_aug_sep, 1)
    check(ratio < 0.15,
          "C001 Jan–Mar 2023 << Aug–Sep 2022 (policy shock visible)",
          f"Jan–Mar 2023: Rs {c001_jan_mar/1e5:.1f}L  vs  Aug–Sep 2022: Rs {c001_aug_sep/1e5:.1f}L  (ratio={ratio:.2f})")

    jan23_total = sum(
        revenue(r) for r in rows_2022
        if not is_return(r) and r["date"][:7] == "2023-01"
    )
    nov22_total = sum(
        revenue(r) for r in rows_2022
        if not is_return(r) and r["date"][:7] == "2022-11"
    )
    # Key test: January 2023 must be dramatically lower than November 2022
    # (story: ₹8.2L vs ₹42.7L — a ~80% drop). Even accounting for C001 gap,
    # Jan should be < 30% of Nov revenue.
    drop_ratio = jan23_total / max(nov22_total, 1)
    check(drop_ratio < 0.30,
          "January 2023 is dramatically lower than November 2022 (crisis visible)",
          f"Jan=Rs {jan23_total/1e5:.1f}L  Nov=Rs {nov22_total/1e5:.1f}L  ratio={drop_ratio:.2f}  (expected <0.30)")
    check(jan23_total < 1_200_000,
          "January 2023 total below Rs 12L (well below normal months)",
          f"Actual: Rs {jan23_total/1e5:.1f}L")

# ── 7. Seasonal pattern ───────────────────────────────────────────────────────
print("\n[6] SEASONAL PATTERN")

for fy, rows in fy_data.items():
    normal = [r for r in rows if not is_return(r) and revenue(r) > 0]
    total = sum(revenue(r) for r in normal)
    monsoon = sum(revenue(r) for r in normal if r["date"][5:7] in ("07","08","09"))
    jan_feb = sum(revenue(r) for r in normal if r["date"][5:7] in ("01","02"))
    monsoon_pct = monsoon / total * 100 if total else 0
    jan_feb_pct = jan_feb / total * 100 if total else 0

    # Monsoon should be > Jan/Feb for all non-crisis years
    if fy in (2019, 2021, 2022):
        check(monsoon_pct > 25.0,
              f"FY{fy} monsoon > 25% of annual revenue",
              f"Monsoon = {monsoon_pct:.1f}%")
    if fy == 2023:
        # Monsoon failed — should be low
        check(monsoon_pct < 20.0,
              "FY2023 monsoon revenue collapsed (drought year)",
              f"Monsoon = {monsoon_pct:.1f}%  (expected < 20%)")

# August peak in FY2022
if 2022 in fy_data:
    rows_2022 = fy_data[2022]
    aug_rev = sum(revenue(r) for r in rows_2022
                  if not is_return(r) and r["date"][:7] == "2022-08")
    check(5_500_000 <= aug_rev <= 7_000_000,
          "FY2022 August peak ~Rs 62L (story target)",
          f"August 2022 = Rs {aug_rev/1e5:.1f}L")

# ── 8. Geographic spread ──────────────────────────────────────────────────────
print("\n[7] GEOGRAPHIC DISTRIBUTION")

GEO_TARGETS = {
    2019: (55.0, 62.0, "Pune 58%"),
    2020: (76.0, 84.0, "Pune 79% (other regions almost gone)"),
    2021: (65.0, 75.0, "Pune 71%"),
    2022: (68.0, 76.0, "Pune 73%"),
    2023: (48.0, 60.0, "Pune ~54% (geographic expansion working)"),
    2024: (48.0, 60.0, "Pune ~53%"),
}

for fy, rows in fy_data.items():
    normal = [r for r in rows if not is_return(r) and revenue(r) > 0]
    total = sum(revenue(r) for r in normal)
    pune  = sum(revenue(r) for r in normal if "pune" in r.get("region","").lower())
    pune_pct = pune / total * 100 if total else 0
    lo, hi, label = GEO_TARGETS[fy]
    check(lo <= pune_pct <= hi,
          f"FY{fy} Pune share: {label}",
          f"Actual = {pune_pct:.1f}%  (expected {lo:.0f}–{hi:.0f}%)")

# ── 9. Returns present ────────────────────────────────────────────────────────
print("\n[8] RETURNS")

for fy, rows in fy_data.items():
    ret_rows = [r for r in rows if is_return(r)]
    has_negative = any(revenue(r) < 0 for r in ret_rows)
    min_returns = max(50, int(len(rows) * 0.015))
    check(len(ret_rows) >= min_returns,
          f"FY{fy} returns present (>= {min_returns})",
          f"Found {len(ret_rows)} return rows")
    check(has_negative,
          f"FY{fy} return rows have negative revenue")

# ── 10. Messiness checks ──────────────────────────────────────────────────────
print("\n[9] DATA QUALITY MESSINESS")

for fy, rows in fy_data.items():
    normal = [r for r in rows if not is_return(r) and revenue(r) > 0]
    # customer_id format errors (C-001 style)
    fmt_errors = [r for r in normal if "-" in r.get("customer_id","")]
    # region lowercase
    region_lower = [r for r in normal
                    if r.get("region","") and r["region"] == r["region"].lower()
                    and r["region"] != ""]
    # missing sku_id
    missing_sku = [r for r in normal if not r.get("sku_id","").strip()]

    check(len(fmt_errors) >= 2,
          f"FY{fy} customer_id format errors present",
          f"{len(fmt_errors)} rows with 'C-XXX' format")
    check(len(region_lower) >= 1,
          f"FY{fy} region lowercase entries present",
          f"{len(region_lower)} rows")
    check(1 <= len(missing_sku) <= 6,
          f"FY{fy} missing sku_id (2–3 expected)",
          f"{len(missing_sku)} rows with empty sku_id", is_warn=len(missing_sku)==0)

# ── 11. Zero-sales days ───────────────────────────────────────────────────────
print("\n[10] ZERO-SALES DAYS (Sundays + Holidays)")

for fy, rows in fy_data.items():
    zero_dates = {r["date"] for r in rows if revenue(r) == 0 and not r.get("customer_id","").strip()}
    # Sundays: ~52 per year + 3 national holidays + 1 Diwali
    check(45 <= len(zero_dates) <= 65,
          f"FY{fy} zero-sales days in range 45–65",
          f"Found {len(zero_dates)} zero-sales dates")

    # Verify specific national holidays have zero revenue
    holiday_checks = [
        (f"{fy+1}-01-26", f"Republic Day {fy+1}"),
        (f"{fy}-08-15",   f"Independence Day {fy}"),
        (f"{fy}-10-02",   f"Gandhi Jayanti {fy}"),
    ]
    for hdate, hlabel in holiday_checks:
        date_zero = hdate in zero_dates
        check(date_zero, f"Holiday zero-revenue: {hlabel}", is_warn=True)

# ── 12. Data integrity — no impossible values ─────────────────────────────────
print("\n[11] DATA INTEGRITY")

for fy, rows in fy_data.items():
    normal = [r for r in rows if not is_return(r) and revenue(r) > 0]

    # No negative quantity in normal rows
    neg_qty = [r for r in normal
               if r.get("quantity","") and int(r["quantity"]) < 0]
    check(len(neg_qty) == 0,
          f"FY{fy} no negative quantity in normal transactions",
          f"{len(neg_qty)} violations")

    # Unit price always > 0 where populated
    zero_price = [r for r in normal
                  if r.get("unit_price","") and float(r["unit_price"]) <= 0]
    check(len(zero_price) == 0,
          f"FY{fy} no zero/negative unit_price",
          f"{len(zero_price)} violations")

    # Margin between 0.10 and 0.50 for non-zero rows
    bad_margin = [r for r in normal
                  if r.get("margin","") and not (0.08 <= float(r["margin"]) <= 0.52)]
    check(len(bad_margin) == 0,
          f"FY{fy} margin values in valid range",
          f"{len(bad_margin)} out-of-range")

    # All normal rows have a date
    no_date = [r for r in normal if not r.get("date","").strip()]
    check(len(no_date) == 0,
          f"FY{fy} all rows have date",
          f"{len(no_date)} missing")

    # Date range correct
    dates = sorted(r["date"] for r in normal if r.get("date"))
    expected_start = f"{fy}-04-01"
    expected_end   = f"{fy+1}-03-31"
    if dates:
        check(dates[0] >= expected_start,
              f"FY{fy} dates start April {fy}",
              f"Earliest date: {dates[0]}")
        check(dates[-1] <= expected_end,
              f"FY{fy} dates end March {fy+1}",
              f"Latest date: {dates[-1]}")

# ── 13. Combined files row-count consistency ──────────────────────────────────
print("\n[12] COMBINED FILES")

combined_first  = load_csv(DATA_DIR / "pratap_2019_2022_combined.csv")
combined_second = load_csv(DATA_DIR / "pratap_2023_2024_combined.csv")
all_years       = load_csv(DATA_DIR / "pratap_all_years.csv")

expected_first  = sum(len(fy_data[fy]) for fy in [2019,2020,2021,2022])
expected_second = sum(len(fy_data[fy]) for fy in [2023,2024])
expected_all    = sum(len(fy_data[fy]) for fy in range(2019,2025))

check(len(combined_first) == expected_first,
      "2019–2022 combined row count matches sum of individual files",
      f"{len(combined_first)} vs expected {expected_first}")
check(len(combined_second) == expected_second,
      "2023–2024 combined row count matches sum of individual files",
      f"{len(combined_second)} vs expected {expected_second}")
check(len(all_years) == expected_all,
      "all_years row count matches sum of all FY files",
      f"{len(all_years)} vs expected {expected_all}")

# Combined files must be sorted by date
dates_cf = [r["date"] for r in combined_first if r.get("date")]
check(dates_cf == sorted(dates_cf),
      "2019–2022 combined is sorted by date")
dates_ay = [r["date"] for r in all_years if r.get("date")]
check(dates_ay == sorted(dates_ay),
      "all_years is sorted by date")

# ─────────────────────────────────────────────────────────────────────────────
print("\n" + "=" * 64)
print("  VALIDATION SUMMARY")
print("=" * 64)
print(f"  Passed : {len(passes)}")
print(f"  Warnings: {len(warnings)}")
print(f"  Failed : {len(errors)}")

if warnings:
    print("\n  WARNINGS:")
    for w in warnings:
        print(w)

if errors:
    print("\n  FAILURES:")
    for e in errors:
        print(e)
else:
    print("\n  All critical checks passed.")

print()
