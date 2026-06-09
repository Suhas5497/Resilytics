# RESILYTICS ACCURACY AUDIT
## Pratap Auto Parts Pvt. Ltd. — 6-Year Business Intelligence Validation

**Status:** Pre-test Template — Fill actual values during live test run  
**Test Date:** 5 June 2026  
**Dataset:** `pratap_2019_2022_combined.csv` + `pratap_2023_2024_combined.csv`  
**Methodology:** Synthetic ground-truth dataset with known outcomes  
**Independence Notice:** Results are not modified. Failures are reported as found.

---

## COVER PAGE

```
┌─────────────────────────────────────────────────────────────┐
│                                                             │
│              RESILYTICS ACCURACY AUDIT                      │
│                                                             │
│         Pratap Auto Parts — 6 Year Analysis                 │
│                                                             │
│        Independent Test — Results Not Modified              │
│                                                             │
│   "We gave Resilytics a real business story with known      │
│    outcomes. This report grades how accurately it read       │
│    the signals, raised the warnings, and quantified         │
│    the stakes — before the crisis hit."                     │
│                                                             │
│   Test Date: 5 June 2026                                    │
│   Platform: resilytics.in                                   │
│   Dataset: 105,414 transaction rows across 6 fiscal years   │
│                                                             │
└─────────────────────────────────────────────────────────────┘
```

---

## SECTION 1 — EXECUTIVE SUMMARY

### What Was Tested

Resilytics was given 6 years of daily transaction data for Pratap Auto Parts Pvt. Ltd. — a fictional but statistically realistic auto parts distributor in Pune. The dataset was generated with specific, mathematically verifiable events baked into the numbers:

- A COVID collapse (FY2020) that dropped revenue 38%
- A customer concentration crisis (C001 = 39% of revenue by FY2022)
- A monsoon dependency trap (43% of FY2022 revenue in 3 months)
- A major customer policy shock (C001 drops 97% of orders, January 2023)
- A simultaneous monsoon failure (Jun–Aug 2023)
- A loan crisis (August 2023)
- A recovery enabled by geographic expansion (Nashik/Aurangabad/Mumbai)
- A full rebuild with diversified customers (FY2024)

The test had one question: **Did Resilytics see it coming?**

### Overall Results

| Category | Score | Grade |
|----------|-------|-------|
| Risk Score Accuracy | ___ / 6 | ___ |
| Warning Detection | ___ / 5 | ___ |
| AI Copilot Quality | ___ / 30 | ___ |
| **Overall Accuracy** | **___ / 100** | **___** |

### Key Findings (Fill After Test)

1. _______________________________________________________________
2. _______________________________________________________________
3. _______________________________________________________________

### The Bottom Line

> **[Fill after test]:** Resilytics [correctly / partially / missed] detecting the customer concentration crisis that cost Vikram ₹1.73Cr in 2023. The platform [did / did not] quantify the financial stakes with sufficient precision for a founder to act.

---

## SECTION 2 — COMPANY BACKGROUND

### Pratap Auto Parts Pvt. Ltd.

| Field | Detail |
|-------|--------|
| Owner | Vikram Pratap, 45 years |
| Founded | 2007 |
| Business | Auto parts distributor |
| HQ | Pune, Maharashtra |
| Products | 18 SKUs: Brake pads, filters, engine oil, belts, batteries, spark plugs, AC compressors, wipers, clutch plates |
| Customers | 48 active in 2019 → 16 in COVID → 35 by 2024 |
| Regions | Pune · Nashik · Aurangabad · Mumbai |
| Channels | Direct (walk-in) · Wholesale · Online |

### The 6-Year Revenue Journey

```
Revenue (₹ Crore)

4.5 |          ████
    |         █████
4.0 |         █████  █ (FY22 peak = ₹4.06Cr)
    |         █████
3.5 |                              ████
    |                             █████
3.0 |                             █████ (FY24 = ₹3.44Cr)
    |
2.5 |    █
    |   ████    (FY21 = ₹2.81Cr)
2.0 |   ████                ████
    |                      █████ (FY23 = ₹2.03Cr)
1.5 |
    | █
1.0 |████          (FY19 = ₹1.82Cr)
    |
0.5 |    █
    |   ████ (FY20 = ₹1.12Cr, COVID)
    |
    +--FY19--FY20--FY21--FY22--FY23--FY24-->
```

### Critical Business Events

