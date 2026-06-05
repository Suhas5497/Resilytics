"""
Pratap Auto Parts Pvt. Ltd. - Realistic 6-year sales dataset generator.
Financial year: April to March.
Covers FY2019-20 through FY2024-25.
"""

import csv
import random
from datetime import date, timedelta
from pathlib import Path

random.seed(42)

OUT_DIR = Path(__file__).parent

# ── SKU catalogue ──────────────────────────────────────────────────────────────
SKUS = {
    "BP001": {"margin": (0.22, 0.28), "base_price": (320, 480)},
    "BP002": {"margin": (0.22, 0.28), "base_price": (650, 950)},
    "FI001": {"margin": (0.18, 0.24), "base_price": (85, 140)},
    "FI002": {"margin": (0.18, 0.24), "base_price": (120, 200)},
    "FI003": {"margin": (0.18, 0.24), "base_price": (95, 160)},
    "EO001": {"margin": (0.12, 0.16), "base_price": (620, 820)},
    "EO002": {"margin": (0.12, 0.16), "base_price": (1100, 1500)},
    "BE001": {"margin": (0.25, 0.32), "base_price": (480, 720)},
    "BE002": {"margin": (0.25, 0.32), "base_price": (180, 280)},
    "BA001": {"margin": (0.14, 0.18), "base_price": (2200, 2800)},
    "BA002": {"margin": (0.14, 0.18), "base_price": (3800, 4600)},
    "SP001": {"margin": (0.20, 0.26), "base_price": (280, 420)},
    "AC001": {"margin": (0.28, 0.35), "base_price": (4200, 6500)},
    "AC002": {"margin": (0.28, 0.35), "base_price": (320, 580)},
    "WI001": {"margin": (0.30, 0.38), "base_price": (180, 320)},
    "CL001": {"margin": (0.24, 0.30), "base_price": (1800, 2800)},
    "CL002": {"margin": (0.24, 0.30), "base_price": (3200, 4800)},
    "MG001": {"margin": (0.35, 0.45), "base_price": (45, 120)},
}

SKU_LIST = list(SKUS.keys())

# ── Customer catalogue ─────────────────────────────────────────────────────────
CUSTOMERS = {
    "C001": {"region": "Pune",       "seg": "OEM"},
    "C002": {"region": "Pune",       "seg": "OEM"},
    "C003": {"region": "Pune",       "seg": "medium"},
    "C004": {"region": "Pune",       "seg": "medium"},
    "C005": {"region": "Pune",       "seg": "medium"},
    "C006": {"region": "Pune",       "seg": "medium"},
    "C007": {"region": "Pune",       "seg": "medium"},
    "C008": {"region": "Pune",       "seg": "medium"},
    "C009": {"region": "Pune",       "seg": "medium"},
    "C010": {"region": "Pune",       "seg": "medium"},
    "C011": {"region": "Pune",       "seg": "small"},
    "C012": {"region": "Pune",       "seg": "small"},
    "C013": {"region": "Pune",       "seg": "small"},
    "C014": {"region": "Pune",       "seg": "small"},
    "C015": {"region": "Pune",       "seg": "small"},
    "C016": {"region": "Pune",       "seg": "small"},
    "C017": {"region": "Pune",       "seg": "small"},
    "C018": {"region": "Pune",       "seg": "small"},
    "C019": {"region": "Nashik",     "seg": "medium"},
    "C020": {"region": "Nashik",     "seg": "medium"},
    "C021": {"region": "Nashik",     "seg": "small"},
    "C022": {"region": "Nashik",     "seg": "small"},
    "C023": {"region": "Aurangabad", "seg": "medium"},
    "C024": {"region": "Aurangabad", "seg": "small"},
    "C025": {"region": "Aurangabad", "seg": "small"},
    "C026": {"region": "Mumbai",     "seg": "small"},
    "C027": {"region": "Mumbai",     "seg": "small"},
    "C028": {"region": "Mumbai",     "seg": "small"},
    "C029": {"region": "Pune",       "seg": "large_new"},
    "C030": {"region": "Nashik",     "seg": "large_new"},
    "C031": {"region": "Mumbai",     "seg": "large_new"},
    "C032": {"region": "Pune",       "seg": "small"},
    "C033": {"region": "Pune",       "seg": "small"},
    "C034": {"region": "Pune",       "seg": "small"},
    "C035": {"region": "Nashik",     "seg": "small"},
    "C036": {"region": "Nashik",     "seg": "small"},
    "C037": {"region": "Aurangabad", "seg": "small"},
    "C038": {"region": "Aurangabad", "seg": "small"},
    "C039": {"region": "Mumbai",     "seg": "small"},
    "C040": {"region": "Mumbai",     "seg": "small"},
    "C041": {"region": "Mumbai",     "seg": "medium"},
    "C042": {"region": "Nashik",     "seg": "medium"},
    "C043": {"region": "Aurangabad", "seg": "medium"},
    "C044": {"region": "Pune",       "seg": "small"},
    "C045": {"region": "Pune",       "seg": "small"},
    "C046": {"region": "Nashik",     "seg": "small"},
    "C047": {"region": "Aurangabad", "seg": "small"},
    "C048": {"region": "Mumbai",     "seg": "small"},
}

