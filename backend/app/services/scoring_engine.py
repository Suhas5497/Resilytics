from typing import Dict, Any


def clamp(value: float, min_val: float = 0, max_val: float = 100) -> float:
    return max(min_val, min(max_val, value))


class ScoringEngine:
    DEFAULT_WEIGHTS = {
        "growth": 0.30,
        "stability": 0.25,
        "concentration": 0.20,
        "geo": 0.15,
        "ops": 0.10,
    }

    # --------------------------------------------------
    # Growth Score
    # --------------------------------------------------
    @staticmethod
    def growth_score(growth_metrics: Dict[str, Any]) -> float:

        avg_growth = growth_metrics.get("average_monthly_growth", 0)
        positive_ratio = growth_metrics.get("positive_growth_month_ratio_percent", 0)
        growth_std = growth_metrics.get("growth_std_dev", 0)

        avg_growth_score = clamp(avg_growth * 5)
        stability_penalty = clamp(growth_std * 2)

        score = (
            0.5 * avg_growth_score
            + 0.3 * positive_ratio
            + 0.2 * (100 - stability_penalty)
        )

        return round(clamp(score), 2)

    # --------------------------------------------------
    # Stability Score
    # --------------------------------------------------
    @staticmethod
    def stability_score(hourly_data: Dict[str, Any], growth_metrics: Dict[str, Any]) -> float:

        volatility = hourly_data.get("timing_insight", {}).get("revenue_volatility_index", 0)
        growth_std = growth_metrics.get("growth_std_dev", 0)

        volatility_score = clamp(100 - (volatility * 150))
        growth_penalty = clamp(growth_std * 2)

        score = (0.6 * volatility_score) + (0.4 * (100 - growth_penalty))

        return round(clamp(score), 2)

    # --------------------------------------------------
    # Product Diversification
    # --------------------------------------------------
    @staticmethod
    def product_diversification_score(top_products: Dict[str, Any]) -> float:

        summary = top_products.get("concentration_summary", {})

        top1 = summary.get("top_1_product_share_percent", 0)
        top3 = summary.get("top_3_product_share_percent", 0)
        hhi = summary.get("hhi_index", 0)

        penalty = (top1 * 0.5) + (top3 * 0.3) + (hhi / 100)

        score = clamp(100 - penalty)

        return round(score, 2)

    # --------------------------------------------------
    # Geographic Score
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
    # Operational Efficiency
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
    # Compute RDI
    # --------------------------------------------------
    @staticmethod
    def normalize_weights(weights: Dict[str, float] | None = None) -> Dict[str, float]:
        source = dict(weights or ScoringEngine.DEFAULT_WEIGHTS)
        for key in ScoringEngine.DEFAULT_WEIGHTS:
            source[key] = max(0.0, float(source.get(key, ScoringEngine.DEFAULT_WEIGHTS[key])))

        total = sum(source.values())
        if total <= 0:
            source = ScoringEngine.DEFAULT_WEIGHTS.copy()
            total = sum(source.values())

        return {k: v / total for k, v in source.items()}

    @staticmethod
    def compute_rdi(
        growth_score: float,
        stability_score: float,
        product_score: float,
        geo_score: float,
        ops_score: float,
        weights: Dict[str, float] | None = None,
    ) -> float:
        w = ScoringEngine.normalize_weights(weights)

        rdi = (
            w["growth"] * growth_score
            + w["stability"] * stability_score
            + w["concentration"] * product_score
            + w["geo"] * geo_score
            + w["ops"] * ops_score
        )

        return round(clamp(rdi), 2)

    # Backward-compatible alias used by older services.
    @staticmethod
    def business_performance_index(
        growth: float,
        stability: float,
        product: float,
        geo: float,
        ops: float,
    ) -> float:
        return ScoringEngine.compute_rdi(
            growth_score=growth,
            stability_score=stability,
            product_score=product,
            geo_score=geo,
            ops_score=ops,
        )

    # --------------------------------------------------
    # Risk Classification
    # --------------------------------------------------
    @staticmethod
    def risk_label(score: float) -> str:

        if score >= 80:
            return "Low Risk"
        if score >= 65:
            return "Moderate Risk"
        if score >= 50:
            return "Elevated Risk"
        return "High Risk"

    # Backward-compatible alias used by older services.
    @staticmethod
    def health_label(score: float) -> str:
        return ScoringEngine.risk_label(score)
