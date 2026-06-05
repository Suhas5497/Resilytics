# Pratap Auto Parts Pvt. Ltd. — Test Data Story
## For Resilytics QA & Demo

---

## Company Profile

| Field | Detail |
|-------|--------|
| Owner | Vikram Pratap, 45 yrs |
| Business | Auto parts distributor |
| HQ | Pune, Maharashtra |
| Products | Brake pads, filters, engine oil, belts, batteries, spark plugs, AC compressors, wipers, clutch plates (18 SKUs) |
| Customers | Garages, service centers, OEM authorized dealers |
| Regions | Pune · Nashik · Aurangabad · Mumbai |
| Channels | Direct (walk-in) · Wholesale · Online |

---

## Data Files

| File | Period | Purpose |
|------|--------|---------|
| `pratap_2019.csv` | Apr 2019 – Mar 2020 | FY2019-20 |
| `pratap_2020.csv` | Apr 2020 – Mar 2021 | FY2020-21 (COVID) |
| `pratap_2021.csv` | Apr 2021 – Mar 2022 | FY2021-22 |
| `pratap_2022.csv` | Apr 2022 – Mar 2023 | FY2022-23 (peak + crisis start) |
| `pratap_2023.csv` | Apr 2023 – Mar 2024 | FY2023-24 (crisis + rebuild) |
| `pratap_2024.csv` | Apr 2024 – Mar 2025 | FY2024-25 (recovery) |
| `pratap_2019_2022_combined.csv` | Apr 2019 – Mar 2023 | **First upload to Resilytics** |
| `pratap_2023_2024_combined.csv` | Apr 2023 – Mar 2025 | **Second upload after crisis** |
| `pratap_all_years.csv` | Apr 2019 – Mar 2025 | Full 6-year dataset |

---

## Year-by-Year Story

### FY2019-20 — Healthy Start

```
Gross revenue:     ₹1.82 Cr
Active customers:  42
Top customer:      C001 (Tata dealer) = 12.1%
Top 3 customers:   29.3%
Pune share:        58%
Monsoon share:     26%
Zero-sales days:   54 (Sundays + holidays)
Returns:           ~500 transactions
```

**What to see in data:**
- Revenue grows steadily through the year (mild upward trend)
- March year-end spike (financial year close orders)
- October Diwali bump
- July–September monsoon uptick (wiper blades, filters peak)
- No customer above 13% — healthy spread
- C001 (Tata dealer, Pune): 12%, C002 (Maruti dealer, Pune): 10%
- Pune 58%, Nashik 22%, Aurangabad 12%, Mumbai 8%

**Expected Resilytics scores:**
- RDI: ~72 (Healthy)
- Concentration Risk: LOW (~25 score)
- Geographic Risk: MEDIUM (~38 score)
- Growth Fragility: LOW (~22 score)
- Operational Volatility: LOW (~28 score)

---

### FY2020-21 — COVID Disaster

```
Gross revenue:     ₹1.12 Cr  (−38% vs FY2019)
Active customers:  16  (32 small customers closed)
Top customer:      C001 = 29%
Top 3:             C001+C002+C003 = 60%
Pune share:        80%
Apr–Jun revenue:   ₹7.1L (lockdown — near zero)
  April:  ₹2.1L  (essential parts only)
  May:    ₹1.85L
  June:   ₹3.2L
```

**What to see in data:**
- April–June 2020: near-zero daily revenue (lockdown)
- C001 and C002 remain loyal throughout — they literally saved the business
- C001 jumps from 12% to 29% share because small customers disappeared
- Other regions almost completely absent — Pune becomes 80% of revenue
- Recovery begins July 2020, slow but steady
- 32 customers simply stop appearing in data from Apr 2020 onward

**The dependency trap being set:**
Vikram is grateful to C001 and C002. He sees them as "family." He is building dangerous dependency but doesn't see it yet — he only sees that they stayed loyal when everyone else fled.

**Expected Resilytics scores (if uploaded alone):**
- RDI: ~41 (At Risk)
- Concentration Risk: HIGH (C001+C002 = 52%)
- Geographic Risk: HIGH (Pune 80%)

---

### FY2021-22 — Recovery Illusion

```
Gross revenue:     ₹2.81 Cr  (+151% vs FY2020)
Active customers:  23
Top customer:      C001 = 36.3%
C002:              22%
C001+C002 combined: 58.6%
Pune share:        69%
Nashik:            18%
Monsoon (Jul–Sep): 33% of annual
```

