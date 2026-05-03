from app.services.streaming.event_contracts import build_envelope, parse_envelope


def test_build_and_parse_stream_envelope():
    envelope = build_envelope(
        event_type="intelligence.recompute.requested",
        company_id=42,
        payload={"reason": "unit_test"},
        source_service="pytest",
        max_retries=5,
    )

    parsed = parse_envelope(envelope)
    assert parsed.company_id == 42
    assert parsed.event_type == "intelligence.recompute.requested"
    assert parsed.payload["reason"] == "unit_test"
    assert parsed.metadata.max_retries == 5
