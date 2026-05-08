"""Shared async response contract for Ask Resilytics.

This module is the single source of truth for queued / completed / failed
result-state behaviour in the assistant. It is consumed by both
:mod:`app.services.assistant.hybrid_agent_service` and
:mod:`app.services.assistant.ask_resilytics_service` so that scenario phrasing,
language safety, and follow-up question sets stay aligned across the two
narration layers.

A symmetric implementation lives at
``frontend/src/features/decisionos/asyncContract.ts`` so the front-end can
shape the same payload identically when the deterministic completion arrives
out-of-band via the job poller.

Design rules enforced here:

* All deterministic numbers are passed through untouched. This module only
  shapes language and structure.
* "Low risk" wording is gated behind ``downside_probability_3m <= 0.05``.
  Any phrasing about contained / manageable / remains low downside is
  stripped or rewritten when the actual downside is higher.
* Queued responses must echo the user's original business trigger (churn,
  revenue decline, etc.) rather than leading with baseline structural risk.
* Completed responses must include an explicit causal-bridge sentence when
  the dominant deterministic driver differs from the user's trigger.
* Follow-up questions are pairwise disjoint across queued / completed /
  failed so the chat surface visibly progresses with state.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Any, Dict, List, Literal, Optional


# ---------------------------------------------------------------------------
# Public types
# ---------------------------------------------------------------------------

ResultState = Literal["queued", "completed", "failed"]

LOW_RISK_DOWNSIDE_THRESHOLD = 0.05

# Phrases that are only acceptable when downside_probability_3m <= 0.05.
# When the actual downside is higher, ``LanguageSafety.forbid_containment_language``
# replaces these with explicit "exposure remains elevated at X%" wording.
LOW_RISK_PHRASES = (
    "immediate downside is contained",
    "downside is contained",
    "near-term downside remains low",
    "manageable downside profile",
    "manageable downside",
    "remains low",
)


@dataclass(frozen=True)
class ScenarioTrigger:
    """Structured representation of the business scenario the user asked about.

    The ``label`` is a short canonical tag used for branching (``"customer
    churn"``, ``"revenue decline"`` …). The ``subject`` is the human-friendly
    noun phrase used directly in narrative sentences. The ``percentage_text``
    captures any explicit magnitude in the question (``"10%"``).

    ``is_specific`` is False only for the generic fallback ``"downside
    scenario"``. Most narration logic should branch on this property to decide
    whether to lean on the user's trigger or the deterministic engine output.
    """

    label: str
    subject: str
    percentage_text: str
    module_phrase: str
    source_question: str

    @property
    def is_specific(self) -> bool:
        return self.label != "downside scenario"

    @property
    def descriptor(self) -> str:
        if self.percentage_text and self.is_specific:
            return f"{self.percentage_text} {self.label}"
        return self.label

    @classmethod
    def from_question(
        cls,
        question: Optional[str],
        *,
        active_recommendation: Optional[str] = None,
        follow_up_mode: Optional[str] = None,
    ) -> "ScenarioTrigger":
        normalized = re.sub(r"\s+", " ", str(question or "").strip().lower())
        percentage_match = re.search(r"(\d+(?:\.\d+)?)\s*%", normalized)
        percentage_text = f"{percentage_match.group(1)}%" if percentage_match else ""
        active = (active_recommendation or "").strip()
        mode = (follow_up_mode or "").strip()

        if mode == "simulate_recommendation" and active:
            return cls(
                label="strategy validation",
                subject=active,
                percentage_text=percentage_text,
                module_phrase="scenario",
                source_question=normalized,
            )
        if "recovery plan" in normalized or (
            "recovery" in normalized
            and any(token in normalized for token in ("simulation", "scenario", "plan"))
        ):
            return cls(
                label="recovery plan",
                subject="the recommended recovery plan",
                percentage_text=percentage_text,
                module_phrase="scenario",
                source_question=normalized,
            )
        if "customer churn" in normalized or re.search(r"\bchurn\b", normalized):
            return cls(
                label="customer churn",
                subject="customer churn",
                percentage_text=percentage_text,
                module_phrase="shock",
                source_question=normalized,
            )
        if "revenue" in normalized and any(
            token in normalized for token in ("drop", "decline", "falls", "down")
        ):
            return cls(
                label="revenue decline",
                subject="revenue decline",
                percentage_text=percentage_text,
                module_phrase="shock",
                source_question=normalized,
            )
        if "cost" in normalized and any(
            token in normalized for token in ("increase", "rise", "up")
        ):
            return cls(
                label="cost increase",
                subject="cost increase",
                percentage_text=percentage_text,
                module_phrase="scenario",
                source_question=normalized,
            )
        if (
            "major customer" in normalized
            or "lost customer" in normalized
            or "lose customer" in normalized
        ):
            return cls(
                label="major customer loss",
                subject="major customer loss",
                percentage_text=percentage_text,
                module_phrase="scenario",
                source_question=normalized,
            )
        if "price" in normalized:
            return cls(
                label="price change",
                subject="price change",
                percentage_text=percentage_text,
                module_phrase="scenario",
                source_question=normalized,
            )
        return cls(
            label="downside scenario",
            subject="the requested downside scenario",
            percentage_text=percentage_text,
            module_phrase="scenario",
            source_question=normalized,
        )


# ---------------------------------------------------------------------------
# Result state detection
# ---------------------------------------------------------------------------


def resolve_result_state(response: Dict[str, Any]) -> ResultState:
    """Single canonical detector for queued / completed / failed.

    Reads (in priority order):

    1. ``result_state`` — the new top-level field set by the assistant
       once it has explicitly classified its own state.
    2. ``job_status`` and ``impact.job_status`` — set by the async tool
       result envelope returned by ``ToolRouter``.
    3. ``status`` — fallback used by some scenario / shock payloads.
    4. ``confidence_level == "queued"`` — a legacy alias still emitted for
       one release of back-compat. TODO(v2): drop this branch.
    """

    explicit = str(response.get("result_state") or "").strip().lower()
    if explicit in {"queued", "completed", "failed"}:
        return explicit  # type: ignore[return-value]

    impact = response.get("impact") or {}
    raw_status = (
        response.get("job_status")
        or response.get("status")
        or (impact.get("job_status") if isinstance(impact, dict) else None)
        or ""
    )
    status = str(raw_status).strip().lower()
    if status in {"failed", "error"}:
        return "failed"
    if status in {"queued", "running"}:
        return "queued"

    # TODO(v2): drop legacy alias. confidence_level == "queued" is a
    # deprecated way to signal job state; new producers must set
    # result_state / job_status instead.
    legacy_label = str(response.get("confidence_level") or "").strip().lower()
    if legacy_label == "queued":
        return "queued"

    return "completed"


def has_async_envelope(tool_data: Optional[Dict[str, Any]]) -> bool:
    """True when a tool result data block matches the async-job envelope."""

    if not isinstance(tool_data, dict):
        return False
    return bool(tool_data.get("async")) or bool(tool_data.get("job_id"))


# ---------------------------------------------------------------------------
# Language safety
# ---------------------------------------------------------------------------


class LanguageSafety:
    """Guards against contradictory low-risk phrasing.

    The rule is: low-risk language ("contained", "manageable downside",
    "remains low") is allowed only when the deterministic
    ``downside_probability_3m`` is at or below
    :data:`LOW_RISK_DOWNSIDE_THRESHOLD` (5%). For any higher downside the
    phrasing is rewritten to a quantified "exposure remains elevated at X%".
    """

    THRESHOLD = LOW_RISK_DOWNSIDE_THRESHOLD

    @staticmethod
    def is_low_risk_downside(value: Optional[float]) -> bool:
        if value is None:
            return False
        try:
            numeric = float(value)
        except (TypeError, ValueError):
            return False
        return numeric <= LOW_RISK_DOWNSIDE_THRESHOLD

    @staticmethod
    def forbid_containment_language(
        text: Optional[str],
        downside: Optional[float],
    ) -> str:
        normalized = str(text or "")
        if not normalized or LanguageSafety.is_low_risk_downside(downside):
            return normalized

        replacement = LanguageSafety._elevated_phrase(downside)
        cleaned = normalized
        for phrase in LOW_RISK_PHRASES:
            pattern = re.compile(re.escape(phrase), flags=re.IGNORECASE)
            cleaned = pattern.sub(replacement, cleaned)
        return cleaned

    @staticmethod
    def _elevated_phrase(downside: Optional[float]) -> str:
        if downside is None:
            return "exposure remains elevated"
        try:
            numeric = float(downside)
        except (TypeError, ValueError):
            return "exposure remains elevated"
        pct = numeric * 100.0 if numeric <= 1.0 else numeric
        return f"exposure remains elevated at {round(pct, 1)}%"


# ---------------------------------------------------------------------------
# Causal bridge
# ---------------------------------------------------------------------------


def causal_bridge_sentence(
    trigger: ScenarioTrigger,
    dominant_driver: Optional[str],
) -> Optional[str]:
    """Return the explicit bridge sentence linking the user's trigger to the
    deterministic dominant driver, or ``None`` if no bridge is needed.

    A bridge is needed when:

    * The trigger is a real business event (``trigger.is_specific``).
    * A dominant driver was identified.
    * The driver is not just another way to say the trigger.
    """

    driver = str(dominant_driver or "").strip()
    if not driver or not trigger.is_specific:
        return None
    if _normalize_phrase(driver) == _normalize_phrase(trigger.subject):
        return None
    # Strip leading articles from subject to avoid "The the …" double-article.
    subject = re.sub(r"^(?:the|a|an)\s+", "", trigger.subject, flags=re.IGNORECASE).strip()
    return (
        f"The {subject} shock creates downside through {driver}, "
        f"so {driver} becomes the main structural amplifier of loss."
    )


# ---------------------------------------------------------------------------
# State-specific narration helpers
# ---------------------------------------------------------------------------


def state_follow_ups(state: ResultState, trigger: ScenarioTrigger) -> List[str]:
    """Three pairwise-disjoint follow-up sets, one per result state.

    Queued → review setup, prepare comparison, wait for result.
    Completed → compare strategies, test another downside, prioritize.
    Failed → retry, inspect setup, review baseline.
    """

    if state == "queued":
        if trigger.label == "recovery plan":
            return [
                "Do you want to review the current recovery plan assumptions while the run completes?",
                "Should we prepare the recovery strategy comparison view for the completed result?",
                "Do you want to inspect the structural risks the recovery plan needs to reduce?",
            ]
        if trigger.label == "strategy validation":
            return [
                "Do you want to review the current scenario setup while the strategy test completes?",
                "Should we prepare the side-by-side strategy comparison for the completed result?",
                "Do you want to inspect the structural risks this recommendation is meant to reduce?",
            ]
        return [
            f"Do you want to review the current {trigger.module_phrase} setup while the run completes?",
            "Should we prepare the strategy comparison view for the completed result?",
            "Do you want to inspect the baseline structural risks behind this scenario while the model runs?",
        ]

    if state == "completed":
        if trigger.label == "recovery plan":
            return [
                "Would you like to compare the top recovery strategies side by side?",
                "Do you want to test the recommended recovery plan against another downside scenario?",
                "Should we prioritize revenue recovery or concentration reduction first?",
            ]
        return [
            "Would you like to compare the top strategies side by side?",
            "Do you want to test the recommendation against another downside scenario?",
            "Should we prioritize revenue recovery or risk reduction first?",
        ]

    # state == "failed"
    return [
        f"Do you want to retry the {trigger.label} simulation now?",
        "Should we inspect the simulation setup before rerunning?",
        "Do you want to review baseline business health before retrying?",
    ]


def queued_key_finding(trigger: ScenarioTrigger) -> str:
    """Single canonical queued ``key_finding`` / ``problem`` sentence."""

    if trigger.label == "recovery plan":
        return "The recovery plan simulation is queued."
    if trigger.label == "strategy validation":
        return f"The scenario simulation for {trigger.subject} is queued."
    if trigger.percentage_text and trigger.is_specific:
        return f"The {trigger.percentage_text} {trigger.label} simulation is queued."
    if trigger.is_specific:
        return f"The {trigger.label} simulation is queued."
    return "The requested deterministic simulation is queued."


def queued_cause(trigger: ScenarioTrigger) -> str:
    """Queued ``cause`` sentence — explains what is being tested."""

    if trigger.label == "recovery plan":
        return "The model is comparing recovery options against the current business structure."
    if trigger.label == "strategy validation":
        return (
            f"The model is testing whether {trigger.subject} still holds under "
            "the requested business stress."
        )
    if trigger.is_specific:
        descriptor = trigger.descriptor
        article = "an" if descriptor and descriptor[0].lower() in {"a", "e", "i", "o", "u"} else "a"
        anchor = f"{article} {descriptor} shock" if trigger.percentage_text else f"the requested {trigger.label} shock"
        return f"The model is testing how {anchor} propagates through the current business structure."
    return "The deterministic simulation is running before the final recommendation is issued."


def queued_strategic_insight(
    trigger: ScenarioTrigger,
    *,
    dominant_driver: Optional[str] = None,
) -> str:
    """Queued ``strategic_insight`` — defers the verdict to the completed run
    while still anchoring to the user trigger."""

    if trigger.label == "strategy validation":
        if dominant_driver:
            return (
                f"This queued run will show whether {trigger.subject} still improves resilience "
                f"if downside is amplified by {dominant_driver}."
            )
        return (
            f"This queued run will confirm whether {trigger.subject} remains the strongest "
            "deterministic option under the requested business stress."
        )
    if trigger.label == "recovery plan":
        if dominant_driver:
            return (
                f"This queued run will compare recovery options against the current business "
                f"structure and show whether {dominant_driver} is the main constraint on recovery."
            )
        return (
            "This queued run will compare recovery options against the current business "
            "structure before the final recommendation is issued."
        )
    if trigger.is_specific:
        if dominant_driver:
            return (
                f"This queued run will show whether {trigger.subject} stays a direct operating "
                f"problem or is amplified by {dominant_driver}."
            )
        return (
            f"This queued run will show how {trigger.subject} propagates through the current "
            "business structure before the final recommendation is issued."
        )
    return "The final recommendation will be grounded in the completed deterministic simulation result."


def queued_main_drivers(
    trigger: ScenarioTrigger,
    *,
    dominant_driver: Optional[str] = None,
    concentration_drivers: Optional[List[str]] = None,
) -> List[str]:
    """Queued ``main_drivers`` list.

    The first slot is always question-anchored — either the trigger pressure
    label or the structural driver if it explicitly relates to the trigger —
    so the queued message never reads like a generic baseline diagnosis.
    """

    drivers: List[str] = []
    pressure_label = _trigger_pressure_label(trigger)
    if pressure_label:
        drivers.append(pressure_label)
    if dominant_driver and dominant_driver not in drivers:
        drivers.append(dominant_driver)
    if concentration_drivers:
        for entry in concentration_drivers:
            cleaned = str(entry or "").strip()
            if cleaned and cleaned not in drivers:
                drivers.append(cleaned)
    return drivers


def completed_key_finding(
    trigger: ScenarioTrigger,
    *,
    downside_probability: Optional[float],
    strategy_name: Optional[str] = None,
) -> str:
    if trigger.label == "strategy validation" and strategy_name:
        return f"{strategy_name} has now been tested against the requested downside case."
    if trigger.label == "recovery plan" and strategy_name:
        return f"The best current recovery option is {strategy_name}."

    descriptor = trigger.descriptor
    if downside_probability is not None and not LanguageSafety.is_low_risk_downside(downside_probability):
        if trigger.is_specific:
            article = "An" if descriptor and descriptor[0].lower() in {"a", "e", "i", "o", "u"} else "A"
            return f"{article} {descriptor} shock creates material downside exposure."
        return "The completed deterministic run shows material downside exposure."
    if downside_probability is not None and LanguageSafety.is_low_risk_downside(downside_probability):
        if trigger.is_specific:
            head = descriptor[:1].upper() + descriptor[1:] if descriptor else descriptor
            return f"{head} produces a low-risk downside profile under the completed deterministic run."
        return "The completed deterministic run shows a low-risk downside profile."
    if strategy_name:
        return f"The best current strategy after the completed {trigger.label} run is {strategy_name}."
    return "The completed deterministic run now provides a ranked recommendation."


def failed_key_finding(trigger: ScenarioTrigger) -> str:
    if trigger.is_specific:
        return f"The {trigger.label} simulation did not complete."
    return "The requested simulation did not complete."


def failed_recommended_decision(trigger: ScenarioTrigger) -> str:
    if trigger.is_specific:
        return (
            f"Review the {trigger.label} simulation setup, then retry the run before locking in any mitigation."
        )
    return "Review the simulation setup, then retry the run before locking in any mitigation."


def failed_strategic_insight(trigger: ScenarioTrigger) -> str:
    return (
        "No deterministic result is available, so no recommendation has been issued. "
        "Treat any prior queued narrative as setup context only."
    )


# ---------------------------------------------------------------------------
# Driver / metric separation
# ---------------------------------------------------------------------------


METRIC_DRIVER_SUFFIXES = (" score", " index", " probability", " signal")
METRIC_DRIVER_BLOCKLIST = {
    "business health score",
    "composite intelligence score",
}


def is_metric_like_label(label: Any) -> bool:
    """True when ``label`` looks like a summary metric rather than a structural driver.

    Used to keep ``main_drivers`` clean of things like "Business Health Score"
    or "Revenue Fragility Index" that the deterministic engines sometimes emit.
    """

    normalized = str(label or "").strip().lower().replace("_", " ")
    if not normalized:
        return False
    if normalized in METRIC_DRIVER_BLOCKLIST:
        return True
    return any(normalized.endswith(suffix) for suffix in METRIC_DRIVER_SUFFIXES)


def filter_structural_drivers(labels: Optional[List[Any]]) -> List[str]:
    """Return only labels that look like genuine structural drivers."""

    if not labels:
        return []
    cleaned: List[str] = []
    seen: set[str] = set()
    for label in labels:
        text = str(label or "").strip()
        if not text or is_metric_like_label(text):
            continue
        key = text.lower()
        if key in seen:
            continue
        seen.add(key)
        cleaned.append(text)
    return cleaned


# ---------------------------------------------------------------------------
# Internals
# ---------------------------------------------------------------------------


def _normalize_phrase(text: str) -> str:
    return re.sub(r"\s+", " ", str(text or "").strip().lower())


def _trigger_pressure_label(trigger: ScenarioTrigger) -> str:
    if not trigger.is_specific:
        return "Scenario pressure under test"
    if trigger.label == "recovery plan":
        return "Recovery pathway under evaluation"
    if trigger.label == "strategy validation":
        return "Recommendation under validation"
    descriptor = trigger.descriptor.title()
    return f"{descriptor} pressure under test"


__all__ = [
    "ResultState",
    "ScenarioTrigger",
    "LanguageSafety",
    "LOW_RISK_DOWNSIDE_THRESHOLD",
    "LOW_RISK_PHRASES",
    "METRIC_DRIVER_BLOCKLIST",
    "METRIC_DRIVER_SUFFIXES",
    "resolve_result_state",
    "has_async_envelope",
    "causal_bridge_sentence",
    "state_follow_ups",
    "queued_key_finding",
    "queued_cause",
    "queued_strategic_insight",
    "queued_main_drivers",
    "completed_key_finding",
    "failed_key_finding",
    "failed_recommended_decision",
    "failed_strategic_insight",
    "is_metric_like_label",
    "filter_structural_drivers",
]
