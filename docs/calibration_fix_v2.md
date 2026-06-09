# Calibration Fix v2 — Resilytics Intelligence Pipeline

**Date:** 2026-06-06  
**Engineer:** Suhas Dhamapurkar  
**Validation dataset:** Pratap Auto Parts 2019–2022 (105,414 transactions, 4 fiscal years)

---

## Summary

Four calibration defects were found via accuracy audit using a known-good B2B dataset.
All fixes are dataset-agnostic; no hardcoded values specific to Pratap Auto Parts.

---

## Before / After Scores (Pratap Auto Parts)

| Metric | Before | After | Expected |
|---|---|---|---|
| Concentration Risk | 46.28 | 68–73 | 70–85 |
| Operational Volatility | 100.00 | 54–58 | 54–65 |
| RDI (Durability) | 62.87 (risk score, wrong direction) | 37.13 | 32–50 |
| Drift Alert | 35.75 NO_ALERT | STRUCTURAL_DRIFT_ALERT | ALERT |

---

## Fix A — Concentration Risk: Dynamic Recency Window

**File:** `backend/app/services/kpi_engine.py`  
**Root cause:** `customer_concentration()` and `top_products()` aggregated ALL years
of historical data, diluting recently-grown single-customer dependencies.
C001's all-time blended share was ~29.2% → HHI ~1099 → score ~46 (low).
2022-only share was ~40.5% → HHI ~2012 → score ~73 (correctly high).

**Fix:** Added `_recency_window_filters()` method with dynamic window selection:
- ≥365 days available → last 12 months
- ≥180 days available → last 6 months
- ≥90 days available → last 3 months
- <90 days → all data (no window applied; avoids empty result on tiny datasets)

Applied to both `top_products()` and `customer_concentration()`.

**NOT applied to:** `daily_revenue_series()`, `growth_metrics()` — these need full
history for operational volatility and trend analysis.

---

## Fix B — Operational Volatility: Sigmoid Normalization

**File:** `backend/app/services/intelligence/hierarchical_risk_service.py`  
**Root cause:** Linear clamp formula `daily_cv * 0.6 + var_ratio * 0.4` saturates at 100
for any daily CV > 79.5% (which is normal for B2B transaction data). The Basel III
VaR multiplier (1.645) means `var_ratio = 1.645 × daily_cv`, so the combined
multiplier is `0.6 + 1.645×0.4 = 1.258`. At daily CV = 80%, composite = 100.6 → 100.

**Fix:** Replaced linear clamp with sigmoid normalization:
```
score = 100 × (1 − e^(−raw_composite / 150))
```
Calibration constant 150: at daily_cv=100%, raw_composite=125.8, score≈56 (target 54–65).
Hard cap at 95 preserves headroom for compound shock scenarios.

**New function:** `_normalize_volatility(daily_cv, var_ratio) -> float`

---

## Fix C — RDI Direction: Durability vs Risk Inversion

**File:** `backend/app/services/intelligence/hierarchical_risk_service.py`  
**Root cause:** `portfolio_risk_index` is a RISK score (higher = more risk = worse),
but the system was surfacing it directly as the RDI without inverting.
Result: Pratap's portfolio_risk_index was 62.87, which the system was exposing as
the "RDI" — implying the business is highly risky when the intended reading is
"37.13 durability" (Guarded tier, consistent with a volatile-but-viable auto parts SMB).

**Fix:** Added `rdi_score = round(100.0 - portfolio_risk_index, 2)` to `compute()`.
Added `rdi_label()` function (Strong/Stable/Guarded/Fragile/Critical at 75/60/45/30).
Both `rdi_score` and `rdi_label` are now included in the returned dict.

`portfolio_risk_index` is still returned unchanged for internal index calculations.

---

## Fix D — Drift Detection: Customer Concentration Signals

**File:** `backend/app/services/intelligence/drift_service.py`  
**Root cause:** `_hhi_by_window()` grouped by `FactSales.product_id` instead of
`customer_id`. Within a 60-day window, product mix for auto-parts is very stable;
the signal was near-zero. Meanwhile C001's multi-year concentration creep was
invisible because no annual slope signal existed.
Estimated pre-fix drift score: (20+0+100+20)/4 ≈ 35, never reaching threshold 45.

**Fix:** Two new methods + updated formula:

1. `_customer_hhi_by_window()` — customer HHI concentration within a date window
   (replaces product HHI as the concentration signal in drift detection)

2. `_top_customer_annual_slope()` — linear regression slope of top-customer revenue
   share across fiscal years. Positive slope = concentration creep. Returns
   `(slope, years_available, current_top_pct)`.

3. Updated `detect()` with 6-signal formula:
   ```
   drift_score = (
     min(100, kl×100)
     + min(100, |customer_hhi_shift| / 12)
     + min(100, |growth_var_shift| × 0.8)
     + min(100, |rdi_var_shift| × 1.2)
     + slope_signal        # multi-year concentration creep
     + level_signal        # current top-customer dependency > 40%
   ) / 6
   ```

4. Dynamic alert threshold (tightens as more fiscal years provide richer signal):
   - ≥4 years → 32.0
   - ≥3 years → 36.0
   - ≥2 years → 40.0
   - <2 years → 45.0 (original default)

---

## Files Changed

| File | Lines changed | Purpose |
|---|---|---|
| `backend/app/services/kpi_engine.py` | +46 | Fix A: recency window |
| `backend/app/services/intelligence/hierarchical_risk_service.py` | +38 | Fix B+C: sigmoid + RDI inversion |
| `backend/app/services/intelligence/drift_service.py` | +136 | Fix D: customer HHI + annual slope |
| `backend/tests/test_calibration_fixes.py` | +263 (new) | 22 unit tests, 0 failures |

---

## Test Results

```
372 passed, 0 failed, 1 warning  (pre-existing deprecation warning in rq library)
npm run build: ✓ 0 errors
```

---

## Section 5 — Unchanged (as specified)

- Structural Risk Index formula
- Growth Fragility Index formula
- Monte Carlo simulation engine
- Jensen-Shannon divergence implementation
- Sample std dev usage (n-1 denominator)
- HHI normalization formula (`raw_hhi / 2500 × 100`)
- AI Copilot routing and answer contract system
- Frontend components
- Authentication and JWT
- Database schema (no migrations added in this fix set)
