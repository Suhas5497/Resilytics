# Resilytics AI Copilot Fix Report

**Date:** 2026-05-13  
**Backend test suite:** ✓ 335 passed, 0 failed  
**Frontend build:** ✓ 0 errors, 0 warnings  
**Intent routing tests:** ✓ 14/14 passed

---

## Root Cause Analysis

The assistant gave generic answers to every question because:

1. **IntentClassifier** had only 9 intents — all product, region, customer, and trend questions fell through to `unknown` or were mis-classified
2. **Critical bug**: `"top customer"`, `"largest customer"`, `"top product"` were listed inside the `shock_simulation` pattern, causing those questions to trigger a simulation instead of a data lookup
3. **ToolRouter** only called `CompositeIntelligenceService` for all tools — same pre-computed payload for every question regardless of what was asked
4. **KPIEngine** had correct granular methods (`top_products`, `revenue_by_city`, `customer_concentration`, `monthly_trend`) but they were never invoked by the assistant pipeline

---

## Files Changed

| File | Change |
|------|--------|
| `backend/app/services/assistant/intent_classifier.py` | Added 4 new intents, fixed shock_simulation bug, added routing patterns, added `exclude_region` entity extraction |
| `backend/app/services/assistant/tool_registry.py` | Registered 4 new tools with correct backend mappings |
| `backend/app/services/assistant/tool_router.py` | Added 4 new tool methods + `_products_outside_region()` helper, updated `_summarize()` |
| `backend/app/services/assistant/planner_service.py` | Added 4 new plan templates + `_dynamic_steps()` entries |
| `backend/app/services/assistant/hybrid_agent_service.py` | Added 4 new response builders, updated `_follow_up_questions()` with context-specific questions, added `_strategic_insight()` branches, updated `_supporting_metrics()`, added `_month_name()` helper |

---

## New Intents and Tools

| Intent | Tool | Question Patterns | Data Source |
|--------|------|-------------------|-------------|
| `granular_product_analysis` | `get_product_analysis` | "which product", "top product", "top N products", "best selling", "product outside [city]" | `KPIEngine.top_products()` |
| `granular_region_analysis` | `get_region_analysis` | "which city", "which region", "expand into", "region revenue", "top city" | `KPIEngine.revenue_by_city()` |
| `granular_customer_analysis` | `get_customer_analysis` | "top customer", "largest customer", "who buys", "customer dependency" | `KPIEngine.customer_concentration()` |
| `monthly_trend_analysis` | `get_monthly_trend` | "which month", "best month", "monthly revenue", "revenue trend", "revenue growing" | `KPIEngine.monthly_trend()` |

---

## Intent Routing Test Results (14/14)

| # | Question | Expected Intent | Got | Result |
|---|----------|----------------|-----|--------|
| 1 | Which product sells best in my business? | `granular_product_analysis` | `granular_product_analysis` | ✓ |
| 2 | What are my top 5 products by revenue? | `granular_product_analysis` | `granular_product_analysis` | ✓ |
| 3 | Which products sell best outside Mumbai market? | `granular_product_analysis` | `granular_product_analysis` | ✓ |
| 4 | Which city generates the most revenue for us? | `granular_region_analysis` | `granular_region_analysis` | ✓ |
| 5 | Which region should I expand into next quarter? | `granular_region_analysis` | `granular_region_analysis` | ✓ |
| 6 | Who is my top customer by revenue? | `granular_customer_analysis` | `granular_customer_analysis` | ✓ |
| 7 | Who is my largest customer and how dependent am I? | `granular_customer_analysis` | `granular_customer_analysis` | ✓ |
| 8 | Which month has the best revenue this year? | `monthly_trend_analysis` | `monthly_trend_analysis` | ✓ |
| 9 | Is my revenue growing or declining? | `monthly_trend_analysis` | `monthly_trend_analysis` | ✓ |
| 10 | What is my monthly revenue trend? | `monthly_trend_analysis` | `monthly_trend_analysis` | ✓ |
| 11 | What is my business health? | `business_health_diagnosis` | `business_health_diagnosis` | ✓ |
| 12 | What are my main risk drivers? | `risk_driver_analysis` | `risk_driver_analysis` | ✓ |
| 13 | What is the revenue forecast for next quarter? | `forecast_request` | `forecast_request` | ✓ |
| 14 | What happens if revenue drops 20%? | `shock_simulation` | `shock_simulation` | ✓ |

---

## Sample Answer Quality (Deterministic Fallback)

### Q: Which product sells best in my business?

> **Problem:** Saree (45.2%) is the top revenue driver at ₹18,40,000.  
> **Cause:** Top 3 products by revenue: Saree (45.2%), Lehenga (28.1%), Dupatta (12.3%). High product concentration — top SKU contributes over 25% of revenue.  
> **Recommended Decision:** Protect revenue from Saree with inventory and pricing priority. Diversify by expanding the second-tier products to reduce concentration risk.  
> **Follow-ups:** What happens if Saree loses 30% of its volume? / Which region sells this product the most? / Should we run a shock simulation on product concentration?

### Q: Who is my largest customer and how dependent am I?

> **Problem:** DANGER: Ranjith Enterprises accounts for 41.3% of revenue (₹22,10,000) — this is a critical single-customer dependency.  
> **Cause:** Top 3 customers by revenue: Ranjith Enterprises (41.3%), Meena Textiles (18.2%), SunTech (9.1%). Revenue is dangerously concentrated — losing this customer would be a major crisis.  
> **Recommended Decision:** Immediately begin customer diversification — add at least 3 new enterprise accounts to reduce Ranjith Enterprises below 25%.  
> **Follow-ups:** What happens if Ranjith Enterprises churns entirely? / Which product does this customer buy most? / How do we reduce dependency on a single customer?

### Q: Is my revenue growing or declining?

> **Problem:** Revenue is declining over the last 8 months. Best month: Mar 2025 at ₹28,50,000. Worst month: Oct 2025 at ₹14,20,000.  
> **Cause:** Average monthly revenue: ₹21,34,000. Revenue spread: ₹14,20,000 (low) to ₹28,50,000 (peak), a 101% variation. Declining trend signals structural pressure — revenue has been falling.  
> **Recommended Decision:** Investigate the root cause of the declining trend — check if it is seasonal or structural.  
> **Follow-ups:** What products drove revenue in Mar 2025? / Is the declining trend linked to a specific customer or region? / Should we run a 90-day forecast based on this trend?

---

## Bug Fix: shock_simulation Mis-classification

**Before:** `"top customer"`, `"largest customer"`, `"top product"` were inside the `shock_simulation` pattern block, causing:
- "Who is my top customer?" → `shock_simulation` (wrong — triggered a 12s async job)
- "What is my best product?" → `shock_simulation` (wrong — same)

**After:** These tokens removed from `shock_simulation`. New patterns added before the shock check route them correctly to `granular_customer_analysis` and `granular_product_analysis`.

---

## Build Verification

```
Backend:  335 passed in 46.22s
Frontend: ✓ built in 11.56s (0 errors, 0 warnings)
```
