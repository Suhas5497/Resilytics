from __future__ import annotations

import re
from typing import Any, Dict, Iterable, List


class StrategyPlaybookService:
    """Matches named strategies and provides concise execution playbooks."""

    PLAYBOOKS: Dict[str, Dict[str, Any]] = {
        "Concentration Risk Reduction Program": {
            "aliases": ["concentration risk reduction", "reduce concentration risk"],
            "summary": "Reduce dependence on a small set of SKUs, customers, or channels so one weak point cannot destabilize revenue.",
            "when_to_use": "Use when top-SKU or top-customer concentration is elevated and the business is brittle under stress.",
            "primary_actions": [
                "Shift demand toward secondary SKUs through bundles, attach motions, and channel mix changes.",
                "Rebalance sales and marketing incentives away from the hero product toward the next three to five viable products.",
                "Set explicit concentration guardrails for the top SKU, top customer, and top channel, then review them weekly.",
            ],
            "success_metrics": [
                "Top-SKU share and top-3 SKU share trend down.",
                "Revenue mix from secondary SKUs improves without margin damage.",
                "Downside risk and volatility improve as the mix becomes less brittle.",
            ],
            "watchouts": "Do not cut the hero product blindly. The goal is healthier mix, not self-inflicted revenue loss.",
        },
        "Operational Volatility Compression": {
            "aliases": ["volatility compression", "reduce operational volatility"],
            "summary": "Stabilize execution by reducing service, fulfillment, and operating variance before leaning into more growth.",
            "when_to_use": "Use when operational noise is amplifying commercial risk.",
            "primary_actions": [
                "Stabilize the worst variance drivers in fulfillment, service, and inventory handoffs.",
                "Introduce weekly variance reviews with owner-level action tracking.",
                "Pause aggressive growth bets until operating run-rate metrics normalize.",
            ],
            "success_metrics": [
                "Operational volatility index declines.",
                "Service and fulfillment metrics improve.",
                "Growth becomes more stable rather than spiky and fragile.",
            ],
            "watchouts": "Do not confuse variance compression with blunt cost cutting.",
        },
        "Balanced Growth And Mix Optimization": {
            "aliases": ["balanced growth", "mix optimization"],
            "summary": "Push growth while improving the product and channel mix so the business gets healthier as it scales.",
            "when_to_use": "Use when the business is broadly healthy but still has concentration or mix quality to improve.",
            "primary_actions": [
                "Invest behind the fastest-growing healthy-margin products and channels.",
                "Trim or redesign low-yield offers that drag mix quality.",
                "Track growth, margin, and concentration together so one metric does not improve by breaking another.",
            ],
            "success_metrics": [
                "Revenue and margin both improve.",
                "Concentration risk eases instead of worsening during growth.",
                "The mix shifts toward products and channels with durable repeat demand.",
            ],
            "watchouts": "Balanced growth still needs prioritization discipline.",
        },
        "Portfolio Rationalization": {
            "aliases": ["portfolio cleanup"],
            "summary": "Reduce fragility by removing or redesigning weak offers so the revenue base is healthier and easier to operate.",
            "when_to_use": "Use when the catalog has too many low-quality or low-leverage offers distorting focus and resilience.",
            "primary_actions": [
                "Rank offers by margin quality, concentration contribution, and operating burden.",
                "Retire, redesign, or deprioritize the weakest offers first.",
                "Reinvest capacity into the healthy products that can absorb the freed demand.",
            ],
            "success_metrics": [
                "Revenue mix quality improves after weak offers are removed.",
                "Operating complexity and exception volume decline.",
                "Concentration and margin both improve rather than moving in opposite directions.",
            ],
            "watchouts": "Removal decisions need migration paths for customers and demand.",
        },
        "SKU Diversification Program": {
            "aliases": ["diversify sku mix", "hero sku reduction"],
            "summary": "Reduce hero-SKU dependence by creating a healthier product mix across secondary SKUs and channels.",
            "when_to_use": "Use when one product dominates revenue and amplifies downside.",
            "primary_actions": [
                "Bundle the hero SKU with complementary products that can grow attach rate.",
                "Shift promotional focus toward the next two to four products with credible repeat demand.",
                "Set a target for hero-SKU share and monitor it every week.",
            ],
            "success_metrics": [
                "Hero-SKU share falls while total revenue holds or improves.",
                "Secondary SKU penetration improves across top channels.",
                "Scenario downside declines as mix broadens.",
            ],
            "watchouts": "Diversification should reduce fragility, not add clutter.",
        },
        "Retention + Pricing Defense": {
            "aliases": ["retention and pricing defense", "pricing defense"],
            "summary": "Protect near-term revenue by defending high-value customer retention and tightening pricing discipline at the same time.",
            "when_to_use": "Use when revenue risk is driven by churn pressure, discount leakage, or fragile customer economics.",
            "primary_actions": [
                "Deploy retention offers to high-value cohorts with strict margin guardrails.",
                "Differentiate save offers from standard pricing so rescue discounts do not leak into the wider base.",
                "Review cohort-level churn and realized price weekly until the pressure normalizes.",
            ],
            "success_metrics": [
                "High-value churn declines.",
                "Average realized price and contribution margin stabilize or improve.",
                "Revenue downside narrows without broad discount escalation.",
            ],
            "watchouts": "A retention program becomes destructive if it turns into broad-based discounting.",
        },
        "Portfolio Diversification": {
            "aliases": ["diversify the portfolio"],
            "summary": "Broaden the revenue base across products, customers, or channels so a single demand shock cannot dominate performance.",
            "when_to_use": "Use when shock analysis shows a narrow revenue base is amplifying downside.",
            "primary_actions": [
                "Expand demand into adjacent products, customer cohorts, or channels with proven conversion quality.",
                "Reallocate spend away from the most concentrated revenue source into the next highest-quality pools.",
                "Track concentration thresholds during the rollout so the portfolio genuinely broadens.",
            ],
            "success_metrics": [
                "Top-source concentration declines after reallocation.",
                "More revenue comes from the next best products, channels, or cohorts.",
                "Shock downside improves under rerun simulation.",
            ],
            "watchouts": "Diversification is not automatically safer if the new revenue pools are weak quality.",
        },
    }

    PREFIX_PATTERN = re.compile(r"^(mitigation|strategy|recommended decision|decision)\s*:\s*", re.IGNORECASE)

    @classmethod
    def _normalize(cls, value: str) -> str:
        text = str(value or "").strip()
        text = cls.PREFIX_PATTERN.sub("", text)
        text = text.replace("&", " and ").replace("+", " plus ")
        text = re.sub(r"[^a-z0-9]+", " ", text.lower())
        return re.sub(r"\s+", " ", text).strip()

    @classmethod
    def known_strategy_names(cls) -> List[str]:
        return list(cls.PLAYBOOKS.keys())

    @classmethod
    def playbook(cls, strategy_name: str) -> Dict[str, Any]:
        matched = cls.match_strategy_name(strategy_name)
        if not matched:
            return cls._heuristic_playbook(strategy_name)
        payload = dict(cls.PLAYBOOKS.get(matched) or {})
        payload["canonical_name"] = matched
        return payload

    @classmethod
    def match_strategy_name(cls, text: str, candidates: Iterable[str] | None = None) -> str:
        normalized = cls._normalize(text)
        if not normalized:
            return ""

        resolved_candidates = [str(item).strip() for item in list(candidates or []) if str(item).strip()]
        for strategy_name in cls.known_strategy_names():
            if strategy_name not in resolved_candidates:
                resolved_candidates.append(strategy_name)

        for candidate in resolved_candidates:
            candidate_norm = cls._normalize(candidate)
            if candidate_norm == normalized or (candidate_norm and (candidate_norm in normalized or normalized in candidate_norm)):
                return candidate

        for canonical_name, metadata in cls.PLAYBOOKS.items():
            aliases = [cls._normalize(alias) for alias in list(metadata.get("aliases") or [])]
            if any(alias and (alias == normalized or alias in normalized) for alias in aliases):
                return canonical_name
        return ""

    @classmethod
    def annotate_option(cls, strategy_name: str, option: Dict[str, Any] | None = None) -> Dict[str, Any]:
        playbook = cls.playbook(strategy_name)
        option = dict(option or {})
        return {
            "canonical_name": playbook.get("canonical_name") or strategy_name,
            "summary": playbook.get("summary"),
            "when_to_use": playbook.get("when_to_use"),
            "primary_actions": list(playbook.get("primary_actions") or []),
            "success_metrics": list(playbook.get("success_metrics") or []),
            "watchouts": playbook.get("watchouts"),
            "deterministic_rationale": option.get("recommended_mitigation", {}).get("rationale") or option.get("rationale"),
        }

    @classmethod
    def same_strategy(cls, left: str, right: str) -> bool:
        left_normalized = cls._normalize(left)
        right_normalized = cls._normalize(right)
        return bool(left_normalized and right_normalized and left_normalized == right_normalized)

    @classmethod
    def _heuristic_playbook(cls, strategy_name: str) -> Dict[str, Any]:
        normalized = cls._normalize(strategy_name)
        summary = "This strategy changes commercial and operating execution so the main structural weakness stops dominating the business."
        when_to_use = "Use when the named strategy is already recommended by deterministic ranking or when the current risk pattern clearly matches it."
        primary_actions = [
            "Translate the strategy into a small set of owned commercial and operating actions.",
            "Set measurable guardrails before rollout and review them weekly.",
            "Re-run Decision Scenarios after the first execution cycle to confirm the strategy is improving resilience.",
        ]
        success_metrics = [
            "The target risk signal improves after execution begins.",
            "Revenue quality does not deteriorate while the strategy is rolled out.",
            "The next scenario rerun confirms the strategy still outranks weaker alternatives.",
        ]
        watchouts = "Do not execute the label alone. Convert it into owned actions and verify the business signal improves."

        if any(token in normalized for token in ("concentration", "diversification", "portfolio", "sku")):
            summary = "This strategy reduces concentration by spreading revenue across more products, customers, or channels."
            when_to_use = "Use when one product, customer group, or revenue source is carrying too much of the business."
            primary_actions = [
                "Reduce dependency on the top revenue source by shifting demand into the next healthiest options.",
                "Reallocate sales and marketing attention toward secondary products or cohorts with real margin support.",
                "Track concentration thresholds weekly until the revenue mix is materially healthier.",
            ]
        elif any(token in normalized for token in ("pricing", "margin")):
            summary = "This strategy protects price realization and margin quality while keeping demand stable."
            when_to_use = "Use when margin leakage or discount sprawl is a bigger problem than raw demand weakness."
        elif any(token in normalized for token in ("ops", "operational", "volatility", "cost")):
            summary = "This strategy reduces operating variance so the business becomes easier to forecast and safer to scale."
            when_to_use = "Use when execution noise is amplifying commercial downside."
        return {
            "canonical_name": str(strategy_name or "").strip(),
            "summary": summary,
            "when_to_use": when_to_use,
            "primary_actions": primary_actions,
            "success_metrics": success_metrics,
            "watchouts": watchouts,
        }
