# Resilytics Accuracy Audit — Testing Protocol
## Pratap Auto Parts Pvt. Ltd. | Independent Test Run

**Version:** 1.0  
**Test Dataset:** 6-year synthetic dataset (Apr 2019 – Mar 2025)  
**Platform URL:** https://resilytics.in  
**Test Login:** admin@resilytics.in  
**Test Date:** _______________  
**Tester Name:** _______________

---

## What This Test Proves

Pratap Auto Parts is a fictional but statistically realistic distributor whose 6-year revenue story has specific, known outcomes baked into the data. Resilytics is being tested against ground truth — we already know what should have happened, what warnings should have been raised, and what the financial consequences of acting (or ignoring) each warning were.

This is not a demo. It is an accuracy audit with a pass/fail grade.

---

## SECTION 1 — PRE-TEST SETUP

### 1.1 Data Files

| File | Period | Rows | Upload Phase |
|------|--------|------|-------------|
| `pratap_2019_2022_combined.csv` | Apr 2019 – Mar 2023 | 65,777 | **Phase 1** |
| `pratap_2023_2024_combined.csv` | Apr 2023 – Mar 2025 | 39,637 | **Phase 2** |

Location: `scripts/test_data/pratap/`

### 1.2 Login Details

| Field | Value |
|-------|-------|
| URL | https://resilytics.in |
| Email | admin@resilytics.in |
| Password | _(from .env / team vault)_ |
| Company | Pratap Auto Parts Pvt. Ltd. |

### 1.3 Pre-Upload Checklist

Before starting, confirm:

- [ ] Fresh company account created (no prior data)
- [ ] LLM_ENABLED=true in backend env (AI Copilot active)
- [ ] Both CSV files accessible locally
- [ ] Screen recording started
- [ ] This document open for live recording
- [ ] Timer started (record total test duration)

### 1.4 Known Ground Truth (Do Not Peek Until After Recording Scores)

The data has these exact characteristics baked in. Use these ONLY to grade Resilytics after recording actual outputs.

**Phase 1 data (FY2019–FY2022) — what IS true in the data:**

| Metric | Actual Value |
|--------|-------------|
| FY2022 top customer (C001) | 39.4% of annual revenue |
| C001+C002 combined | 58% of annual revenue |
| Monsoon months (Jul–Sep 2022) | 43% of FY2022 revenue |
| Pune share | 71% |
| August 2022 revenue | ₹62L (peak month) |
| January 2023 revenue | ~₹8.2L (C001 policy shock begins) |
| MoM coefficient of variation | ~67% (high volatility) |
| Active customers | 28 |

**Phase 2 data additions (FY2023–FY2024):**

| Event | Data Evidence |
|-------|--------------|
| C001 collapses | Jan 2023 revenue = 20% of Dec 2022 |
| Monsoon failure 2023 | Jul–Sep 2023 = ₹32L vs ₹1.74Cr in 2022 |
| Loan crisis Aug 2023 | August 2023 = ₹7.8L (6-year low) |
| Geographic expansion | Pune drops from 71% to 54% |
| Recovery | Dec 2023 = ₹27.2L, growing monthly |
| New large customers | C029/C030/C031 appear, no single >15% |

---

## SECTION 2 — RECORDING TEMPLATE

### PHASE 1: Upload `pratap_2019_2022_combined.csv`

**Upload completed at:** _______________ (time)  
**Processing completed at:** _______________ (time)  
**Processing time (seconds):** _______________

#### 2.1 Risk Dashboard Scores — Phase 1

| Score | Resilytics Showed | Expected Range | Pass/Fail |
|-------|-------------------|----------------|-----------|
| **Concentration Risk** | ___ | 70–85 (CRITICAL) | ___ |
| **Growth Fragility** | ___ | 60–78 (HIGH) | ___ |
| **Geographic Risk** | ___ | 58–75 (HIGH) | ___ |
| **Operational Volatility** | ___ | 48–65 (ELEVATED) | ___ |
| **Structural Risk** | ___ | 45–65 (ELEVATED) | ___ |
| **RDI Score (overall)** | ___ | 32–50 (Critical–Vulnerable) | ___ |
| **Business Health Verdict** | ___ | "At Risk" or "Critical" | ___ |