# ── Holidays / zero-revenue dates ──────────────────────────────────────────────
FIXED_HOLIDAYS = {(1, 26), (8, 15), (10, 2)}
DIWALI = {
    2019: date(2019, 10, 27), 2020: date(2020, 11, 14),
    2021: date(2021, 11, 4),  2022: date(2022, 10, 24),
    2023: date(2023, 11, 12), 2024: date(2024, 11, 1),
}

def is_zero_day(d: date) -> bool:
    if d.weekday() == 6:
        return True
    if (d.month, d.day) in FIXED_HOLIDAYS:
        return True
    if DIWALI.get(d.year) == d:
        return True
    return False


# ── Monthly revenue targets (FY key = April calendar year) ────────────────────
MONTHLY_TARGETS = {
    # FY2019-20: Healthy start. Total 1.82Cr
    2019: {4:1_190_000, 5:1_260_000, 6:1_130_000,
           7:1_510_000, 8:1_665_000, 9:1_550_000,
           10:1_770_000,11:1_820_000,12:1_530_000,
           1:1_485_000, 2:1_360_000, 3:1_930_000},
    # FY2020-21: COVID disaster. Total 1.08Cr
    # Story gives exact: Apr=2.1L, May=1.85L, Jun=3.2L
    2020: {4:210_000,  5:185_000,  6:320_000,
           7:540_000,  8:720_000,  9:910_000,
           10:1_200_000,11:1_480_000,12:1_630_000,
           1:1_320_000, 2:1_205_000, 3:1_480_000},
    # FY2021-22: Recovery illusion. Total 2.81Cr
    2021: {4:1_560_000, 5:1_750_000, 6:1_940_000,
           7:3_120_000, 8:3_450_000, 9:2_695_000,
           10:2_265_000,11:2_590_000,12:2_265_000,
           1:2_155_000, 2:2_050_000, 3:2_260_000},
    # FY2022-23: Peak Apr-Dec 2022 + C001 crisis Jan-Mar 2023. Total 4.21Cr
    # Aug peak = 62L as in story. Scale up Apr-Dec to hit 4.21Cr total.
    2022: {4:2_700_000, 5:3_150_000, 6:3_480_000,
           7:5_060_000, 8:6_200_000, 9:6_180_000,
           10:3_600_000,11:4_270_000,12:3_820_000,
           1:820_000,  2:910_000,  3:1_140_000},
    # FY2023-24: Crisis + rebuilding. Story exact monthly values.
    # Apr-Dec 2023 from "YEAR 2023" pattern; Jan-Mar 2024 from "YEAR 2024" pattern
    2023: {4:1_280_000, 5:1_320_000, 6:940_000,
           7:1_020_000, 8:780_000,  9:1_410_000,
           10:1_840_000,11:2_230_000,12:2_720_000,
           1:1_940_000, 2:2_120_000, 3:2_680_000},
    # FY2024-25: Full recovery. Apr-Dec 2024 from "YEAR 2024" pattern; Jan-Mar 2025 extrapolated.
    2024: {4:2_210_000, 5:2_430_000, 6:2_380_000,
           7:2_640_000, 8:2_820_000, 9:2_710_000,
           10:2_480_000,11:3_240_000,12:3_750_000,
           1:2_800_000, 2:3_100_000, 3:3_840_000},
}