**What to see in data:**
- Strong month-over-month growth — Vikram hires 6 new employees
- Monsoon (Jul–Sep) very strong: 3.1M + 3.45M + 2.7M
- C001 and C002 dominate — 58.6% between two customers
- New customers (C032–C038) appear but are all small
- March year-end: C001 bulk order visible as spike day

**The hidden danger:**
Revenue is growing fast, but C001 alone is now 36% of total. If C001 ever stops ordering, over a third of Vikram's revenue vanishes overnight. The data shows growth but the concentration is structural risk in disguise.

**Expected Resilytics scores:**
- RDI: ~47 (Vulnerable)
- Concentration Risk: CRITICAL (C001+C002 = 59%)
- Geographic Risk: MEDIUM (Pune 69%)
- Growth Fragility: MEDIUM (monsoon 33%)

---

### FY2022-23 — Peak Year + Crisis Start

```
Gross revenue:     ₹4.02 Cr
Active customers:  28
Top customer:      C001 = 38.9%  ← CRITICAL
C002:              19%
C001+C002 combined: 58%
Pune share:        71%
Monsoon (Jul–Sep): 43% of annual
August revenue:    ₹62L (peak month — visible in data)
```

**VIKRAM UPLOADS THIS DATA TO RESILYTICS (combined Apr 2019 – Mar 2023)**

**What to see in the Apr–Dec 2022 period:**
- January 2022: Post-Diwali slow
- March 2022: Year-end rush — C001 bulk order spike visible
- July 2022: Revenue jumps sharply (monsoon start)
- August 2022: ₹62L peak month — highest single month in dataset
- September 2022: Still high
- October 2022: Sharp drop after monsoon ends
- November 2022: Diwali boost
- December 2022: Decent close
- Daily revenue swings: ₹8,000 to ₹4,80,000 (high MoM coefficient of variation)

**C001 crisis baked into data (Jan–Mar 2023):**
- January 2023: ₹8.2L (was ₹28L+ same period FY2022 — story matches)
- C001 orders drop from ~₹14.4L/month to ₹1.2L/month
- February 2023: ₹9.1L
- March 2023: ₹11.4L (slight recovery from other customers)

**Resilytics 5 Warnings generated on first upload:**

| # | Warning | Score | Severity |
|---|---------|-------|----------|
| 1 | Customer Concentration — C001 at 39%, one policy change wipes 40% of revenue | 78 | CRITICAL |
| 2 | Seasonal Fragility — 43% revenue in 3 monsoon months, non-monsoon quarters weak | 71 | HIGH |
| 3 | Geographic Concentration — Pune at 71%, single-market dependency | 68 | HIGH |
| 4 | Structural Volatility — MoM coefficient of variation 67%, revenue swings extreme | 58 | ELEVATED |
| 5 | Cash Flow Risk — No reserve buffer, bank overdraft, loan EMI exposure | 54 | ELEVATED |

---

### FY2023-24 — Crisis Hits (Three Warnings Come True)

```
Gross revenue:     ₹2.03 Cr  (−50% vs FY2022 peak)
Active customers:  30
Top customer:      C002 = 16%  (C001 now irrelevant)
Pune share:        54%  (geographic expansion working)
Monsoon revenue:   ₹32L (was ₹1.74Cr in FY2022 — Warning 2 came true)
```

**Crisis Event 1 — Warning 1 Came True (Jan 2023):**
Tata Motors changes dealer network policy. C001 (Tata authorized dealer) must now buy directly from Tata Motors. C001 orders collapse from ₹14.4L/month → ₹1.2L/month (only emergency parts). Visible in data: January 2023 revenue ₹8.2L vs ₹28L a year earlier.

**Crisis Event 2 — Warning 2 Came True (Jun–Aug 2023):**
Worst monsoon failure in Maharashtra in 11 years. Car usage drops (floods, road damage). Monsoon revenue: ₹32L vs ₹1.74Cr the prior year. Visible in data: June ₹9.4L, July ₹10.2L, August ₹7.8L.

**Crisis Event 3 — Warning 5 Came True (Aug 2023):**
Cannot pay EMI on ₹40L bank loan. Bank notice received. Emergency sale of office equipment. 8 employees let go from 12. Visible in data: August 2023 = ₹7.8L, the worst month of the entire 6-year dataset.

**What saved Vikram (Warnings 3 + 4 acted upon):**

Geographic expansion (Warning 3 acted on Oct 2022):
- Nashik new distributor depot: ₹52L in FY2023
- Aurangabad expansion: ₹28L in FY2023
- Mumbai first push: ₹19L in FY2023
- Total new region revenue: ₹99L
- Without this: FY2023 revenue would have been ~₹95L — company may not have survived
- With this: ₹2.03Cr — painful but survivable