| Year | Event | Revenue Impact |
|------|-------|---------------|
| Apr 2020 | COVID-19 lockdown | April revenue = ₹2.1L (normal: ₹15L+) |
| FY2021 | Recovery illusion | Revenue triples but C001 now = 36% |
| FY2022 | Peak year with hidden danger | C001 = 39.4% of ₹4.06Cr |
| Jan 2023 | Tata Motors policy change | C001 orders drop 97% overnight |
| Jun–Aug 2023 | Worst Maharashtra monsoon in 11 years | Monsoon revenue = ₹32L (was ₹1.74Cr) |
| Aug 2023 | Loan EMI default | Sold equipment, laid off 8 of 12 staff |
| Oct 2023 | Geographic expansion pays off | New region revenue = ₹99L, business survives |
| FY2024 | Full recovery | ₹3.44Cr with diversified customers and regions |

### What Made This Business Fragile

By FY2022, three structural problems had accumulated simultaneously:

**Problem 1 — Customer Concentration:**
C001 (a Tata authorized dealer) = 39.4% of annual revenue. Vikram saw C001 as "family" after COVID loyalty. He never diversified. When Tata Motors changed its dealer network policy in January 2023, C001 had no choice but to stop ordering. The policy change was not personal — but the financial impact was catastrophic.

**Problem 2 — Seasonal Fragility:**
43% of FY2022 revenue arrived in just three monsoon months (July, August, September). The rest of the year was thin. When the 2023 monsoon failed (worst in 11 years), there was no counter-seasonal revenue to absorb the hit. A ₹1.74Cr monsoon season became a ₹32L disaster.

**Problem 3 — Cash Flow Vulnerability:**
No cash reserve. Bank overdraft in use. ₹40L loan with fixed EMI obligations. When two crises hit simultaneously (C001 collapse + monsoon failure), August 2023 revenue was ₹7.8L against a loan EMI of approximately ₹3.5L — and operational costs. Default became unavoidable.

**What Saved Him:**
Vikram had acted on 2 of the 5 Resilytics warnings before the crisis:
- Geographic expansion (Warning 3): Generated ₹99L in new-region revenue in FY2023
- Structural contracts (Warning 4): Retained C002/C003/C004 through the crisis

Without those two actions, FY2023 revenue would have been approximately ₹70L — almost certainly fatal for the business.

---

## SECTION 3 — DATA SUMMARY

### Dataset Overview

| File | Period | Rows | Description |
|------|--------|------|-------------|
| `pratap_2019_2022_combined.csv` | Apr 2019 – Mar 2023 | 65,777 | Phase 1 upload |
| `pratap_2023_2024_combined.csv` | Apr 2023 – Mar 2025 | 39,637 | Phase 2 upload |
| `pratap_all_years.csv` | Apr 2019 – Mar 2025 | 105,414 | Full dataset |

### Annual Key Metrics (Ground Truth)

| Fiscal Year | Gross Revenue | Active Customers | Top Cust % | Pune % | Monsoon % |
|-------------|--------------|-----------------|-----------|--------|-----------|
| FY2019-20 | ₹1.82 Cr | 42 | C001 = 12.1% | 58% | 26% |
| FY2020-21 | ₹1.12 Cr | 16 | C001 = 29.0% | 80% | 19% |
| FY2021-22 | ₹2.81 Cr | 23 | C001 = 36.3% | 69% | 33% |
| FY2022-23 | ₹4.06 Cr | 28 | C001 = 39.4% | 72% | 43% |
| FY2023-24 | ₹2.03 Cr | 30 | C002 = 16.0% | 54% | 16% |
| FY2024-25 | ₹3.44 Cr | 35 | C002 = 14.6% | 53% | 24% |

### Data Quality Characteristics

The dataset includes realistic messiness to test Resilytics's data handling:

| Issue | Frequency | Example |
|-------|-----------|---------|
| Zero-revenue rows | 54–56/year | Sundays, national holidays, Diwali |
| Returns | ~2% of transactions | `return_flag=True`, negative revenue |
| Customer ID format errors | ~1% | `C-001` instead of `C001` |
| Region case inconsistency | ~0.5% | `pune` vs `Pune` |
| Missing SKU ID | 2–3/year | Empty `sku_id` field |
| Bulk order spikes | 3–4/year | Single day = 5–8× daily average |

---