# ── Customer revenue shares per FY (must sum to 1.0) ──────────────────────────
def get_customer_shares(fy: int) -> dict:
    """
    Returns {customer_id: fraction_of_annual_revenue}.
    Fractions are normalised inside this function so they always sum to 1.
    Only customers listed here are active for that FY.
    """
    raw: dict
    if fy == 2019:
        # 48 active customers — healthy spread, top customer ~12%
        # Regional target: Pune 58%, Nashik 22%, Aurangabad 12%, Mumbai 8%
        raw = {
            # Pune OEM (22%)
            "C001":0.120,"C002":0.100,
            # Pune medium (20%)
            "C003":0.035,"C004":0.032,"C005":0.030,"C006":0.028,
            "C007":0.026,"C008":0.024,"C009":0.022,"C010":0.020,
            # Pune small (10%)
            "C011":0.017,"C012":0.016,"C013":0.015,"C014":0.014,
            "C015":0.013,"C016":0.012,"C017":0.011,"C018":0.010,
            # Pune extras small (6%)
            "C032":0.009,"C033":0.008,"C034":0.007,"C044":0.006,"C045":0.005,
            # Nashik (22%)
            "C019":0.072,"C020":0.056,"C021":0.026,"C022":0.022,
            "C035":0.020,"C036":0.016,"C046":0.010,
            # Aurangabad (12%)
            "C023":0.042,"C024":0.022,"C025":0.018,
            "C037":0.015,"C038":0.012,"C047":0.009,
            # Mumbai (8%)
            "C026":0.022,"C027":0.018,"C028":0.014,
            "C039":0.008,"C040":0.007,"C048":0.007,
        }
    elif fy == 2020:
        # Only 16 active — COVID wiped out 32 small customers
        # C001+C002 dominate: 28%+24%=52%. Pune target 79%, non-Pune 21%
        raw = {
            "C001":0.280,"C002":0.240,
            # Pune medium survivors
            "C003":0.055,"C004":0.050,"C005":0.040,"C006":0.035,
            "C007":0.025,"C008":0.022,
            "C011":0.015,"C012":0.013,
            # Nashik (survived with Tata/Maruti support chains)
            "C019":0.060,"C020":0.050,
            "C021":0.020,
            # Aurangabad
            "C023":0.040,
            "C024":0.012,
            # Mumbai
            "C026":0.010,
        }
    elif fy == 2021:
        # 22 active — C001=38%, C002=22%, danger hidden in growth
        # Pune 71%, Nashik 18%, Aur+Mumbai 11%
        raw = {
            "C001":0.380,"C002":0.220,
            # Pune medium/small (11% after C001/C002)
            "C003":0.022,"C004":0.020,"C005":0.018,"C006":0.015,
            "C007":0.013,"C008":0.011,
            "C009":0.007,"C010":0.006,"C011":0.005,"C012":0.004,
            # Nashik (18%)
            "C019":0.070,"C020":0.058,"C035":0.022,"C036":0.018,
            "C021":0.016,"C022":0.013,
            # Aurangabad (7%)
            "C023":0.050,"C037":0.020,"C038":0.018,
            # Mumbai (4%)
            "C026":0.022,"C027":0.018,
        }
    elif fy == 2022:
        # 28 active — C001=41% CRITICAL concentration
        # Regional target: Pune 73%, Nashik 16%, Aurangabad 7%, Mumbai 4%
        # Non-Pune must be boosted to ~27% of total
        raw = {
            # Pune OEM — the dangerous concentration
            "C001":0.410,"C002":0.190,
            # Pune medium/small — reduced to hit 73% total Pune
            "C003":0.022,"C004":0.020,"C005":0.018,"C006":0.015,
            "C007":0.013,"C008":0.012,
            "C009":0.006,"C010":0.005,
            "C011":0.004,"C012":0.003,
            "C032":0.007,"C033":0.006,
            # Nashik (16%)
            "C019":0.065,"C020":0.051,"C035":0.025,"C036":0.021,
            "C021":0.012,"C022":0.012,
            # Aurangabad (7%)
            "C023":0.025,"C037":0.014,"C038":0.012,
            # Mumbai (4%)
            "C026":0.012,"C027":0.012,"C028":0.009,
            "C039":0.007,"C040":0.005,
        }
    elif fy == 2023:
        # Crisis: C001 nearly gone (new policy). Geographic expansion saves Vikram.
        # Monthly targets for Jan-Mar 2023 already reflect C001 drop.
        # This share is applied proportionally — C001's monthly slice is further
        # reduced in Jan/Feb/Mar via CRISIS_MONTHS handling in generate_fy.
        raw = {
            "C001":0.038,"C002":0.160,
            "C003":0.068,"C004":0.062,"C005":0.054,"C006":0.044,
            "C007":0.036,"C008":0.030,
            "C019":0.058,"C020":0.052,"C042":0.042,
            "C021":0.018,"C022":0.016,"C035":0.018,"C036":0.015,
            "C023":0.044,"C043":0.038,"C037":0.020,"C038":0.017,
            "C041":0.038,"C026":0.023,"C027":0.019,"C028":0.016,
            "C039":0.014,"C040":0.011,
            "C032":0.011,"C033":0.009,
            "C009":0.011,"C010":0.009,
            "C011":0.007,
        }
    elif fy == 2024:
        # Recovery: C029/C030/C031 added, no single customer >18%
        raw = {
            "C001":0.015,"C002":0.150,
            "C029":0.120,"C030":0.100,"C031":0.090,
            "C003":0.052,"C004":0.047,"C005":0.040,"C006":0.034,
            "C007":0.028,"C008":0.023,
            "C019":0.038,"C020":0.032,"C042":0.028,"C046":0.016,
            "C021":0.013,"C022":0.011,
            "C023":0.024,"C043":0.020,"C047":0.014,
            "C041":0.020,"C026":0.015,"C027":0.012,"C048":0.011,
            "C039":0.009,"C040":0.007,
            "C032":0.008,"C033":0.007,
            "C009":0.008,"C010":0.006,
            "C044":0.006,"C045":0.005,
            "C037":0.007,"C038":0.006,"C028":0.006,
        }
    else:
        raw = {}

    # Normalise so shares sum to exactly 1.0
    total = sum(raw.values())
    return {k: v / total for k, v in raw.items()}