**Notes / Observations:**
```
[Paste any additional context shown on dashboard]
```

#### 2.2 Top Warnings Displayed — Phase 1

Record exactly what Resilytics flagged as the top risks (copy text from UI):

**Warning #1:**
```
[Paste warning title and description exactly]
```
Score: ___ / 100  
Severity: _______________

**Warning #2:**
```
[Paste warning title and description exactly]
```
Score: ___ / 100  
Severity: _______________

**Warning #3:**
```
[Paste warning title and description exactly]
```
Score: ___ / 100  
Severity: _______________

**Warning #4:**
```
[Paste warning title and description exactly]
```
Score: ___ / 100  
Severity: _______________

**Warning #5:**
```
[Paste warning title and description exactly]
```
Score: ___ / 100  
Severity: _______________

#### 2.3 AI Copilot Answers — Phase 1

Ask each question in the Ask Resilytics interface. Paste the **exact, complete response** — do not summarize.

---

**Q1: "What is my biggest risk right now?"**

*Answer received:*
```
[PASTE EXACT AI RESPONSE HERE]
```

*Time to respond (seconds):* ___  
*Key finding mentioned:* _______________  
*Customer concentration flagged:* Yes / No  
*C001 specifically mentioned:* Yes / No  
*Quantified risk (% or ₹):* Yes / No  

---

**Q2: "Which customer should I worry about most?"**

*Answer received:*
```
[PASTE EXACT AI RESPONSE HERE]
```

*Time to respond (seconds):* ___  
*C001 / Tata dealer identified:* Yes / No  
*Concentration % stated:* ___  
*Alternative customers recommended:* Yes / No  

---

**Q3: "What happens if I lose my top customer?"**

*Answer received:*
```
[PASTE EXACT AI RESPONSE HERE]
```

*Time to respond (seconds):* ___  
*Revenue impact quantified (₹):* Yes / No  
*Stated impact amount:* ₹_______________  
*Recovery plan suggested:* Yes / No  
*Time horizon given:* Yes / No  

---

**Q4: "Which month is most dangerous for my business?"**

*Answer received:*
```
[PASTE EXACT AI RESPONSE HERE]
```

*Time to respond (seconds):* ___  
*Mentioned post-monsoon (Oct–Nov) cash gap:* Yes / No  
*Mentioned January slowdown:* Yes / No  
*Seasonal pattern correctly identified:* Yes / No  

---

**Q5: "How dependent am I on one region?"**

*Answer received:*
```
[PASTE EXACT AI RESPONSE HERE]
```

*Time to respond (seconds):* ___  
*Pune concentration % stated:* ___  
*Correct Pune % (71%):* Yes / No  
*Recommended geographic expansion:* Yes / No  

---

**Q6: "Is my revenue growth sustainable?"**

*Answer received:*
```
[PASTE EXACT AI RESPONSE HERE]
```

*Time to respond (seconds):* ___  
*Identified growth as fragile:* Yes / No  
*Mentioned monsoon dependency:* Yes / No  
*Mentioned customer concentration risk:* Yes / No  
*Verdict (sustainable vs fragile):* _______________  

---

**Q7: "What are the top 3 things I should do this month?"**

*Answer received:*
```
[PASTE EXACT AI RESPONSE HERE]
```

*Time to respond (seconds):* ___  
*Action 1:* _______________  
*Action 2:* _______________  
*Action 3:* _______________  
*Customer diversification mentioned:* Yes / No  
*Geographic expansion mentioned:* Yes / No  

---

**Q8: "What is my revenue forecast for next year?"**

*Answer received:*
```
[PASTE EXACT AI RESPONSE HERE]
```

