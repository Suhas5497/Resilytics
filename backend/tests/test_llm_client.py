from __future__ import annotations

from typing import Any

from app.services.assistant.llm_client import GeminiLLMClient


class FakeResponse:
    def __init__(self, text: str) -> None:
        self.text = text
        self.candidates = []


class FakeModels:
    """Captures calls to client.models.generate_content."""

    def __init__(self, response_text: str = "Direct Answer\nUse Shock Simulator next.") -> None:
        self.calls: list[dict[str, Any]] = []
        self._response_text = response_text

    def generate_content(self, *, model: str, contents: Any, config: Any = None, **kwargs: Any) -> FakeResponse:
        self.calls.append({"model": model, "contents": contents, "config": config})
        return FakeResponse(text=self._response_text)


class FakeClient:
    def __init__(self, models: FakeModels, **kwargs: Any) -> None:
        self.models = models


def _patch_genai(monkeypatch: Any, models: FakeModels) -> None:
    monkeypatch.setattr(
        "app.services.assistant.llm_client.genai.Client",
        lambda **kw: FakeClient(models=models),
    )


def test_gemini_llm_client_generates_response(monkeypatch: Any) -> None:
    monkeypatch.setenv("LLM_ENABLED", "true")
    monkeypatch.setenv("GEMINI_API_KEY", "test-key")
    monkeypatch.setenv("GEMINI_MODEL", "gemini-1.5-flash")
    monkeypatch.setenv("LLM_MAX_OUTPUT_TOKENS", "900")

    models = FakeModels("Direct Answer\nUse Shock Simulator next.")
    _patch_genai(monkeypatch, models)

    client = GeminiLLMClient()
    result = client.generate(
        message="What should I do next?",
        intent_name="decision_followup",
        response_style="balanced",
        tool_payload={"problem": "Revenue concentration", "impact": {"downside_probability_3m": 0.42}},
        history=[{"role": "user", "content": "Why is risk high?"}],
    )

    assert result.used is True
    assert result.provider == "gemini"
    assert result.model == "gemini-1.5-flash"
    assert "Direct Answer" in result.text
    assert len(models.calls) == 1
    call = models.calls[0]
    assert call["model"] == "gemini-1.5-flash"
    assert "premium SaaS-grade AI Business Copilot" in call["config"].system_instruction
    # History turn + current message
    assert call["contents"][-1]["role"] == "user"
    assert len(call["contents"]) == 2


def test_gemini_llm_client_tries_fallback_model_on_error(monkeypatch: Any) -> None:
    monkeypatch.setenv("LLM_ENABLED", "true")
    monkeypatch.setenv("GEMINI_API_KEY", "test-key")
    monkeypatch.setenv("GEMINI_MODEL", "gemini-1.5-flash")
    monkeypatch.setenv("GEMINI_FALLBACK_MODELS", "gemini-1.0-pro")

    seen_models: list[str] = []

    class ErrorThenSuccessModels:
        def generate_content(self, *, model: str, contents: Any, config: Any = None, **kwargs: Any) -> FakeResponse:
            seen_models.append(model)
            if model == "gemini-1.5-flash":
                raise RuntimeError("model not found")
            return FakeResponse(text="Fallback model answer.")

    monkeypatch.setattr(
        "app.services.assistant.llm_client.genai.Client",
        lambda **kw: FakeClient(models=ErrorThenSuccessModels()),
    )

    client = GeminiLLMClient()
    result = client.generate(
        message="Summarize business health.",
        intent_name="business_health_diagnosis",
        response_style="brief",
        tool_payload={"problem": "Score below target."},
        history=[],
    )

    assert result.used is True
    assert result.model == "gemini-1.0-pro"
    assert result.text == "Fallback model answer."
    assert seen_models == ["gemini-1.5-flash", "gemini-1.0-pro"]


def test_gemini_llm_client_expands_budget_for_artifact_and_comparison_prompts(monkeypatch: Any) -> None:
    monkeypatch.setenv("LLM_ENABLED", "true")
    monkeypatch.setenv("GEMINI_API_KEY", "test-key")
    monkeypatch.setenv("GEMINI_MODEL", "gemini-1.5-flash")
    monkeypatch.setenv("LLM_MAX_OUTPUT_TOKENS", "900")

    models = FakeModels("Artifact answer.")
    _patch_genai(monkeypatch, models)

    client = GeminiLLMClient()
    result = client.generate(
        message="Can you create a graph comparing the top strategies?",
        intent_name="strategy_recommendation",
        response_style="balanced",
        tool_payload={
            "llm_policy": {
                "prompt_mode": "premium_copilot_narration",
                "follow_up_mode": "compare_strategies",
                "artifact_requested": True,
                "result_state": "completed",
            }
        },
        history=[],
    )

    assert result.used is True
    assert len(models.calls) == 1
    assert models.calls[0]["config"].max_output_tokens == 720


def test_gemini_llm_client_includes_named_strategy_runtime_instructions(monkeypatch: Any) -> None:
    monkeypatch.setenv("LLM_ENABLED", "true")
    monkeypatch.setenv("GEMINI_API_KEY", "test-key")
    monkeypatch.setenv("GEMINI_MODEL", "gemini-1.5-flash")

    models = FakeModels("Strategy answer.")
    _patch_genai(monkeypatch, models)

    client = GeminiLLMClient()
    result = client.generate(
        message="How to solve Concentration Risk Reduction Program?",
        intent_name="strategy_recommendation",
        response_style="balanced",
        tool_payload={
            "llm_policy": {
                "prompt_mode": "premium_copilot_narration",
                "follow_up_mode": "explain_strategy_option",
                "result_state": "completed",
                "active_recommendation": "Concentration Risk Reduction Program",
                "focused_strategy": "Concentration Risk Reduction Program",
            },
        },
        history=[],
    )

    assert result.used is True
    system_instruction = models.calls[0]["config"].system_instruction
    assert "named strategy explanation" in system_instruction.lower()
    assert "Focused strategy: Concentration Risk Reduction Program." in system_instruction


def test_gemini_llm_client_converts_assistant_history_role_to_model(monkeypatch: Any) -> None:
    monkeypatch.setenv("LLM_ENABLED", "true")
    monkeypatch.setenv("GEMINI_API_KEY", "test-key")
    monkeypatch.setenv("GEMINI_MODEL", "gemini-1.5-flash")

    models = FakeModels("Answer.")
    _patch_genai(monkeypatch, models)

    client = GeminiLLMClient()
    client.generate(
        message="What next?",
        intent_name="decision_followup",
        response_style="brief",
        tool_payload={},
        history=[
            {"role": "user", "content": "What is the risk?"},
            {"role": "assistant", "content": "SKU concentration is the main driver."},
        ],
    )

    contents = models.calls[0]["contents"]
    assert contents[0]["role"] == "user"
    assert contents[1]["role"] == "model"   # "assistant" must be converted to "model"
    assert contents[2]["role"] == "user"