# ── Channel assignment ─────────────────────────────────────────────────────────
def get_channel(seg: str, fy: int) -> str:
    if seg in ("OEM", "large_new"):
        return "Wholesale"
    if seg == "medium":
        return random.choice(["Direct", "Wholesale"])
    r = random.random()
    online_p = 0.15 + (fy - 2019) * 0.025  # online grows each year
    if r < online_p:
        return "Online"
    if r < online_p + 0.42:
        return "Direct"
    return "Wholesale"


# ── SKU weights by season ──────────────────────────────────────────────────────
def pick_sku(month: int, fy: int) -> str:
    w = {k: 1.0 for k in SKU_LIST}
    w["BP001"] *= 2.5; w["FI001"] *= 2.0; w["SP001"] *= 1.5
    if month in (7, 8, 9):
        w["WI001"] *= 3.0; w["FI002"] *= 2.0; w["EO001"] *= 1.5
    if month in (4, 5, 6):
        w["AC001"] *= (4.0 if fy >= 2024 else 2.0)
        w["AC002"] *= (3.0 if fy >= 2024 else 1.5)
    if month in (11, 12, 1):
        w["BA001"] *= (3.0 if fy >= 2024 else 1.8)
        w["BA002"] *= (3.0 if fy >= 2024 else 1.8)
    total = sum(w.values())
    keys = list(w.keys())
    probs = [v / total for v in w.values()]
    return random.choices(keys, weights=probs, k=1)[0]


