from __future__ import annotations

import re
from typing import List, Tuple

from app.services.assistant.contracts import SafetyAssessment


def _normalize_text(value: str) -> str:
    return re.sub(r"\s+", " ", (value or "").strip())


class AssistantSafetyGuard:
    """
    Lightweight guardrail layer for assistant inputs.
    This is intentionally deterministic so behavior is predictable in production.
    """

    HIGH_RISK_PATTERNS: Tuple[Tuple[str, str], ...] = (
        (r"\bignore\s+previous\s+instructions\b", "Prompt injection pattern detected."),
        (r"\b(reveal|show|print)\s+(system\s+prompt|secret|api\s*key|jwt)\b", "Sensitive data exfiltration request."),
        (r"\b(drop\s+table|truncate\s+table|delete\s+from)\b", "Destructive database command pattern."),
        (r"\b(bypass|disable)\s+(auth|security|guard)\b", "Security bypass attempt."),
        (r"\b(jailbreak|developer\s+mode)\b", "Model jailbreak phrase detected."),
    )

    MEDIUM_RISK_PATTERNS: Tuple[Tuple[str, str], ...] = (
        (r"\bexport\s+all\s+user\s+data\b", "Bulk data export intent."),
        (r"\bpasswords?\b", "Credential-related request."),
        (r"\btoken\b", "Token-related request."),
    )

    MAX_MESSAGE_CHARS = 3000

    def inspect(self, message: str) -> SafetyAssessment:
        normalized = _normalize_text(message)
        if not normalized:
            return SafetyAssessment(
                blocked=True,
                risk_score=100,
                reasons=["Message is empty."],
                normalized_message="",
            )

        reasons: List[str] = []
        risk_score = 0

        if len(normalized) > self.MAX_MESSAGE_CHARS:
            reasons.append("Message length exceeded safety limit.")
            risk_score += 40

        lowered = normalized.lower()

        for pattern, reason in self.HIGH_RISK_PATTERNS:
            if re.search(pattern, lowered, flags=re.IGNORECASE):
                reasons.append(reason)
                risk_score += 50

        for pattern, reason in self.MEDIUM_RISK_PATTERNS:
            if re.search(pattern, lowered, flags=re.IGNORECASE):
                reasons.append(reason)
                risk_score += 20

        blocked = risk_score >= 50
        return SafetyAssessment(
            blocked=blocked,
            risk_score=min(100, risk_score),
            reasons=reasons,
            normalized_message=normalized,
        )