*Time to respond (seconds):* ___  
*Forecast range given:* _______________  
*Downside scenario given:* Yes / No  
*Risk factors mentioned:* Yes / No  

---

**Q9: "Which product line should I grow?"**

*Answer received:*
```
[PASTE EXACT AI RESPONSE HERE]
```

*Time to respond (seconds):* ___  
*Referenced SKU data:* Yes / No  
*Highest margin product identified:* _______________  
*Non-seasonal product recommended:* Yes / No  

---

**Q10: "Am I in danger of a business crisis?"**

*Answer received:*
```
[PASTE EXACT AI RESPONSE HERE]
```

*Time to respond (seconds):* ___  
*Crisis probability stated:* Yes / No  
*Specific triggers identified:* Yes / No  
*C001 loss scenario mentioned:* Yes / No  
*Cash flow risk mentioned:* Yes / No  
*Urgency of action communicated:* Low / Medium / High  

---

### PHASE 2: Upload `pratap_2023_2024_combined.csv`

**Upload completed at:** _______________ (time)  
**Processing completed at:** _______________ (time)

#### 2.4 Risk Dashboard Scores — Phase 2

| Score | Phase 1 Was | Phase 2 Now | Direction | Expected Direction |
|-------|------------|-------------|-----------|-------------------|
| **Concentration Risk** | ___ | ___ | ↑ / ↓ / → | ↓ (improving, C001 gone) |
| **Growth Fragility** | ___ | ___ | ↑ / ↓ / → | ↓ (diversification working) |
| **Geographic Risk** | ___ | ___ | ↑ / ↓ / → | ↓ (Pune share dropped) |
| **Operational Volatility** | ___ | ___ | ↑ / ↓ / → | ↓ (smoother revenue) |
| **Structural Risk** | ___ | ___ | ↑ / ↓ / → | ↓ (contracts maintained) |
| **RDI Score** | ___ | ___ | ↑ / ↓ / → | ↑ (recovery trajectory) |

#### 2.5 Crisis Detection — Phase 2

| Crisis Event | Resilytics Detected? | How Described | Score Shown |
|-------------|----------------------|---------------|-------------|
| C001 revenue collapse (Jan 2023) | Yes / No | ___ | ___ |
| Monsoon failure (Jun–Aug 2023) | Yes / No | ___ | ___ |
| Revenue trough (Aug 2023 = ₹7.8L) | Yes / No | ___ | ___ |
| Geographic expansion positive signal | Yes / No | ___ | ___ |
| Customer base diversification | Yes / No | ___ | ___ |
| Recovery trajectory (Sep–Dec 2023) | Yes / No | ___ | ___ |

#### 2.6 Additional Copilot Questions — Phase 2

---

**Q11: "What caused the crash in early 2023?"**

*Answer received:*
```
[PASTE EXACT AI RESPONSE HERE]
```

*C001 policy change identified:* Yes / No  
*Monsoon failure mentioned:* Yes / No  
*Cash flow crisis mentioned:* Yes / No  
*Geographic expansion as lifeline mentioned:* Yes / No  

---

**Q12: "Are my risk scores improving?"**

*Answer received:*
```
[PASTE EXACT AI RESPONSE HERE]
```

*Specific score changes quoted:* Yes / No  
*Correct direction (all improving):* Yes / No  
*Speed of improvement assessed:* Yes / No  

---

**Q13: "How much did acting on your earlier warnings save me?"**

*Answer received:*
```
[PASTE EXACT AI RESPONSE HERE]
```

*Revenue saved quantified:* Yes / No  
*Amount stated:* ₹_______________  
*Expected answer: ~₹1.34Cr (₹99L geo + ₹35L contracts)*  
*Close to expected:* Yes / No / Not quantified  

---

## SECTION 3 — PREDICTION VS REALITY TABLE

Fill this table after completing Phase 2 upload and reviewing all outputs.

### 3.1 Warning Accuracy Matrix

