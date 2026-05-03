from app.services.assistant.assistant_visualization import AssistantVisualizationBuilder
from app.services.assistant.contracts import IntentResult, ToolExecutionResult


def test_build_heatmap_visualization_from_monthly_trend():
    builder = AssistantVisualizationBuilder()
    intent = IntentResult(
        name="visualization",
        confidence=0.9,
        entities={"chart_type": "heatmap"},
        tool_plan=["monthly_trend"],
        rationale="test",
    )
    tool_results = [
        ToolExecutionResult(
            tool="monthly_trend",
            status="ok",
            summary="ok",
            data={
                "recent_points": [
                    {"year": 2025, "month": 10, "revenue": 1000, "orders": 100, "growth_rate": 4.0},
                    {"year": 2025, "month": 11, "revenue": 1100, "orders": 105, "growth_rate": 6.0},
                    {"year": 2025, "month": 12, "revenue": 1200, "orders": 109, "growth_rate": 7.0},
                ]
            },
        )
    ]

    payload = builder.build(
        message="create heatmap graph for monthly trend",
        intent=intent,
        tool_results=tool_results,
    )

    assert len(payload) == 1
    assert payload[0]["chart_type"] == "heatmap"
    assert payload[0]["title"]
    assert payload[0]["cells"]


def test_build_pie_visualization_from_product_data():
    builder = AssistantVisualizationBuilder()
    intent = IntentResult(
        name="visualization",
        confidence=0.9,
        entities={"chart_type": "pie"},
        tool_plan=["top_products"],
        rationale="test",
    )
    tool_results = [
        ToolExecutionResult(
            tool="top_products",
            status="ok",
            summary="ok",
            data={
                "top_products": [
                    {"product": "A", "revenue_share_percent": 44.0, "revenue": 4400},
                    {"product": "B", "revenue_share_percent": 32.0, "revenue": 3200},
                    {"product": "C", "revenue_share_percent": 24.0, "revenue": 2400},
                ]
            },
        )
    ]

    payload = builder.build(
        message="show pie chart for top products",
        intent=intent,
        tool_results=tool_results,
    )

    assert len(payload) == 1
    assert payload[0]["chart_type"] == "pie"
    assert len(payload[0]["data"]) == 3
