from app.services.assistant.assistant_nlp import AssistantNLPRouter


def test_forecast_intent_and_entities():
    router = AssistantNLPRouter()
    result = router.classify("Can you forecast the next 120 days with 900 simulations?")

    assert result.name == "forecast"
    assert result.entities["horizon_days"] == 120
    assert result.entities["simulations"] == 900
    assert "forecast_3m" in result.tool_plan


def test_risk_intent_detection():
    router = AssistantNLPRouter()
    result = router.classify("Why is portfolio risk high with concentration exposure?")

    assert result.name == "risk_analysis"
    assert "risk_hierarchical" in result.tool_plan


def test_default_intent_for_generic_message():
    router = AssistantNLPRouter()
    result = router.classify("hello assistant")

    assert result.name == "overview"


def test_write_action_extraction_for_pipeline():
    router = AssistantNLPRouter()
    result = router.classify("Please run full pipeline with dataset sales_batches")

    actions = result.entities.get("requested_actions") or []
    assert len(actions) == 1
    assert actions[0]["action"] == "warehouse_pipeline"


def test_knowledge_intent_detection():
    router = AssistantNLPRouter()
    result = router.classify("Explain architecture and documentation for this system")

    assert result.name == "knowledge"


def test_visualization_intent_detection():
    router = AssistantNLPRouter()
    result = router.classify("Create a heatmap graph for last 6 months")

    assert result.name == "visualization"
    assert result.entities["chart_type"] == "heatmap"
    assert "monthly_trend" in result.tool_plan