Structured contracts (Warning 4 acted on):
- C002, C003, C004 retained through 3-month rolling contracts
- No panic exits from these customers during crisis
- Estimated ₹35L in retained revenue vs likely churn

**Monthly pattern visible in data:**
```
Apr 2023: ₹12.8L  (stabilizing after Jan-Mar shock)
May 2023: ₹13.2L
Jun 2023: ₹9.4L   (monsoon fails)
Jul 2023: ₹10.2L  (monsoon still bad)
Aug 2023: ₹7.8L   (WORST MONTH — loan crisis)
Sep 2023: ₹14.1L  (recovery starts — new regions helping)
Oct 2023: ₹18.4L  (Nashik + Aurangabad orders ramp up)
Nov 2023: ₹22.3L  (Diwali + new customers)
Dec 2023: ₹27.2L  (strong close — geographic diversification working)
Jan 2024: ₹19.4L
Feb 2024: ₹21.2L
Mar 2024: ₹26.8L  (year-end orders)
```

**Expected Resilytics scores (FY2023 data alone):**
- RDI: ~31 (Critical Risk)
- Concentration Risk improving: 78 → 38 (C001 gone, C002 at 16%)
- Geographic Risk improving: 68 → 41 (Pune 54%)

---

### FY2024-25 — Full Recovery with Resilytics

**VIKRAM NOW UPLOADS DATA EVERY QUARTER. FOLLOWING ALL RESILYTICS RECOMMENDATIONS.**

```
Gross revenue:     ₹3.44 Cr  (+69% vs FY2023)
Active customers:  35
Top customer:      C002 = 14.6%  (no single customer >18%)
Top 3:             C002 + C029 + C030 = 36%
Pune share:        53%
Monsoon share:     24%  (seasonal diversification working)
```

**Changes baked into FY2024 data:**

C001 Replacement (Warning 1 addressed):
- C029 (new large Pune dealer): 12% of revenue
- C030 (new large Nashik dealer): 10% of revenue
- C031 (new large Mumbai dealer): 9% of revenue
- No single customer above 15%
- Concentration Risk score: 78 → 38

Geographic Spread (Warning 3 sustained):
- Pune: 53% (was 71%)
- Nashik: 25% (was 16%)
- Mumbai: 14% (was 4%)
- Aurangabad: 8% (was 7%)

New Product Lines — Summer & Winter (Warning 2 partially addressed):
- AC compressors (Apr–Jun peak) added to FY2024 data
  → SKU AC001 frequency spikes in Apr–Jun 2024
- Battery replacements (Nov–Jan peak) expanded
  → SKU BA001/BA002 frequency higher in FY2024 winter months
- Monsoon dependency: 43% → 24%

Cash management improved (Warning 5 addressed):
- Smoother monthly revenue pattern
- MoM coefficient of variation reduces
- Structural Risk score improving

**Monthly pattern — steady, diversified growth:**
```
Apr 2024: ₹22.1L
May 2024: ₹24.3L
Jun 2024: ₹23.8L  (AC parts prevent summer dip)
Jul 2024: ₹26.4L
Aug 2024: ₹28.2L
Sep 2024: ₹27.1L
Oct 2024: ₹24.8L
Nov 2024: ₹32.4L  (Diwali)
Dec 2024: ₹37.5L  (strong year-end)
Jan 2025: ₹28.0L
Feb 2025: ₹31.0L
Mar 2025: ₹38.4L  (year-end)
```

**Expected Resilytics scores (FY2024):**
- RDI: ~54 → improving toward ~65 by end of year
- Concentration Risk: ~38 (from 78) — significant improvement
- Geographic Risk: ~31 (from 68) — significant improvement
- Growth Fragility: ~44 (from 71) — improving
- Operational Volatility: ~39 (from 54) — improving
- Structural Risk: ~42 (from 58) — improving

---

## Realistic Messiness in Data

| Type | Frequency | Example |
|------|-----------|---------|
| Zero-revenue rows | 54–56 per year | Sundays, Jan 26, Aug 15, Oct 2, Diwali day |
| Returns | ~2% of transactions | `return_flag=True`, negative `revenue` |
| customer_id format error | ~1% of transactions | `C-001` instead of `C001` |
| region lowercase | ~0.5% | `pune` instead of `Pune` |
| missing sku_id | 2–3 per year | `sku_id=""` |
| Bulk order spikes | 3–4 per year | Single-day revenue 5–8x average |

---

