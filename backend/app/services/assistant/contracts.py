from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional


@dataclass
class BusinessInterpretation:
    business_goal: str = "diagnosis"
    decision_type: str = "analysis"
    time_horizon: str = "medium_term"
    urgency: str = "medium"
    confidence: float = 0.0
    rationale: str = ""
    llm_used: bool = False


@dataclass
class IntentResult:
    name: str
    confidence: float
    entities: Dict[str, Any] = field(default_factory=dict)
    tool_plan: List[str] = field(default_factory=list)
    rationale: str = ""
    primary_intent: str = ""
    secondary_intents: List[str] = field(default_factory=list)
    business_goal: str = "diagnosis"
    decision_type: str = "analysis"
    time_horizon: str = "medium_term"
    urgency: str = "medium"
    llm_used: bool = False

    def __post_init__(self) -> None:
        if not self.primary_intent:
            self.primary_intent = self.name


@dataclass
class SafetyAssessment:
    blocked: bool
    risk_score: int
    reasons: List[str] = field(default_factory=list)
    normalized_message: str = ""


@dataclass
class ToolExecutionResult:
    tool: str
    status: str
    summary: str
    data: Optional[Dict[str, Any]] = None
    error: Optional[str] = None
    duration_ms: Optional[float] = None


@dataclass
class LLMGenerationResult:
    used: bool
    provider: str
    model: Optional[str]
    text: str
    error: Optional[str] = None


@dataclass
class PlanStep:
    tool: str
    async_allowed: bool = False
    rationale: str = ""


@dataclass
class ExecutionPlan:
    intent_name: str
    steps: List[PlanStep] = field(default_factory=list)
    rationale: str = ""
    requires_async: bool = False
    planning_mode: str = "deterministic"
