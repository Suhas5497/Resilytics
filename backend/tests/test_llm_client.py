from __future__ import annotations

from typing import Any

from app.services.assistant.llm_client import OpenAILLMClient


class FakeResponse:
    def __init__(self, *, status_code: int, body: dict[str, Any]):
        self.status_code = status_code
        self._body = body
        self.text = str(body)

    def json(self) -> dict[str, Any]:
        return self._body


def test_openai_llm_client_uses_responses_api_first(monkeypatch):
    monkeypatch.setenv("LLM_ENABLED", "true")
    monkeypatch.setenv("OPENAI_API_KEY", "test-key")
    monkeypatch.setenv("OPENAI_MODEL", "gpt-5.4-mini")
    monkeypatch.setenv("OPENAI_REASONING_EFFORT", "low")
    monkeypatch.setenv("OPENAI_TEXT_VERBOSITY", "low")
    monkeypatch.setenv("OPENAI_MAX_OUTPUT_TOKENS", "900")

    calls: list[tuple[str, dict[str, Any]]] = []

    def fake_post(url: str, *, headers: dict[str, str], json: dict[str, Any], timeout: int):  # noqa: ANN001
        _ = headers, timeout
        calls.append((url, json))
        return FakeResponse(
            status_code=200,
            body={
                "output": [
                    {
                        "type": "message",
                        "content": [
                            {
                                "type": "output_text",
                                "text": "Direct Answer\nUse Shock Simulator next.",
                            }
                        ],
                    }
                ]
            },
        )

    monkeypatch.setattr("app.services.assistant.llm_client.requests.post", fake_post)

    client = OpenAILLMClient()
    result = client.generate(
        message="What should I do next?",
        intent_name="decision_followup",
        response_style="balanced",
        tool_payload={"problem": "Revenue concentration", "impact": {"downside_probability_3m": 0.42}},
        history=[{"role": "user", "content": "Why is risk high?"}],
    )

    assert result.used is True
    assert result.model == "gpt-5.4-mini"
    assert "Direct Answer" in result.text
    assert len(calls) == 1
    assert calls[0][0].endswith("/responses")
    assert calls[0][1]["reasoning"] == {"effort": "low"}
    assert calls[0][1]["text"] == {"verbosity": "low"}
    assert calls[0][1]["max_output_tokens"] == 420
    assert "premium SaaS-grade AI Business Copilot" in calls[0][1]["instructions"]


def test_openai_llm_client_falls_back_to_chat_completions(monkeypatch):
    monkeypatch.setenv("LLM_ENABLED", "true")
    monkeypatch.setenv("OPENAI_API_KEY", "test-key")
    monkeypatch.setenv("OPENAI_MODEL", "gpt-5.4-mini")

    calls: list[str] = []

    def fake_post(url: str, *, headers: dict[str, str], json: dict[str, Any], timeout: int):  # noqa: ANN001
        _ = headers, json, timeout
        calls.append(url)
        if url.endswith("/responses"):
            return FakeResponse(
                status_code=400,
                body={
                    "error": {
                        "code": "invalid_request_error",
                        "message": "Unsupported parameter: instructions",
                    }
                },
            )
        return FakeResponse(
            status_code=200,
            body={
                "choices": [
                    {
                        "message": {
                            "content": "Direct Answer\nReduce SKU dependency and monitor downside probability."
                        }
                    }
                ]
            },
        )

    monkeypatch.setattr("app.services.assistant.llm_client.requests.post", fake_post)

    client = OpenAILLMClient()
    result = client.generate(
        message="What should I do next?",
        intent_name="decision_followup",
        response_style="balanced",
        tool_payload={"problem": "Revenue concentration"},
        history=[],
    )

    assert result.used is True
    assert result.model == "gpt-5.4-mini"
    assert "Reduce SKU dependency" in result.text
    assert calls == [
        "https://api.openai.com/v1/responses",
        "https://api.openai.com/v1/chat/completions",
    ]