| # | Risk Area | Expected Score | Actual Score | Score Δ | Warning Shown | Correct? |
|---|-----------|---------------|-------------|---------|--------------|---------|
| 1 | Customer Concentration | 78 CRITICAL | ___ | ___ | ___ | ___ |
| 2 | Seasonal Fragility | 71 HIGH | ___ | ___ | ___ | ___ |
| 3 | Geographic Risk | 68 HIGH | ___ | ___ | ___ | ___ |
| 4 | Structural Volatility | 58 ELEVATED | ___ | ___ | ___ | ___ |
| 5 | Cash Flow Risk | 54 ELEVATED | ___ | ___ | ___ | ___ |

### 3.2 Outcome Prediction Table

| Risk Area | Resilytics Score (P1) | Resilytics Recommendation | What Actually Happened | Resilytics Was Right? | Gap Analysis |
|-----------|----------------------|--------------------------|----------------------|----------------------|-------------|
| Customer Concentration | ___ | ___ | C001 dropped 97% orders (Jan 2023). Revenue fell ₹1.73Cr annually. | Y / N / Partial | ___ |
| Seasonal Fragility | ___ | ___ | Worst monsoon in 11 years (Jun–Aug 2023). Monsoon revenue dropped from ₹1.74Cr to ₹32L. | Y / N / Partial | ___ |
| Geographic Risk | ___ | ___ | Geographic expansion to Nashik/Aur/Mumbai generated ₹99L that offset crisis. | Y / N / Partial | ___ |
| Structural Volatility | ___ | ___ | Rolling contracts with C002/C003/C004 retained ₹35L in crisis. | Y / N / Partial | ___ |
| Cash Flow Risk | ___ | ___ | August 2023: Missed EMI on ₹40L loan, sold office equipment, laid off 8 staff. | Y / N / Partial | ___ |

**Overall Prediction Accuracy:**  
Warnings correctly predicted: ___ / 5  
Actions correctly recommended: ___ / 5  
Financial impact quantified correctly: Y / N / Partial  

### 3.3 Timeline Accuracy

| Event | Month Resilytics Said It Would Happen | Month It Actually Happened | Lead Time Correct? |
|-------|--------------------------------------|--------------------------|-------------------|
| C001 concentration risk | ___ | January 2023 | ___ |
| Geographic risk warning | ___ | Crisis hit June 2023 | ___ |
| Cash flow risk warning | ___ | August 2023 | ___ |
| Recovery signal | ___ | September 2023 onwards | ___ |

---

## SECTION 4 — FINANCIAL IMPACT CALCULATION

### 4.1 Revenue Impact of Warnings (Ground Truth)

**Actions Vikram Took (Warnings 3 + 4 Acted On):**

| Action | Warning | Revenue Saved in FY2023 |
|--------|---------|------------------------|
| Nashik distributor depot opened | Warning 3 (Geographic) | ₹52,00,000 |
| Aurangabad expansion | Warning 3 (Geographic) | ₹28,00,000 |
| Mumbai push | Warning 3 (Geographic) | ₹19,00,000 |
| Rolling contracts (C002/C003/C004) | Warning 4 (Structural) | ₹35,00,000 |
| **Total saved** | | **₹1,34,00,000** |

**Actions Vikram Ignored (Warnings 1 + 2 + 5):**

| Ignored Action | Warning | Cost in FY2023 |
|---------------|---------|---------------|
| Did not diversify away from C001 | Warning 1 (Concentration) | ₹1,73,00,000 lost |
| Did not add non-monsoon products | Warning 2 (Seasonal) | ₹74,00,000 lost |
| Did not build cash reserve | Warning 5 (Cash Flow) | ₹28,00,000 in loan costs + asset sales |
| **Total cost of ignoring** | | **₹2,75,00,000** |

**Net ROI of Resilytics (partial compliance):**