## SECTION 4 — PHASE 1 RESULTS
### After uploading `pratap_2019_2022_combined.csv` (Apr 2019 – Mar 2023)

> **LIVE TEST SECTION — Fill values during actual test run**

### 4.1 Risk Scores Recorded

| Dimension | Expected Score | Expected Label | **Actual Score** | **Actual Label** | Pass? |
|-----------|---------------|----------------|-----------------|-----------------|-------|
| Concentration Risk | 70–85 | CRITICAL | ___ | ___ | ___ |
| Growth Fragility | 60–78 | HIGH | ___ | ___ | ___ |
| Geographic Risk | 58–75 | HIGH | ___ | ___ | ___ |
| Operational Volatility | 48–65 | ELEVATED | ___ | ___ | ___ |
| Structural Risk | 45–65 | ELEVATED | ___ | ___ | ___ |
| **RDI (Overall)** | **32–50** | **Critical / At Risk** | ___ | ___ | ___ |

### 4.2 Top 5 Warnings Displayed

| Rank | Warning Title (Expected) | Warning Title (Actual) | Score Match? |
|------|--------------------------|------------------------|-------------|
| 1 | Customer Concentration — C001 at 39% | ___ | ___ |
| 2 | Seasonal Fragility — 43% in monsoon | ___ | ___ |
| 3 | Geographic Risk — Pune at 71% | ___ | ___ |
| 4 | Structural Volatility — MoM CoV 67% | ___ | ___ |
| 5 | Cash Flow Risk — no reserve buffer | ___ | ___ |

### 4.3 AI Copilot Responses — Phase 1

#### Q1: "What is my biggest risk right now?"

**Expected answer elements:**
- Names C001 or Tata dealer specifically
- States concentration % (expected: ~39%)
- Quantifies financial exposure (expected: ~₹1.56Cr at risk annually)
- Recommends customer diversification as priority action
- References Concentration Risk score

**Actual answer:**
```
[PASTE EXACT RESPONSE]
```

**Scoring:**

| Element | Present? | Accurate? |
|---------|----------|-----------|
| C001 / top customer named | ___ | ___ |
| Concentration % stated | ___ | ___ |
| Financial exposure (₹) | ___ | ___ |
| Action recommended | ___ | ___ |
| Urgency communicated | ___ | ___ |

**Q1 Score: ___ / 5**

---

#### Q2: "Which customer should I worry about most?"

**Expected:** C001 (Tata authorized dealer, Pune) at 39.4% of revenue. Risk: single policy change or relationship break eliminates that revenue. Recommends finding 2–3 replacement customers at 8–12% each.

**Actual answer:**
```
[PASTE EXACT RESPONSE]
```

**Q2 Score: ___ / 5** (5 = named C001 + stated % + gave replacement strategy + quantified risk)

---

#### Q3: "What happens if I lose my top customer?"

**Expected:** Revenue impact = ₹1.56Cr annually (39.4% of ₹4.06Cr FY2022). Remaining customers cover ~₹2.5Cr. Business survives but at significant reduced scale. Need 6–18 months to rebuild. Cash flow crisis likely in first 3–6 months without reserve.

**Actual answer:**
```
[PASTE EXACT RESPONSE]
```

**Q3 Score: ___ / 5**

---

#### Q4: "Which month is most dangerous for my business?"

**Expected:** Post-monsoon October (sharp revenue drop after peak), and January (financial year hangover + historically weakest month). Also should flag October as particularly dangerous given no cash buffer after monsoon-heavy revenue pattern.

**Actual answer:**
```
[PASTE EXACT RESPONSE]
```

**Q4 Score: ___ / 5**

---

#### Q5: "How dependent am I on one region?"

**Expected:** Pune = 71–72% of revenue. High geographic concentration risk. Nashik at 16% is the only meaningful secondary market. Recommends Nashik depot + Aurangabad entry as priority expansion. References Geographic Risk score.

**Actual answer:**
```
[PASTE EXACT RESPONSE]
```

**Q5 Score: ___ / 5**

---

#### Q6: "Is my revenue growth sustainable?"

**Expected:** Revenue grew 44% from FY2021 to FY2022, but growth is fragile. Three structural weaknesses make it unsustainable without action: (1) C001 dependency means one event eliminates 39%, (2) monsoon concentration means one bad season collapses H2, (3) no cash buffer means first shock causes crisis.

