from __future__ import annotations

import json
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
CASES_PATH = ROOT / "scripts" / "resilytics_copilot_eval_cases.json"
CONTRACT_MAP_PATH = ROOT / "scripts" / "resilytics_copilot_contract_map.json"


def _load_json(path: Path) -> dict:
    return json.loads(path.read_text(encoding="utf-8"))


def test_resilytics_eval_pack_has_20_critical_cases():
    payload = _load_json(CASES_PATH)
    cases = payload["cases"]

    assert payload["suite_name"] == "resilytics_premium_copilot_live_eval"
    assert payload["release_gate"]["critical_case_count"] == 20
    assert len(cases) == 20

    ids = {case["id"] for case in cases}
    required_ids = {
        "revenue_resilience_now",
        "execute_concentration_program",
        "trust_forecast_to_act",
        "ceo_one_paragraph",
        "revenue_drop_15_async",
    }
    assert required_ids.issubset(ids)


def test_resilytics_eval_pack_covers_p0_question_families():
    payload = _load_json(CASES_PATH)
    cases = payload["cases"]

    p0_cases = [case for case in cases if case.get("priority") == "P0"]
    contracts = {case["contract"] for case in p0_cases}
    intent_families = {case["intent_family"] for case in p0_cases}

    assert len(p0_cases) >= 10
    assert {
        "risk_diagnosis",
        "single_decision",
        "named_strategy_execution",
        "forecast_outlook",
        "forecast_trust",
        "executive_ceo_brief",
        "async_scenario",
    }.issubset(contracts)
    assert {"diagnosis", "decision", "strategy_execution", "forecast", "executive_summary", "scenario"}.issubset(intent_families)


def test_resilytics_eval_pack_cases_have_required_metadata():
    payload = _load_json(CASES_PATH)

    for case in payload["cases"]:
        assert case["id"]
        assert case["thread"]
        assert case["priority"] in {"P0", "P1"}
        assert case["contract"]
        assert case["intent_family"]
        assert case["why_this_case_matters"]
        assert case["question"]
        assert isinstance(case.get("checks") or case.get("async"), dict)


def test_resilytics_contract_map_matches_benchmark_cases():
    cases_payload = _load_json(CASES_PATH)
    contract_payload = _load_json(CONTRACT_MAP_PATH)

    case_ids = {case["id"] for case in cases_payload["cases"]}
    case_contracts = {case["contract"] for case in cases_payload["cases"]}
    contracts = contract_payload["contracts"]

    assert contract_payload["suite_name"] == "resilytics_premium_copilot_contract_map"
    assert len(contracts) >= 9

    contract_ids = {contract["id"] for contract in contracts}
    assert case_contracts.issubset(contract_ids)

    referenced_case_ids = {
        case_id
        for contract in contracts
        for case_id in contract.get("benchmark_case_ids", [])
    }
    assert case_ids.issubset(referenced_case_ids)


def test_resilytics_contract_map_has_fix_order_for_premium_gate():
    payload = _load_json(CONTRACT_MAP_PATH)
    fix_order = payload["fix_order"]

    assert [phase["phase"] for phase in fix_order] == [1, 2, 3, 4]
    assert fix_order[0]["name"] == "Intent Control"
    assert fix_order[1]["name"] == "Contract Discipline"
    assert fix_order[2]["name"] == "Evidence Alignment"
    assert fix_order[3]["name"] == "Executive Polish"


def test_resilytics_eval_pack_includes_async_chart_and_report_checks():
    payload = _load_json(CASES_PATH)
    cases = payload["cases"]

    assert any(isinstance(case.get("async"), dict) for case in cases)
    assert any("chart" in str(case.get("question", "")).lower() or "graph" in str(case.get("question", "")).lower() for case in cases)
    assert any("report" in str(case.get("question", "")).lower() for case in cases)