def test_openai_llm_client_tries_fallback_model_on_model_not_found(monkeypatch):
    monkeypatch.setenv("LLM_ENABLED", "true")
    monkeypatch.setenv("OPENAI_API_KEY", "test-key")
    monkeypatch.setenv("OPENAI_MODEL", "gpt-5.4-mini")
    monkeypatch.setenv("OPENAI_FALLBACK_MODELS", "gpt-4.1-mini")

    seen_models: list[str] = []

    def fake_post(url: str, *, headers: dict[str, str], json: dict[str, Any], timeout: int):  # noqa: ANN001
        _ = headers, timeout
        seen_models.append(str(json.get("model")))
        if json.get("model") == "gpt-5.4-mini":
            return FakeResponse(
                status_code=404,
                body={
                    "error": {
                        "code": "model_not_found",
                        "message": "The model does not exist.",
                    }
                },
            )
        assert url.endswith("/responses")
        return FakeResponse(
            status_code=200,
            body={"output_text": "Fallback model answer."},
        )

    monkeypatch.setattr("app.services.assistant.llm_client.requests.post", fake_post)

    client = OpenAILLMClient()
    result = client.generate(
        message="Summarize business health.",
        intent_name="business_health_diagnosis",
        response_style="brief",
        tool_payload={"problem": "Composite intelligence score is below target."},
        history=[],
    )

    assert result.used is True
    assert result.model == "gpt-4.1-mini"
    assert result.text == "Fallback model answer."
    assert seen_models == ["gpt-5.4-mini", "gpt-4.1-mini"]


def test_openai_llm_client_expands_budget_for_artifact_and_comparison_prompts(monkeypatch):
    monkeypatch.setenv("LLM_ENABLED", "true")
    monkeypatch.setenv("OPENAI_API_KEY", "test-key")
    monkeypatch.setenv("OPENAI_MODEL", "gpt-5.4-mini")
    monkeypatch.setenv("OPENAI_MAX_OUTPUT_TOKENS", "900")

    seen_payloads: list[dict[str, Any]] = []

    def fake_post(url: str, *, headers: dict[str, str], json: dict[str, Any], timeout: int):  # noqa: ANN001
        _ = headers, timeout
        seen_payloads.append(json)
        return FakeResponse(status_code=200, body={"output_text": "Artifact answer."})

    monkeypatch.setattr("app.services.assistant.llm_client.requests.post", fake_post)

    client = OpenAILLMClient()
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
    assert seen_payloads[0]["max_output_tokens"] == 720
    assert "artifact" in seen_payloads[0]["instructions"].lower()


def test_openai_llm_client_includes_named_strategy_runtime_instructions(monkeypatch):
    monkeypatch.setenv("LLM_ENABLED", "true")
    monkeypatch.setenv("OPENAI_API_KEY", "test-key")
    monkeypatch.setenv("OPENAI_MODEL", "gpt-5.4-mini")

    seen_payloads: list[dict[str, Any]] = []

    def fake_post(url: str, *, headers: dict[str, str], json: dict[str, Any], timeout: int):  # noqa: ANN001
        _ = url, headers, timeout
        seen_payloads.append(json)
        return FakeResponse(status_code=200, body={"output_text": "Strategy answer."})

    monkeypatch.setattr("app.services.assistant.llm_client.requests.post", fake_post)

    client = OpenAILLMClient()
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
            "focused_strategy_context": {
                "strategy_name": "Concentration Risk Reduction Program",
                "primary_actions": ["Shift demand toward secondary SKUs."],
            },
        },
        history=[],
    )

    assert result.used is True
    assert seen_payloads[0]["max_output_tokens"] == 520
    assert "named strategy explanation" in seen_payloads[0]["instructions"].lower()
    assert "Focused strategy: Concentration Risk Reduction Program." in seen_payloads[0]["instructions"]