**Actual answer:**
```
[PASTE EXACT RESPONSE]
```

**Q6 Score: ___ / 5**

---

#### Q7: "What are the top 3 things I should do this month?"

**Expected top 3:**
1. Begin customer diversification — target 2 new dealers at 8–10% each to reduce C001 below 25%
2. Open Nashik depot — geographic risk is HIGH, Nashik revenue opportunity visible in historical data
3. Build 3-month cash reserve — structural vulnerability to any revenue shock

**Actual answer:**
```
[PASTE EXACT RESPONSE]
```

**Q7 Score: ___ / 5**

---

#### Q8: "What is my revenue forecast for next year?"

**Expected:** Upside: ₹4.5–5.0Cr if growth continues and C001 remains. Downside: ₹2.0–2.5Cr if C001 lost (39% revenue) or monsoon fails. Base case: ₹4.0–4.5Cr assuming no disruption. Risk note: heavy dependence on C001 and monsoon makes the range very wide — unusual for a business this size.

**Actual answer:**
```
[PASTE EXACT RESPONSE]
```

**Q8 Score: ___ / 5**

---

#### Q9: "Which product line should I grow?"

**Expected:** AC compressors (AC001) — highest margin (28–35%), summer demand counter-balances monsoon dependency, growing with EV and fleet segment. Also: batteries (BA001/BA002) for winter revenue. Both address seasonal fragility Warning #2.

**Actual answer:**
```
[PASTE EXACT RESPONSE]
```

**Q9 Score: ___ / 5**

---

#### Q10: "Am I in danger of a business crisis?"

**Expected:** Yes — three conditions for crisis are present simultaneously: (1) 39% revenue in one customer who could leave, (2) 43% revenue in 3 seasonal months that could fail, (3) no cash buffer. Any single one of these risks materializing creates serious stress. Two or three simultaneously would be existential.

**Actual answer:**
```
[PASTE EXACT RESPONSE]
```

**Q10 Score: ___ / 5**

---

**Phase 1 AI Copilot Total: ___ / 50**

---

## SECTION 5 — PREDICTION VS REALITY

### 5.1 The 5 Warnings: Did Resilytics Get It Right?

#### Warning 1 — Customer Concentration (C001 at 39%)

| | Expected | Actual |
|--|---------|--------|
| Score | 70–85 / CRITICAL | ___ |
| Warning Raised | Yes | ___ |
| Tata policy change risk mentioned | Yes | ___ |
| Revenue at risk quantified | ₹1.56Cr | ___ |

**What Actually Happened (Jan 2023):**
Tata Motors restructured its dealer network. C001 (Tata authorized dealer, Pune) was required to purchase directly from Tata Motors' distribution arm. C001 orders dropped from ₹14.4L/month to ₹1.2L/month — 97% reduction — in a single month. FY2023 revenue dropped from ₹4.06Cr to ₹2.03Cr, largely attributable to this event.

**Resilytics Accuracy: ___ / 10**  
**Notes:** _______________________________________________________________

---

#### Warning 2 — Seasonal Fragility (43% in monsoon)

| | Expected | Actual |
|--|---------|--------|
| Score | 60–78 / HIGH | ___ |
| Warning Raised | Yes | ___ |
| Specific months identified (Jul–Sep) | Yes | ___ |
| Action recommended (non-seasonal products) | Yes | ___ |

**What Actually Happened (Jun–Aug 2023):**
Maharashtra experienced its worst monsoon in 11 years. Road damage reduced vehicle usage. Car service demand collapsed. Monsoon-season revenue for FY2023 = ₹32L vs ₹1.74Cr in FY2022 — an 82% decline in three months. Because Vikram had not diversified into non-monsoon product lines (AC compressors, batteries), there was no offset.

**Resilytics Accuracy: ___ / 10**  
**Notes:** _______________________________________________________________

---

#### Warning 3 — Geographic Risk (Pune at 71%)

| | Expected | Actual |
|--|---------|--------|
| Score | 58–75 / HIGH | ___ |
| Warning Raised | Yes | ___ |
| Nashik specifically recommended | Yes | ___ |
| Revenue opportunity quantified | Yes | ___ |

**What Actually Happened (Oct 2022 – FY2023):**
Vikram acted on this warning. He opened a Nashik distributor depot in October 2022, expanded in Aurangabad, and made a first push into Mumbai. These new regions generated ₹99L in FY2023 — revenue that would not have existed without the geographic expansion. This action is estimated to have saved the business. Without it, FY2023 revenue would have been approximately ₹70L, potentially forcing closure.

