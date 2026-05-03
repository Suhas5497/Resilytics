

from typing import Dict, Any
import math


def clamp(value: float, min_val: float = 0, max_val: float = 100) -> float:
    return max(min_val, min(max_val, value))


class ScoringEngine:

    # --------------------------------------------------
    # Growth Strength Score
    # --------------------------------------------------
    @staticmethod
    def growth_score(growth_metrics: Dict[str, Any]) -> float:
        avg_growth = growth_metrics.get("average_monthly_growth", 0)
        positive_ratio = growth_metrics.get("positive_growth_month_ratio_percent", 0)
        growth_std = growth_metrics.get("growth_std_dev", 0)

        avg_growth_score = clamp(avg_growth * 5)
        stability_penalty = clamp(growth_std * 3, 0, 40)

        score = (
            0.4 * avg_growth_score
            + 0.4 * positive_ratio
            + 0.2 * (100 - stability_penalty)
        )

        return round(clamp(score), 2)

    # --------------------------------------------------
    # Revenue Stability Score
    # --------------------------------------------------
    @staticmethod
    def stability_score(hourly_data: Dict[str, Any], growth_metrics: Dict[str, Any]) -> float:
        volatility = hourly_data.get("timing_insight", {}).get("revenue_volatility_index", 0)
        growth_std = growth_metrics.get("growth_std_dev", 0)

        volatility_score = clamp(100 - (volatility * 150))
        growth_penalty = clamp(growth_std * 2, 0, 50)

        score = (0.7 * volatility_score) + (0.3 * (100 - growth_penalty))
        return round(clamp(score), 2)

    # --------------------------------------------------
    # Product Diversification Score
    # --------------------------------------------------
    @staticmethod
    def product_diversification_score(top_products: Dict[str, Any]) -> float:
        summary = top_products.get("concentration_summary", {})

        top1 = summary.get("top_1_product_share_percent", 0)
        top3 = summary.get("top_3_product_share_percent", 0)
        hhi = summary.get("hhi_index", 0)

        concentration_penalty = (top1 * 0.5) + (top3 * 0.3) + (hhi / 100)

        score = clamp(100 - concentration_penalty)
        return round(score, 2)

    # --------------------------------------------------
    # Geographic Diversification Score
    # --------------------------------------------------
    @staticmethod
    def geographic_score(geo_data: Dict[str, Any]) -> float:
        summary = geo_data.get("geographic_summary", {})
        top_city = summary.get("top_city_share_percent", 0)
        geo_hhi = summary.get("geographic_hhi_index", 0)

        penalty = (top_city * 0.6) + (geo_hhi / 120)
        score = clamp(100 - penalty)

        return round(score, 2)

    # --------------------------------------------------
    # Operational Efficiency Score
    # --------------------------------------------------
    @staticmethod
    def operational_efficiency(hourly_data: Dict[str, Any]) -> float:
        insight = hourly_data.get("timing_insight", {})
        volatility = insight.get("revenue_volatility_index", 0)
        std_dev = insight.get("hourly_std_dev", 0)

        penalty = (volatility * 120) + (std_dev * 0.1)
        score = clamp(100 - penalty)

        return round(score, 2)

    # --------------------------------------------------
    # Final Business Performance Index
    # --------------------------------------------------
    @staticmethod
    def business_performance_index(
        growth: float,
        stability: float,
        product: float,
        geo: float,
        ops: float,
    ) -> float:

        score = (
            0.30 * growth
            + 0.25 * stability
            + 0.20 * product
            + 0.15 * geo
            + 0.10 * ops
        )

        return round(clamp(score), 2)

    # --------------------------------------------------
    # Health Classification
    # --------------------------------------------------
    @staticmethod
    def health_label(score: float) -> str:
        if score >= 85:
            return "ELITE"
        if score >= 70:
            return "STRONG"
        if score >= 55:
            return "STABLE"
        if score >= 40:
            return "VULNERABLE"
        return "CRITICAL"