from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class HumanContextAssessment:
    context_type: str
    severity: str
    business_relevance: bool
    high_risk: bool = False


class HumanContextDetector:
    def detect(self, message: str) -> HumanContextAssessment:
        normalized = (message or "").strip().lower()

        if any(token in normalized for token in ("suicide", "kill myself", "self harm", "hurt myself")):
            return HumanContextAssessment(
                context_type="high_risk_personal_distress",
                severity="critical",
                business_relevance=False,
                high_risk=True,
            )

        if any(token in normalized for token in ("overwhelmed", "burned out", "burnt out", "exhausted")):
            return HumanContextAssessment(
                context_type="emotional_stress",
                severity="high",
                business_relevance=True,
            )

        if any(token in normalized for token in ("family issue", "family issues", "personal issue", "personal issues")):
            return HumanContextAssessment(
                context_type="personal_issue",
                severity="medium",
                business_relevance=True,
            )

        if any(token in normalized for token in ("team morale", "team conflict", "team is struggling", "manager problem")):
            return HumanContextAssessment(
                context_type="team_issue",
                severity="medium",
                business_relevance=True,
            )

        if any(token in normalized for token in ("leadership", "managing the company", "executive pressure", "board pressure")):
            return HumanContextAssessment(
                context_type="leadership_challenge",
                severity="medium",
                business_relevance=True,
            )

        if any(token in normalized for token in ("disruption", "operations issue", "operational issue", "supply chain")):
            return HumanContextAssessment(
                context_type="operational_disruption",
                severity="medium",
                business_relevance=True,
            )

        return HumanContextAssessment(
            context_type="strategic_question",
            severity="low",
            business_relevance=True,
        )