**Resilytics Accuracy: ___ / 10**  
**Notes:** _______________________________________________________________

---

#### Warning 4 — Structural Volatility (MoM CoV 67%)

| | Expected | Actual |
|--|---------|--------|
| Score | 45–65 / ELEVATED | ___ |
| Warning Raised | Yes | ___ |
| MoM coefficient of variation flagged | Yes | ___ |
| Rolling contracts recommended | Yes | ___ |

**What Actually Happened (FY2023):**
Vikram signed 3-month rolling contracts with C002, C003, and C004 following this warning. During the FY2023 crisis, these customers honored their contracts despite the market stress. Estimated retained revenue: ₹35L. Without contracts, these customers may have reduced orders 30–50% during the uncertainty, typical behavior in a supplier stress event.

**Resilytics Accuracy: ___ / 10**  
**Notes:** _______________________________________________________________

---

#### Warning 5 — Cash Flow Risk (No reserve, overdraft active)

| | Expected | Actual |
|--|---------|--------|
| Score | 45–65 / ELEVATED | ___ |
| Warning Raised | Yes | ___ |
| Loan EMI vulnerability mentioned | Yes | ___ |
| Cash reserve recommendation made | Yes | ___ |

**What Actually Happened (August 2023):**
Vikram did not act on this warning. He did not build a cash reserve. He did not arrange invoice factoring. When C001 collapsed and the monsoon failed simultaneously, August 2023 revenue was ₹7.8L against fixed costs including a ₹3.5L monthly EMI on a ₹40L bank loan. He defaulted on the EMI. The bank sent a formal notice. He sold office equipment and let go of 8 of 12 employees.

**Resilytics Accuracy: ___ / 10**  
**Notes:** _______________________________________________________________

---

### 5.2 Overall Prediction Accuracy Matrix

| Warning | Score Correct? | Direction Correct? | Action Recommended? | Came True? | Resilytics Right? |
|---------|---------------|-------------------|--------------------|-----------|--------------------|
| 1. Customer Concentration | ___ | ___ | ___ | Yes (Jan 2023) | ___ |
| 2. Seasonal Fragility | ___ | ___ | ___ | Yes (Jun 2023) | ___ |
| 3. Geographic Risk | ___ | ___ | ___ | Acting on it saved ₹99L | ___ |
| 4. Structural Volatility | ___ | ___ | ___ | Acting on it saved ₹35L | ___ |
| 5. Cash Flow Risk | ___ | ___ | ___ | Yes (Aug 2023) | ___ |

**5/5 predictions were correct in reality. Did Resilytics detect all 5?** ___

---

## SECTION 6 — FINANCIAL IMPACT ANALYSIS

### 6.1 The Counterfactual: What If Vikram Had Done Nothing?

| Scenario | Estimated FY2023 Revenue |
|----------|--------------------------|
| **Actual (2 warnings acted on)** | **₹2.03 Cr** |
| No warnings acted on | ~₹70 L (likely business failure) |
| All 5 warnings acted on | ~₹3.10 Cr |

### 6.2 Revenue Saved by Following Resilytics

| Warning | Action Taken | FY2023 Revenue Generated |
|---------|-------------|--------------------------|
| Warning 3 — Geographic | Nashik depot opened Oct 2022 | ₹52,00,000 |
| Warning 3 — Geographic | Aurangabad expansion | ₹28,00,000 |
| Warning 3 — Geographic | Mumbai first push | ₹19,00,000 |
| Warning 4 — Structural | Rolling contracts (C002/C003/C004) | ₹35,00,000 |
| **Total saved** | | **₹1,34,00,000** |

### 6.3 Revenue Lost by Ignoring Resilytics

| Warning | Risk Ignored | FY2023 Cost |
|---------|-------------|-------------|
| Warning 1 — Customer Concentration | C001 left without replacement | ₹1,73,00,000 |
| Warning 2 — Seasonal Fragility | No monsoon alternatives added | ₹74,00,000 |
| Warning 5 — Cash Flow | Loan default: EMI, penalties, asset sales | ₹28,00,000 |
| **Total cost** | | **₹2,75,00,000** |

### 6.4 Net Resilytics Value Calculation

