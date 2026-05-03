from app.services.intelligence.narrative_service import NarrativeService


def test_generate_handles_missing_downside_probability():
    payload = NarrativeService.generate(
        risk={
            "structural_risk_index": 40,
            "operational_risk_index": 30,
            "concentration_risk_index": 35,
            "growth_fragility_index": 20,
            "portfolio_risk_index": 42,
        },
        drift={"alert_flag": None},
        forecast={"downside_probability_3m": None},
        explain={"dominant_contributor": "growth"},
    )

    assert payload["stability_outlook"] == "Stable"
    assert "growth" in payload["executive_brief"]