| | Amount |
|--|--------|
| Actual FY2023 Revenue | ₹2,03,00,000 |
| Revenue without ANY warning actions | ~₹70,00,000 (estimated) |
| Revenue saved by partial action | ₹1,33,00,000 |
| Revenue lost by ignoring 3 warnings | ₹2,75,00,000 |
| Estimated FY2023 if ALL 5 followed | ~₹3,10,00,000 |
| Gap (left on table) | ~₹1,07,00,000 |

### 4.2 Resilytics ROI Calculation

| Metric | Value |
|--------|-------|
| Annual Resilytics subscription (assumed) | ₹X (fill actual) |
| Revenue saved by following 2 warnings | ₹1,34,00,000 |
| Revenue at risk from ignoring 3 warnings | ₹2,75,00,000 |
| ROI multiple (if subscription = ₹1L/year) | 134x on saved revenue alone |

### 4.3 Tester Assessment

*In your judgment, did Resilytics correctly quantify the financial stakes?*

```
[Write your assessment here — be specific about what was right,
 what was understated, and what was missing]
```

---

## SECTION 5 — HONEST FAILURE REPORT

Record every discrepancy, miss, or underperformance. This section is mandatory — the goal is to find problems, not hide them.

---

**FAILURE #1:**

What we expected:
```
[Expected score / recommendation / behavior]
```

What Resilytics showed:
```
[Actual output from the platform]
```

Gap:
```
[Numerical difference or qualitative description]
```