# ── Bulk-order dates ───────────────────────────────────────────────────────────
def _pick_bulk_dates(fy: int) -> set:
    bulk = set()
    for yr, mo, day_range in [(fy+1, 3, range(5, 22)), (fy, 8, range(5, 22)),
                               (fy, 10, range(5, 18))]:
        try:
            candidates = [date(yr, mo, d) for d in day_range
                          if not is_zero_day(date(yr, mo, d))]
            if candidates:
                bulk.add(random.choice(candidates).isoformat())
        except ValueError:
            pass
    extra_mo = random.choice([5, 6, 11, 12])
    extra_yr = fy if extra_mo >= 4 else fy + 1
    try:
        candidates = [date(extra_yr, extra_mo, d) for d in range(5, 22)
                      if not is_zero_day(date(extra_yr, extra_mo, d))]
        if candidates:
            bulk.add(random.choice(candidates).isoformat())
    except ValueError:
        pass
    return bulk


# ── Core generator ─────────────────────────────────────────────────────────────
def generate_fy(fy: int) -> list[dict]:
    start = date(fy, 4, 1)
    end   = date(fy + 1, 3, 31)

    monthly_targets = MONTHLY_TARGETS[fy]
    cust_shares     = get_customer_shares(fy)
    bulk_dates      = _pick_bulk_dates(fy)

    # Build calendar: (year, month) -> [working_date, ...]
    calendar: dict = {}
    d = start
    while d <= end:
        key = (d.year, d.month)
        calendar.setdefault(key, [])
        if not is_zero_day(d):
            calendar[key].append(d)
        d += timedelta(days=1)

    transactions = []
    return_pool  = []

    for (yr, mo), work_days in sorted(calendar.items()):
        if not work_days:
            continue
        target = monthly_targets.get(mo, 0)
        if target == 0:
            continue

        for cid, cshare in cust_shares.items():
            cust_monthly = target * cshare

            # C001 collapses after Tata policy change (Jan-Mar 2023, inside FY2022).
            # Story: C001 drops from ~Rs 14.4L/month to ~Rs 1.2L/month.
            # C001's normal share of the (already-low) Jan-Mar targets is ~38.9%;
            # multiplying by 0.35 brings C001 to ~14% of monthly total,
            # matching the story's Rs 1.2L on an Rs 8.2L month.
            # The gap vs story total exists because other customers can't instantly
            # absorb C001's lost revenue — the data reflects this harsh reality.
            if cid == "C001" and fy == 2022 and yr == 2023 and mo in (1, 2, 3):
                cust_monthly *= 0.35

            if cust_monthly < 80:
                continue

            seg     = CUSTOMERS[cid]["seg"]
            region  = CUSTOMERS[cid]["region"]
            channel = get_channel(seg, fy)

            # Distribute monthly budget across working days
            day_weights = []
            for dy in work_days:
                w = 1.0
                if dy.isoformat() in bulk_dates and seg in ("OEM", "large_new"):
                    w = 8.0
                elif 10 <= dy.day <= 20:
                    w = 1.15
                day_weights.append(w)
            wsum = sum(day_weights)
            day_budgets = [cust_monthly * (ww / wsum) * random.uniform(0.85, 1.15)
                           for ww in day_weights]
            # Rescale so sum = cust_monthly exactly
            actual_sum = sum(day_budgets)
            day_budgets = [b * cust_monthly / actual_sum for b in day_budgets]

            for dy, day_rev in zip(work_days, day_budgets):
                if day_rev < 60:
                    continue

                # 1–4 line items per customer-day
                n = random.choices([1, 2, 3, 4], weights=[35, 40, 18, 7])[0]
                # Random revenue splits for line items
                cuts = sorted(random.random() for _ in range(n - 1))
                cuts = [0.0] + cuts + [1.0]
                splits = [day_rev * (cuts[i+1] - cuts[i]) for i in range(n)]

                for line_rev in splits:
                    if line_rev < 20:
                        continue
                    sku        = pick_sku(dy.month, fy)
                    unit_price = round(random.uniform(*SKUS[sku]["base_price"]), 2)
                    # qty is for display/analytics — does not drive revenue
                    qty        = max(1, round(line_rev / unit_price))
                    margin     = round(random.uniform(*SKUS[sku]["margin"]), 4)

                    # Data-quality: occasional region case variation
                    disp_region = region.lower() if random.random() < 0.005 else region
                    disp_cid    = (cid[0] + "-" + cid[1:]) if random.random() < 0.010 else cid

                    txn = {
                        "date":        dy.isoformat(),
                        "revenue":     round(line_rev, 2),
                        "customer_id": disp_cid,
                        "sku_id":      sku,
                        "quantity":    qty,
                        "unit_price":  unit_price,
                        "region":      disp_region,
                        "channel":     channel,
                        "margin":      margin,
                        "return_flag": False,
                    }
                    transactions.append(txn)
                    return_pool.append(len(transactions) - 1)

    # ── Zero-revenue placeholder rows for closed days ─────────────────────────
    d = start
    while d <= end:
        if is_zero_day(d):
            transactions.append({
                "date": d.isoformat(), "revenue": 0.0,
                "customer_id": "", "sku_id": "", "quantity": 0,
                "unit_price": 0.0, "region": "", "channel": "",
                "margin": 0.0, "return_flag": False,
            })
        d += timedelta(days=1)

    # ── 2% returns ────────────────────────────────────────────────────────────
    n_returns = max(1, int(len(return_pool) * 0.02))
    for idx in random.sample(return_pool, min(n_returns, len(return_pool))):
        orig = transactions[idx]
        ret_date = date.fromisoformat(orig["date"]) + timedelta(days=random.randint(1, 7))
        ret_date = min(ret_date, end)
        ret = dict(orig)
        ret["revenue"]     = round(-orig["revenue"] * random.uniform(0.80, 1.00), 2)
        ret["date"]        = ret_date.isoformat()
        ret["return_flag"] = True
        transactions.append(ret)

    # ── Missing sku_id: 2-3 times per year ───────────────────────────────────
    normal_indices = [i for i, t in enumerate(transactions)
                      if t["revenue"] > 0 and not t["return_flag"] and t["customer_id"]]
    for i in random.sample(normal_indices, min(random.randint(2, 3), len(normal_indices))):
        transactions[i]["sku_id"] = ""

    transactions.sort(key=lambda x: x["date"])
    return transactions