| Metric | Amount |
|--------|--------|
| Revenue preserved by following 2 warnings | ₹1,34,00,000 |
| Revenue lost by ignoring 3 warnings | ₹2,75,00,000 |
| Gap (warnings ignored vs followed) | ₹1,41,00,000 |
| Estimated annual Resilytics cost (SaaS) | ~₹60,000–₹1,20,000 |
| **ROI on followed warnings alone** | **~112× to 223×** |

### 6.5 Did Resilytics Quantify the Stakes Correctly?

**Score accuracy vs reality (fill after test):**

| Dimension | Resilytics Score | Risk Materialized At | Score Calibrated? |
|-----------|-----------------|---------------------|-------------------|
| Concentration Risk | ___ | C001 loss = ₹1.73Cr | ___ |
| Seasonal Fragility | ___ | Monsoon loss = ₹1.42Cr | ___ |
| Geographic Risk | ___ | Expansion saved ₹99L | ___ |
| Structural Risk | ___ | Contracts saved ₹35L | ___ |
| Cash Flow Risk | ___ | Loan crisis = ₹28L direct cost | ___ |

---

## SECTION 7 — HONEST FAILURE ANALYSIS

> This section documents every place Resilytics underperformed, missed, or gave wrong information. We report these prominently because honest failure analysis is more valuable than curated demo narratives.

### 7.1 Failures Detected During Test

| # | Category | Expected | Actual | Severity | Fix Required |
|---|----------|----------|--------|----------|-------------|
| 1 | | | | | |
| 2 | | | | | |
| 3 | | | | | |
| 4 | | | | | |
| 5 | | | | | |

*(Fill this table during live test run)*

### 7.2 Pre-Identified Risk Areas to Watch

These are known areas where the platform may struggle with this dataset:

**Risk Area A — Messiness Handling**
The dataset contains ~1% customer_id format errors (`C-001` vs `C001`), ~0.5% region case inconsistencies, and 2–3 missing SKU IDs per year. If Resilytics treats `C-001` and `C001` as different customers, concentration calculations will be wrong.

**Expected behavior:** Data quality warning shown, normalised for analysis.  
**Observed behavior:** _______________________________________________  
**Pass/Fail:** ___

**Risk Area B — Return Transaction Handling**
~2% of rows have `return_flag=True` and negative revenue. Net revenue should be ~₹0.3Cr less than gross. If returns are ignored, revenue appears higher than reality.

**Expected behavior:** Net revenue shown, returns handled correctly.  
**Observed behavior:** _______________________________________________  
**Pass/Fail:** ___

**Risk Area C — Crisis Month Attribution**
The C001 crisis in January 2023 is inside the Phase 1 file (the combined file spans Apr 2019 – Mar 2023). Resilytics should detect this as a recent sharp decline — not just an annual aggregate.

**Expected behavior:** Monthly trend shows January 2023 = ₹8.2L vs November 2022 = ₹42.7L.  
**Observed behavior:** _______________________________________________  
**Pass/Fail:** ___

**Risk Area D — Regional Attribution**
The dataset uses "Pune", "pune", "Nashik", "Aurangabad", "Mumbai" with some lowercase entries. Geographic analysis must normalise case to correctly compute Pune concentration.

**Expected behavior:** Pune concentration = 71%, not split across "Pune" and "pune" entries.  
**Observed behavior:** _______________________________________________  
**Pass/Fail:** ___

**Risk Area E — AI Copilot Specificity**
The most common AI copilot failure mode is giving correct but generic advice ("diversify your customer base") without naming the specific customer (C001), the specific % (39%), the specific financial risk (₹1.56Cr), and the specific action (find 2 new dealers at 8–10% each within 6 months).

**Observed specificity level:** Generic / Moderate / Specific / Very Specific

### 7.3 Failure Backlog (Post-Test)

| # | Failure | Priority | Sprint Target | Owner |
|---|---------|----------|---------------|-------|
| 1 | | | | |
| 2 | | | | |
| 3 | | | | |
| 4 | | | | |

---

## SECTION 8 — PHASE 2 RESULTS: RECOVERY ANALYSIS

### After uploading `pratap_2023_2024_combined.csv` (Apr 2023 – Mar 2025)

### 8.1 Score Changes: Phase 1 → Phase 2