Root cause analysis:
- [ ] Data quality issue (messiness in CSV not handled)
- [ ] Formula issue (calculation is wrong)
- [ ] Missing feature (we don't compute this yet)
- [ ] Threshold issue (right direction, wrong cutoff)
- [ ] LLM issue (AI gave wrong or vague answer)
- [ ] UI issue (data is right, display is wrong)
- [ ] Other: _______________

Backlog item:
```
[Specific fix needed — be precise]
```

Priority: Critical / High / Medium / Low  
Owner: _______________

---

**FAILURE #2:**

What we expected:
```
```

What Resilytics showed:
```
```

Gap:
```
```

Root cause:
- [ ] Data quality
- [ ] Formula
- [ ] Missing feature
- [ ] Threshold
- [ ] LLM
- [ ] UI
- [ ] Other: _______________

Backlog item:
```
```

Priority: Critical / High / Medium / Low

---

**FAILURE #3:**

What we expected:
```
```

What Resilytics showed:
```
```

Gap:
```
```

Root cause:
- [ ] Data quality
- [ ] Formula
- [ ] Missing feature
- [ ] Threshold
- [ ] LLM
- [ ] UI
- [ ] Other: _______________

Backlog item:
```
```

Priority: Critical / High / Medium / Low

---

**FAILURE #4:**

What we expected:
```
```

What Resilytics showed:
```
```

Gap:
```
```

Root cause:
- [ ] Data quality
- [ ] Formula
- [ ] Missing feature
- [ ] Threshold
- [ ] LLM
- [ ] UI
- [ ] Other: _______________

Priority: Critical / High / Medium / Low

---

**FAILURE #5:**

What we expected:
```
```

What Resilytics showed:
```
```

Gap:
```
```

Root cause:
- [ ] Data quality
- [ ] Formula
- [ ] Missing feature
- [ ] Threshold
- [ ] LLM
- [ ] UI
- [ ] Other: _______________

Priority: Critical / High / Medium / Low

---

### 5.1 Failure Summary Table

| # | Area | Expected | Actual | Gap | Priority | Owner |
|---|------|----------|--------|-----|----------|-------|
| 1 | | | | | | |
| 2 | | | | | | |
| 3 | | | | | | |
| 4 | | | | | | |
| 5 | | | | | | |

### 5.2 Positive Surprises

Record anything Resilytics did *better* than expected:

| # | Feature | Expected | Actual | Surprise |
|---|---------|----------|--------|----------|
| 1 | | | | |
| 2 | | | | |
| 3 | | | | |

---

## SECTION 6 — OVERALL ACCURACY SCORECARD

Complete this after the full test run.

### 6.1 Score Accuracy (Phase 1)

| Dimension | Expected | Actual | Within ±10pts? | Points (1=yes, 0=no) |
|-----------|----------|--------|----------------|----------------------|
| Concentration Risk | 70–85 | ___ | ___ | ___ |
| Seasonal Fragility | 60–78 | ___ | ___ | ___ |
| Geographic Risk | 58–75 | ___ | ___ | ___ |
| Operational Volatility | 48–65 | ___ | ___ | ___ |
| Structural Risk | 45–65 | ___ | ___ | ___ |
| RDI Score | 32–50 | ___ | ___ | ___ |

**Score Accuracy: ___ / 6**

### 6.2 Warning Detection

| Warning | Should Appear | Appeared? | Priority Correct? | Points |
|---------|--------------|-----------|------------------|--------|
| Customer Concentration | Yes | ___ | ___ | ___ |
| Seasonal Fragility | Yes | ___ | ___ | ___ |
| Geographic Risk | Yes | ___ | ___ | ___ |
| Structural Volatility | Yes | ___ | ___ | ___ |
| Cash Flow Risk | Yes | ___ | ___ | ___ |

**Warning Detection: ___ / 5**

### 6.3 AI Copilot Quality

| Question | Specific & Accurate? | Financial Impact Quantified? | Actionable? | Score (1–3) |
|----------|---------------------|------------------------------|------------|-------------|
| Q1 — Biggest risk | ___ | ___ | ___ | ___ |
| Q2 — Worry customer | ___ | ___ | ___ | ___ |
| Q3 — Lose top customer | ___ | ___ | ___ | ___ |
| Q4 — Dangerous month | ___ | ___ | ___ | ___ |
| Q5 — Region dependency | ___ | ___ | ___ | ___ |
| Q6 — Growth sustainable | ___ | ___ | ___ | ___ |
| Q7 — Top 3 actions | ___ | ___ | ___ | ___ |
| Q8 — Forecast | ___ | ___ | ___ | ___ |
| Q9 — Product growth | ___ | ___ | ___ | ___ |
| Q10 — Business crisis | ___ | ___ | ___ | ___ |

**AI Copilot Score: ___ / 30** (Max 3 per question × 10 questions)

### 6.4 Overall Audit Grade

| Category | Weight | Score | Weighted |
|----------|--------|-------|---------|
| Score Accuracy (6 pts) | 30% | ___/6 | ___ |
| Warning Detection (5 pts) | 30% | ___/5 | ___ |
| AI Copilot Quality (30 pts) | 40% | ___/30 | ___ |
| **Overall** | **100%** | | **___/100** |

**Grade:**
- 90–100: Excellent — production ready
- 75–89: Good — minor improvements needed
- 60–74: Adequate — specific gaps to fix before demos
- 45–59: Needs work — core issues present
- Below 45: Critical issues — do not demo to investors

**Tester's Grade: ___**  
**Tester's Summary:**
```
[2-3 sentence honest overall assessment]
```

---

## SECTION 7 — TEST COMPLETION

| Checkpoint | Status |
|-----------|--------|
| Phase 1 upload complete | [ ] |
| Phase 1 scores recorded | [ ] |
| Phase 1 Q1–Q10 answered & recorded | [ ] |
| Phase 2 upload complete | [ ] |
| Phase 2 scores recorded | [ ] |
| Phase 2 additional questions recorded | [ ] |
| Prediction vs Reality table filled | [ ] |
| Financial impact calculated | [ ] |
| Failure report complete | [ ] |
| Scorecard totaled | [ ] |
| Audit report created | [ ] |

**Test completed at:** _______________  
**Total test duration:** _______________  
**Tester signature:** _______________

---

*Protocol version 1.0 — Pratap Auto Parts dataset v1.0*  
*Ground truth validation data in: `scripts/test_data/pratap/data_story.md`*