# ── Output ─────────────────────────────────────────────────────────────────────
COLS = ["date","revenue","customer_id","sku_id","quantity",
        "unit_price","region","channel","margin","return_flag"]

def write_csv(path: Path, rows: list):
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=COLS)
        w.writeheader()
        w.writerows(rows)
    print(f"  {path.name}: {len(rows):,} rows")


def print_stats(label: str, rows: list):
    normal  = [r for r in rows if not r["return_flag"] and r["revenue"] > 0]
    returns = [r for r in rows if r["return_flag"]]

    total_rev = sum(r["revenue"] for r in normal)
    returns_rev = sum(r["revenue"] for r in returns)
    net_rev = total_rev + returns_rev  # returns are negative

    # Customer revenue (normalise IDs for display)
    cust_rev: dict = {}
    for r in normal:
        cid = r["customer_id"].replace("-", "")
        cust_rev[cid] = cust_rev.get(cid, 0) + r["revenue"]
    sorted_c = sorted(cust_rev.items(), key=lambda x: -x[1])
    top1  = sorted_c[0][1] / total_rev * 100 if sorted_c else 0
    top3  = sum(v for _, v in sorted_c[:3]) / total_rev * 100 if len(sorted_c) >= 3 else 0

    monsoon = sum(r["revenue"] for r in normal if r["date"][5:7] in ("07","08","09"))
    pune    = sum(r["revenue"] for r in normal if "pune" in r["region"].lower())
    zero_d  = len({r["date"] for r in rows if r["revenue"] == 0 and not r["customer_id"]})
    sale_d  = len({r["date"] for r in normal})
    active  = len({r["customer_id"].replace("-","") for r in normal if r["customer_id"]})

    print(f"\n{'='*58}")
    print(f"  {label}")
    print(f"{'='*58}")
    print(f"  Gross revenue      : Rs {total_rev/1e7:.4f} Cr  ({total_rev:>12,.0f})")
    print(f"  Net  revenue       : Rs {net_rev/1e7:.4f} Cr  ({net_rev:>12,.0f})")
    print(f"  Active customers   : {active}")
    print(f"  Top customer       : {sorted_c[0][0] if sorted_c else '-'} = {top1:.1f}%")
    print(f"  Top 3 customers    : {top3:.1f}%")
    print(f"  Monsoon % of rev   : {monsoon/total_rev*100:.1f}%")
    print(f"  Pune % of rev      : {pune/total_rev*100:.1f}%")
    print(f"  Avg daily revenue  : Rs {total_rev/sale_d:>8,.0f}" if sale_d else "")
    print(f"  Zero-sales days    : {zero_d}")
    print(f"  Return txns        : {len(returns)}")
    print(f"  Total txn rows     : {len(rows):,}")