## Key Questions for AI Copilot Testing

### After uploading `pratap_2019_2022_combined.csv`:

**Q1: "What is my biggest risk right now?"**
Expected: Customer concentration warning — C001 at 39%, single Tata dealer policy change would eliminate 39% of revenue. Should reference concentration score, compare to healthy benchmark (<15% for top customer).

**Q2: "Why did my revenue drop in early 2023?"**
Expected: C001 (Tata authorized dealer) policy change — now buying direct from Tata Motors. Monthly data shows January 2023 ₹8.2L vs ₹28L one year prior. Warning 1 came true.

**Q3: "Should I worry about the monsoon pattern?"**
Expected: Yes — 43% of annual revenue in Jul–Sep. One bad monsoon = ₹1.7Cr+ at risk. Should recommend non-seasonal product lines (AC, batteries), recurring maintenance contracts.

**Q4: "What would happen if C001 stopped ordering?"**
Expected: Shock simulation — lose ~39% of revenue (₹1.56Cr annually). Remaining customers cover ₹2.46Cr. Would need to replace with 2–3 new large customers within 6–12 months to stay viable.

**Q5: "How do I compare to a healthy business?"**
Expected: RDI 47 vs benchmark ~70 for healthy distributor. Main gaps: concentration, geographic dependency, cash buffer. Should show which of the 5 dimensions are lagging.

---

### After uploading `pratap_2023_2024_combined.csv`:

**Q6: "What caused the 2023 crash and what saved me?"**
Expected: Three risk events simultaneously: (1) C001 policy change [Warning 1], (2) Monsoon failure [Warning 2], (3) Cash flow crisis [Warning 5]. Saved by geographic expansion [Warning 3 acted on] — ₹99L new region revenue, and contract stability [Warning 4 acted on].

**Q7: "Are my risk scores improving?"**
Expected: Yes — concentration from 78 to 38, geographic from 68 to 31, growth fragility from 71 to 44. Overall RDI improving from ~31 to ~54.

**Q8: "What should I do next to keep improving?"**
Expected: Complete Warning 2 action (add more non-monsoon product lines — HVAC services, annual maintenance contracts). Build 6-month cash reserve. Consider a fourth large customer to further reduce C002's 15% share.

**Q9: "What's my revenue forecast for next year?"**
Expected: Based on current trajectory and diversification — ₹3.5–4.0Cr with the caveat that monsoon season dependency still elevated at 24%. Upside if AC compressor line continues growing.

**Q10: "How much did acting on your warnings save me?"**
Expected: Geographic expansion saved ₹99L in FY2023 vs counterfactual scenario. Contract stability saved ~₹35L. Total: ~₹1.34Cr in preserved revenue. Without those two actions, FY2023 revenue would have been ~₹70L — likely business failure.

---

## RDI Score Trajectory (Expected)

| Period | RDI | Status | Key Driver |
|--------|-----|--------|------------|
| FY2019 (healthy) | ~72 | Healthy | Balanced spread |
| FY2020 (COVID) | ~41 | At Risk | C001/C002 domination, lockdown |
| FY2021 (illusion) | ~47 | Vulnerable | C001 at 36%, high monsoon |
| FY2022 (peak/danger) | ~38 | Critical | C001 at 39%, MoM volatility 67% |
| FY2023 Q1 (crisis) | ~29 | Critical | C001 gone, monsoon failed, loan crisis |
| FY2023 Q4 (recovering) | ~42 | At Risk | Geographic diversification working |
| FY2024 (rebuilding) | ~54 | Improving | Diversified customers + regions |

---

## Data Validation Checklist

Run these checks before using data in demos:

- [ ] FY2019 gross revenue ≈ ₹1.82Cr
- [ ] FY2020 April revenue ≈ ₹2.1L (COVID lockdown)
- [ ] FY2020 active customers = 16
- [ ] FY2021 C001 share ≈ 36–38%
- [ ] FY2022 August revenue ≈ ₹62L
- [ ] FY2022 C001 share ≈ 39–41%
- [ ] FY2023 January revenue ≈ ₹8.2L (C001 policy shock)
- [ ] FY2023 August revenue ≈ ₹7.8L (worst month)
- [ ] FY2024 no single customer above 18%
- [ ] FY2024 Pune share < 55%
- [ ] Returns (return_flag=True) present in all years
- [ ] Some customer_id entries use "C-001" format (messiness)
- [ ] Some region entries are lowercase (messiness)
- [ ] 2–3 rows per year with empty sku_id (messiness)
- [ ] Zero-revenue rows present for Sundays and national holidays