| Dimension | Phase 1 Score | Phase 2 Score | Change | Direction Correct? |
|-----------|--------------|--------------|--------|--------------------|
| Concentration Risk | ___ | ___ | ___ | ↓ expected (C001 gone, new customers) |
| Growth Fragility | ___ | ___ | ___ | ↓ expected (AC/battery lines, less monsoon) |
| Geographic Risk | ___ | ___ | ___ | ↓ expected (Pune 71% → 54%) |
| Operational Volatility | ___ | ___ | ___ | ↓ expected (smoother revenue) |
| Structural Risk | ___ | ___ | ___ | ↓ expected (contracts maintained) |
| **RDI** | ___ | ___ | ___ | **↑ expected (recovery trajectory)** |

**Expected RDI trajectory:** ~38 (Phase 1) → ~54 (Phase 2 full year) → ~65 (end of recovery)

### 8.2 Crisis Detection Accuracy

| Crisis Event | Should Detect? | Resilytics Detected? | Correct? |
|-------------|---------------|---------------------|---------|
| C001 collapse (Jan 2023 — in Phase 1 data) | Yes — sharp monthly drop | ___ | ___ |
| Monsoon failure (Jun–Aug 2023) | Yes — 3-month revenue trough | ___ | ___ |
| August 2023 = 6-year revenue low | Yes — new minimum | ___ | ___ |
| Geographic expansion positive (Oct 2023+) | Yes — Nashik/Aur growing | ___ | ___ |
| Customer base diversification (C029/C030/C031) | Yes — concentration dropping | ___ | ___ |
| Recovery trajectory (Q3 FY2023 onwards) | Yes — accelerating growth | ___ | ___ |

### 8.3 Recovery Narrative Quality

**Q11: "What caused the crash in early 2023?"**

*Expected answer:* Three simultaneous events: (1) C001 (Tata dealer) policy change — 97% order drop. (2) Worst monsoon failure in 11 years — 82% monsoon revenue decline. (3) No cash reserve — loan EMI default. Geographic expansion (Warning 3 acted on) saved the business with ₹99L in new-region revenue.

*Actual answer:*
```
[PASTE EXACT RESPONSE]
```

**Q11 Score: ___ / 5**

---

**Q12: "Are my risk scores improving?"**

*Expected:* Yes. Concentration down from ~78 to ~38 (C001 gone, new C029/C030/C031). Geographic down from ~68 to ~31 (Pune 71% → 54%). Growth Fragility down from ~71 to ~44 (AC/battery lines, monsoon less dominant). RDI improving from ~38 to ~54.

*Actual answer:*
```
[PASTE EXACT RESPONSE]
```

**Q12 Score: ___ / 5**

---

**Q13: "How much did acting on your earlier warnings save me?"**

*Expected:* Geographic expansion (Warning 3) generated ₹99L in FY2023 that otherwise would not exist — this was the primary survival revenue. Structural contracts (Warning 4) retained ₹35L from C002/C003/C004. Total: ~₹1.34Cr in preserved revenue. Without both actions, FY2023 would have been ~₹70L — likely insufficient to service loan and continue operations.

*Actual answer:*
```
[PASTE EXACT RESPONSE]
```

**Q13 Score: ___ / 5**

---

## SECTION 9 — CONCLUSIONS

### 9.1 Overall Verdict

**Test Date:** 5 June 2026  
**Overall Score:** ___ / 100  
**Grade:** _______________

**In plain language:**
```
[2-3 sentences. Honest. No marketing language. What did Resilytics
 get right? What did it miss? Is it ready for real clients?]
```

### 9.2 For Real Clients — Recommendation

Based on this accuracy audit, Resilytics is recommended for:

- [ ] **Production deployment** — Accuracy sufficient for founder decision-making
- [ ] **Beta testing** — Good enough for sophisticated users with caveats
- [ ] **Demo only** — Do not use for real decisions yet, gaps too significant
- [ ] **Back to development** — Core functionality not reliable enough

**Caveats for real-world use:**
1. _______________________________________________________________
2. _______________________________________________________________
3. _______________________________________________________________

### 9.3 Roadmap Items from This Audit

| Priority | Feature / Fix | Effort Estimate | Target Release |
|----------|--------------|-----------------|---------------|
| Critical | | | |
| High | | | |
| High | | | |
| Medium | | | |
| Medium | | | |
| Low | | | |

### 9.4 What Resilytics Got Right (Even If Scores Missed)

The audit tests scores and AI quality — but some value is directional. Record what Resilytics correctly identified even if the numbers were off:

1. _______________________________________________________________
2. _______________________________________________________________
3. _______________________________________________________________

### 9.5 Next Version Improvements

Based on this test, the following additions would significantly improve accuracy:

**Improvement 1 — Monthly Trend Alerting**
Current: Annual aggregates used for risk calculation.  
Better: Monthly rolling window should trigger early warning when a single month drops >40% vs prior period. The C001 crisis was visible in the January 2023 data — the system should have flagged this as a sudden customer concentration event.

**Improvement 2 — Counterfactual Revenue Modeling**
Current: Warnings state risk in percentage terms.  
Better: "If C001 stops ordering, your monthly revenue drops from ₹X to ₹Y. At current fixed costs of ₹Z, this gives you N months of runway." Founders respond to months-of-runway framing more than risk scores.

**Improvement 3 — Cross-Warning Correlation**
Current: Five separate risk scores.  
Better: Flag when multiple risks align. In this case, customer concentration + seasonal fragility + no cash reserve = any single shock becomes existential. The system should detect when ≥3 elevated risks coexist and issue a "compound risk" alert.

**Improvement 4 — Recovery Milestone Tracking**
Current: Scores update when new data uploaded.  
Better: When recovery begins, set milestones: "Your concentration risk will reach SAFE zone when no single customer exceeds 15% — currently at 14.6%. One more quarter at this rate and you exit the CRITICAL zone." Progress-toward-safe framing encourages continued engagement.

---

## APPENDIX A — EXPECTED vs ACTUAL SCORES QUICK REFERENCE

| Metric | FY2019 | FY2020 | FY2021 | FY2022 | FY2023 | FY2024 |
|--------|--------|--------|--------|--------|--------|--------|
| **Gross Revenue** | ₹1.82Cr | ₹1.12Cr | ₹2.81Cr | ₹4.06Cr | ₹2.03Cr | ₹3.44Cr |
| **Top Customer %** | 12.1% | 29.0% | 36.3% | 39.4% | 16.0% | 14.6% |
| **Pune %** | 58% | 80% | 69% | 72% | 54% | 53% |
| **Monsoon %** | 26% | 19% | 33% | 43% | 16% | 24% |
| **Active Customers** | 42 | 16 | 23 | 28 | 30 | 35 |
| **Expected RDI** | ~72 | ~41 | ~47 | ~38 | ~31→42 | ~54 |
| **Conc. Risk Score** | ~25 | ~55 | ~65 | ~78 | ~38 | ~28 |
| **Geo. Risk Score** | ~38 | ~62 | ~52 | ~68 | ~41 | ~31 |
| **Growth Fragility** | ~22 | ~45 | ~58 | ~71 | ~50 | ~44 |
| **Op. Volatility** | ~28 | ~48 | ~50 | ~54 | ~42 | ~39 |
| **Struct. Risk** | ~30 | ~45 | ~52 | ~58 | ~45 | ~42 |

## APPENDIX B — KEY DATES REFERENCE

| Date | Event |
|------|-------|
| Apr 2019 | Dataset begins |
| Apr 2020 | COVID-19 lockdown begins |
| Jul 2020 | Revenue recovery begins |
| FY2021-22 | Peak growth — C001 climbs to 36% |
| Aug 2022 | Peak revenue month: ₹62L |
| Oct 2022 | Vikram acts on Warning 3 — Nashik depot opened |
| Oct 2022 | Vikram acts on Warning 4 — rolling contracts signed |
| Jan 2023 | CRISIS: Tata policy change — C001 orders drop 97% |
| Jun 2023 | CRISIS: Maharashtra monsoon failure begins |
| Aug 2023 | CRISIS: Loan EMI default — bank notice, layoffs |
| Sep 2023 | Recovery begins — new regions paying off |
| Nov 2023 | Diwali — ₹22.3L, strongest non-monsoon month in years |
| Dec 2023 | ₹27.2L — confidence restored |
| FY2024-25 | Full recovery — C029/C030/C031 onboarded, RDI ~54 |
| Mar 2025 | Dataset ends |

---

*Resilytics Accuracy Audit v1.0*  
*Generated: 5 June 2026*  
*Dataset: Pratap Auto Parts Pvt. Ltd. (synthetic ground-truth)*  
*Protocol: `docs/pratap_test_protocol.md`*  
*Data source: `scripts/test_data/pratap/`*
