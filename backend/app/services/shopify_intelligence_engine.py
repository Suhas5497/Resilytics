from typing import Dict, Any, List

from app.services.kpi_engine import KPIEngine


def clamp(value: float, min_val: float = 0, max_val: float = 100) -> float:
    return max(min_val, min(max_val, value))


class ShopifyIntelligenceEngine:

    def __init__(self, db):
        self.kpi = KPIEngine(db)

    # ---------------------------------------------------
    # MAIN EXECUTIVE INTELLIGENCE METHOD
    # ---------------------------------------------------
    def shopify_revenue_intelligence(self, company_id: int, year: int) -> Dict[str, Any]:

        snapshot = self.kpi.revenue_snapshot(company_id=company_id)
        trend_data = self.kpi.monthly_trend(company_id=company_id, year=year)
        product_data = self.kpi.top_products(company_id=company_id, limit=20)
        hourly_data = self.kpi.hourly_distribution(company_id=company_id)
        growth_data = self.kpi.growth_metrics(company_id=company_id)

        dependency = self._sku_dependency_risk(product_data)
        momentum = self._growth_momentum(trend_data)
        ad_signal = self._ad_timing_signal(hourly_data)
        sku_tiers = self._sku_tier_classification(product_data)
        fragility = self._revenue_fragility_index(product_data, growth_data)

        revenue_health_score = self._revenue_health_score(
            dependency,
            momentum,
            fragility,
            ad_signal
        )

        return {
            "revenue_health_score": revenue_health_score,
            "sku_dependency_risk": dependency,
            "growth_momentum": momentum,
            "ad_spend_optimization": ad_signal,
            "sku_tier_classification": sku_tiers,
            "revenue_fragility_index": fragility,
            "priority_actions": self._generate_priority_actions(
                dependency,
                momentum,
                fragility,
                ad_signal
            )
        }

    # ---------------------------------------------------
    # SKU DEPENDENCY RISK
    # ---------------------------------------------------
    def _sku_dependency_risk(self, product_data: Dict[str, Any]) -> Dict[str, Any]:

        summary = product_data.get("concentration_summary", {})
        top1 = summary.get("top_1_product_share_percent", 0)
        top3 = summary.get("top_3_product_share_percent", 0)

        risk_score = clamp((top1 * 1.2) + (top3 * 0.6))

        if risk_score > 75:
            level = "HIGH"
        elif risk_score > 50:
            level = "MODERATE"
        else:
            level = "LOW"

        return {
            "risk_score": round(risk_score, 2),
            "risk_level": level,
            "top_1_share_percent": top1,
            "top_3_share_percent": top3
        }

    # ---------------------------------------------------
    # GROWTH MOMENTUM SIGNAL
    # ---------------------------------------------------
    def _growth_momentum(self, trend_data: List[Dict[str, Any]]) -> Dict[str, Any]:

        trend = trend_data
        revenues = [m["revenue"] for m in trend if m["revenue"] > 0]

        if len(revenues) < 4:
            return {"momentum": "INSUFFICIENT_DATA", "slope": 0}

        last_3 = revenues[-3:]
        slope = (last_3[-1] - last_3[0]) / 3

        if slope > 0:
            status = "ACCELERATING"
        elif slope < 0:
            status = "DECELERATING"
        else:
            status = "STABLE"

        return {
            "momentum": status,
            "slope_value": round(slope, 2)
        }

    # ---------------------------------------------------
    # AD SPEND TIMING SIGNAL
    # ---------------------------------------------------
    def _ad_timing_signal(self, hourly_data: Dict[str, Any]) -> Dict[str, Any]:

        hourly = [
            row for row in hourly_data.get("hourly_data", [])
            if row.get("hour") is not None and int(row.get("hour")) >= 0
        ]

        if not hourly:
            return {"note": "Hourly-level data unavailable."}

        sorted_hours = sorted(hourly, key=lambda x: x["revenue"], reverse=True)

        best_hours = [h["hour"] for h in sorted_hours[:3]]
        worst_hours = [h["hour"] for h in sorted_hours[-3:]]

        return {
            "best_hours_to_scale_ads": best_hours,
            "hours_to_reduce_spend": worst_hours
        }

    # ---------------------------------------------------
    # SKU TIER CLASSIFICATION
    # ---------------------------------------------------
    def _sku_tier_classification(self, product_data: Dict[str, Any]) -> Dict[str, List[str]]:

        products = product_data.get("top_products", [])

        hero = []
        growth = []
        long_tail = []

        for p in products:
            share = p.get("revenue_share_percent", 0)

            if share >= 20:
                hero.append(p["product"])
            elif share >= 5:
                growth.append(p["product"])
            else:
                long_tail.append(p["product"])

        return {
            "hero_products": hero,
            "growth_products": growth,
            "long_tail_products": long_tail
        }

    # ---------------------------------------------------
    # REVENUE FRAGILITY INDEX
    # ---------------------------------------------------
    def _revenue_fragility_index(self, product_data: Dict[str, Any], growth_data: Dict[str, Any]) -> Dict[str, Any]:

        summary = product_data.get("concentration_summary", {})
        hhi = summary.get("hhi_index", 0)

        growth_std = growth_data.get("growth_std_dev", 0)

        fragility_score = clamp((hhi / 50) + (growth_std * 2))

        if fragility_score > 70:
            level = "FRAGILE"
        elif fragility_score > 40:
            level = "MODERATE"
        else:
            level = "STABLE"

        return {
            "fragility_score": round(fragility_score, 2),
            "fragility_level": level
        }

    # ---------------------------------------------------
    # REVENUE HEALTH SCORE
    # ---------------------------------------------------
    def _revenue_health_score(
        self,
        dependency,
        momentum,
        fragility,
        ad_signal
    ) -> float:

        base = 100

        base -= dependency["risk_score"] * 0.3
        base -= fragility["fragility_score"] * 0.3

        if momentum["momentum"] == "DECELERATING":
            base -= 15
        elif momentum["momentum"] == "ACCELERATING":
            base += 10

        return round(clamp(base), 2)

    # ---------------------------------------------------
    # PRIORITY ACTIONS
    # ---------------------------------------------------
    def _generate_priority_actions(
        self,
        dependency,
        momentum,
        fragility,
        ad_signal
    ) -> List[str]:

        actions = []

        if dependency["risk_level"] == "HIGH":
            actions.append("Diversify revenue across additional SKUs immediately.")

        if momentum["momentum"] == "DECELERATING":
            actions.append("Increase customer acquisition and promotional campaigns.")

        if fragility["fragility_level"] == "FRAGILE":
            actions.append("Stabilize product mix and reduce revenue volatility.")

        if ad_signal:
            actions.append("Reallocate ad budget toward highest converting hours.")

        return actions