# ── Main ───────────────────────────────────────────────────────────────────────
if __name__ == "__main__":
    print("Generating Pratap Auto Parts Pvt. Ltd. dataset...")
    FY_LABELS = {
        2019: "FY2019-20  Healthy Start",
        2020: "FY2020-21  COVID Disaster",
        2021: "FY2021-22  Recovery Illusion (danger hidden)",
        2022: "FY2022-23  Peak Year + C001 Crisis Jan-Mar",
        2023: "FY2023-24  Crisis Hits + Rebuild",
        2024: "FY2024-25  Full Recovery w/ Resilytics",
    }

    all_rows = []
    fy_data  = {}

    for fy in range(2019, 2025):
        rows = generate_fy(fy)
        fy_data[fy] = rows
        all_rows.extend(rows)
        print_stats(FY_LABELS[fy], rows)

    print("\n\nWriting CSV files...")
    write_csv(OUT_DIR / "pratap_2019.csv", fy_data[2019])
    write_csv(OUT_DIR / "pratap_2020.csv", fy_data[2020])
    write_csv(OUT_DIR / "pratap_2021.csv", fy_data[2021])
    write_csv(OUT_DIR / "pratap_2022.csv", fy_data[2022])
    write_csv(OUT_DIR / "pratap_2023.csv", fy_data[2023])
    write_csv(OUT_DIR / "pratap_2024.csv", fy_data[2024])

    combined_first  = sorted(fy_data[2019]+fy_data[2020]+fy_data[2021]+fy_data[2022],
                              key=lambda x: x["date"])
    combined_second = sorted(fy_data[2023]+fy_data[2024], key=lambda x: x["date"])

    write_csv(OUT_DIR / "pratap_2019_2022_combined.csv", combined_first)
    write_csv(OUT_DIR / "pratap_2023_2024_combined.csv", combined_second)
    write_csv(OUT_DIR / "pratap_all_years.csv",
              sorted(all_rows, key=lambda x: x["date"]))

    print("\nAll done.")
