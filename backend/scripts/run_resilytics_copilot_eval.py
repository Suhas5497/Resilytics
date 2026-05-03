#!/usr/bin/env python3
from __future__ import annotations

import argparse
import json
import os
import re
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path
from typing import Any, Dict, List, Tuple


ROOT = Path(__file__).resolve().parents[1]
DEFAULT_CASES_PATH = ROOT / "scripts" / "resilytics_copilot_eval_cases.json"
DEFAULT_BASE_URL = "http://localhost:8001"


def _request_json(
    *,
    method: str,
    url: str,
    timeout: int,
    headers: Dict[str, str] | None = None,
    payload: Dict[str, Any] | None = None,
) -> Dict[str, Any]:
    data = None
    req_headers = dict(headers or {})
    if payload is not None:
        data = json.dumps(payload).encode("utf-8")
        req_headers.setdefault("Content-Type", "application/json")
    request = urllib.request.Request(url=url, data=data, method=method.upper(), headers=req_headers)
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:
            raw = response.read().decode("utf-8")
            return json.loads(raw) if raw.strip() else {}
    except urllib.error.HTTPError as exc:
        raw = exc.read().decode("utf-8", errors="replace")
        try:
            detail = json.loads(raw) if raw.strip() else {}
        except json.JSONDecodeError:
            detail = {"raw": raw}
        raise RuntimeError(f"HTTP {exc.code} from {url}: {detail}") from exc


def _flatten_text(value: Any) -> str:
    if value is None:
        return ""
    if isinstance(value, str):
        return value
    if isinstance(value, (int, float, bool)):
        return str(value)
    if isinstance(value, list):
        return " ".join(_flatten_text(item) for item in value)
    if isinstance(value, dict):
        return " ".join(f"{key} {_flatten_text(item)}" for key, item in value.items())
    return str(value)


def _get_path(payload: Dict[str, Any], path: str) -> Any:
    current: Any = payload
    for token in path.split("."):
        if isinstance(current, dict):
            current = current.get(token)
            continue
        if isinstance(current, list) and token.isdigit():
            index = int(token)
            if 0 <= index < len(current):
                current = current[index]
                continue
        return None
    return current


def _normalize_for_match(value: str) -> str:
    return re.sub(r"\s+", " ", value).strip().lower()


def _count_month_labels(text: str) -> int:
    return len(set(re.findall(r"\b20\d{2}-\d{2}\b", text)))


def _evaluate_checks(payload: Dict[str, Any], checks: Dict[str, Any]) -> List[str]:
    failures: List[str] = []
    normalized_text = _normalize_for_match(_flatten_text(payload))

    for field in checks.get("required_fields", []):
        value = _get_path(payload, field)
        if value in (None, "", [], {}):
            failures.append(f"missing required field `{field}`")

    for field, expected in (checks.get("field_equals") or {}).items():
        actual = _get_path(payload, field)
        if _normalize_for_match(_flatten_text(actual)) != _normalize_for_match(str(expected)):
            failures.append(f"field `{field}` expected `{expected}` but got `{actual}`")

    for phrase in checks.get("required_anywhere", []):
        if _normalize_for_match(str(phrase)) not in normalized_text:
            failures.append(f"missing required phrase `{phrase}`")

    for phrase in checks.get("forbidden_anywhere", []):
        if _normalize_for_match(str(phrase)) in normalized_text:
            failures.append(f"found forbidden phrase `{phrase}`")

    for field, phrases in (checks.get("field_contains") or {}).items():
        field_text = _normalize_for_match(_flatten_text(_get_path(payload, field)))
        for phrase in phrases:
            if _normalize_for_match(str(phrase)) not in field_text:
                failures.append(f"field `{field}` missing phrase `{phrase}`")

    for field, phrases in (checks.get("field_forbidden") or {}).items():
        field_text = _normalize_for_match(_flatten_text(_get_path(payload, field)))
        for phrase in phrases:
            if _normalize_for_match(str(phrase)) in field_text:
                failures.append(f"field `{field}` contains forbidden phrase `{phrase}`")

    month_label_min = checks.get("month_label_min")
    if isinstance(month_label_min, int) and _count_month_labels(_flatten_text(payload)) < month_label_min:
        failures.append(f"expected at least {month_label_min} month labels")

    return failures


def _auth_headers(
    base_url: str,
    *,
    timeout: int,
    token: str | None,
    email: str | None,
    password: str | None,
    demo_login: bool,
) -> Dict[str, str]:
    if token:
        return {"Authorization": f"Bearer {token}"}

    if demo_login:
        payload = _request_json(
            method="POST",
            url=f"{base_url}/api/v1/auth/demo-login",
            timeout=timeout,
        )
        access_token = str(payload.get("access_token") or "").strip()
        if not access_token:
            raise RuntimeError("Demo login did not return an access token.")
        return {"Authorization": f"Bearer {access_token}"}

    if email and password:
        payload = _request_json(
            method="POST",
            url=f"{base_url}/api/v1/auth/login-json",
            timeout=timeout,
            payload={"email": email, "password": password},
        )
        access_token = str(payload.get("access_token") or "").strip()
        if not access_token:
            raise RuntimeError("Login did not return an access token.")
        return {"Authorization": f"Bearer {access_token}"}

    raise RuntimeError("Provide --token, --demo-login, or both --email and --password.")


def _summary_for_history(response: Dict[str, Any]) -> str:
    for key in ("narrative", "key_finding", "recommended_decision", "problem"):
        value = str(response.get(key) or "").strip()
        if value:
            return value
    return json.dumps(response, ensure_ascii=True)[:1000]


def _normalize_percent(value: Any) -> float | None:
    try:
        numeric = float(value)
    except (TypeError, ValueError):
        return None
    return numeric * 100.0 if -1.0 <= numeric <= 1.0 else numeric


def _format_percent(value: float | None, digits: int = 1) -> str | None:
    if value is None:
        return None
    return f"{value:.{digits}f}%"


def _format_bps(value: float | None) -> str | None:
    if value is None:
        return None
    return f"{int(round(value))} BPS"


def _first_strategy_name(result: Dict[str, Any]) -> str:
    ranked = result.get("ranked_strategies") if isinstance(result.get("ranked_strategies"), list) else []
    if ranked:
        first = ranked[0] if isinstance(ranked[0], dict) else {}
        name = str(first.get("strategy_name") or "").strip()
        if name:
            return name
    options = result.get("options") if isinstance(result.get("options"), list) else []
    if options:
        first = options[0] if isinstance(options[0], dict) else {}
        name = str(first.get("option_name") or first.get("decision") or "").strip()
        if name:
            return name
    return str(result.get("recommended_decision") or "").strip()


def _dominant_driver_from_response(response: Dict[str, Any]) -> str:
    assumptions = response.get("assumptions") if isinstance(response.get("assumptions"), dict) else {}
    active_driver = str((assumptions or {}).get("active_driver") or "").strip()
    if active_driver:
        return active_driver
    main_drivers = response.get("main_drivers")
    if isinstance(main_drivers, list):
        for item in main_drivers:
            label = str(item or "").strip()
            if label:
                return label
    return ""


def _scenario_subject(question: str) -> str:
    lowered = question.strip().lower()
    if "customer churn" in lowered:
        return "customer churn"
    if "revenue drops" in lowered or "revenue drop" in lowered or "revenue declines" in lowered or "revenue decline" in lowered:
        return "revenue decline"
    if "cost" in lowered:
        return "cost pressure"
    return "the tested scenario"


def _build_async_followup_assumptions(queued_response: Dict[str, Any], completed_result: Dict[str, Any]) -> Dict[str, Any]:
    assumptions = dict(queued_response.get("assumptions") or {})
    recommendation = _first_strategy_name(completed_result)
    dominant_driver = _dominant_driver_from_response(queued_response)
    question = str(queued_response.get("question") or completed_result.get("question") or "").strip()
    subject = _scenario_subject(question)

    downside = None
    revenue_recovery = None
    margin_recovery = None
    expected_outcome: Dict[str, Any] = {}

    ranked = completed_result.get("ranked_strategies") if isinstance(completed_result.get("ranked_strategies"), list) else []
    leading_ranked = ranked[0] if ranked and isinstance(ranked[0], dict) else {}
    options = completed_result.get("options") if isinstance(completed_result.get("options"), list) else []
    leading_option = options[0] if options and isinstance(options[0], dict) else {}

    if leading_ranked:
        risk_profile = leading_ranked.get("risk_profile") if isinstance(leading_ranked.get("risk_profile"), dict) else {}
        downside = _normalize_percent(risk_profile.get("downside_probability"))
        if downside is None:
            distribution = completed_result.get("revenue_distribution")
            if isinstance(distribution, dict):
                downside = _normalize_percent(distribution.get("downside_probability"))
        revenue_recovery = _normalize_percent(leading_ranked.get("expected_revenue_recovery_pct"))
        if leading_ranked.get("expected_margin_recovery_bps") is not None:
            margin_recovery = float(leading_ranked.get("expected_margin_recovery_bps"))
        expected_outcome = {
            "probability_of_success": _normalize_percent(leading_ranked.get("probability_of_success")),
            "expected_revenue_recovery_pct": revenue_recovery,
            "expected_margin_recovery_bps": margin_recovery,
            "risk_reduction_score": leading_ranked.get("risk_reduction_score"),
        }
    elif leading_option:
        risk_delta = leading_option.get("risk_delta") if isinstance(leading_option.get("risk_delta"), dict) else {}
        downside = _normalize_percent(risk_delta.get("downside_probability"))
        revenue_recovery = _normalize_percent(leading_option.get("projected_revenue_delta_pct"))
        if leading_option.get("projected_margin_delta_bps") is not None:
            margin_recovery = float(leading_option.get("projected_margin_delta_bps"))
        expected_outcome = {
            "projected_revenue_delta_pct": revenue_recovery,
            "projected_margin_delta_bps": margin_recovery,
            "confidence": _normalize_percent(leading_option.get("confidence")),
            "strategy_score": leading_option.get("strategy_score"),
        }

    impact_parts: List[str] = []
    if downside is not None:
        impact_parts.append(f"{subject.capitalize()} leaves downside elevated at {_format_percent(downside, 1)}.")
    if recommendation and revenue_recovery is not None:
        impact_parts.append(f"{recommendation} is projected to recover about {_format_percent(revenue_recovery, 2)} of revenue.")
    if margin_recovery is not None:
        impact_parts.append(f"Margin recovery is about {_format_bps(margin_recovery)}.")
    if dominant_driver:
        impact_parts.append(f"{dominant_driver} is still amplifying the downside.")

    cause = (
        f"{subject} is being amplified by {dominant_driver}, so the risk does not stay isolated to the original trigger."
        if dominant_driver
        else f"The completed scenario shows how {subject} propagates through the current business structure."
    )
    if recommendation and dominant_driver:
        strategic_insight = (
            f"Even though the trigger is {subject}, the deterministic model shows that {dominant_driver} is the main structural amplifier of downside, so {recommendation} is the strongest mitigation."
        )
    elif recommendation:
        strategic_insight = f"{recommendation} is the strongest mitigation in the completed scenario."
    else:
        strategic_insight = "The completed scenario now supports a deterministic mitigation decision."
    if question and "10%" in question and subject != "the tested scenario":
        key_finding = f"A 10% {subject} shock creates material downside exposure."
    elif downside is not None and downside >= 5.0:
        key_finding = "The completed scenario now shows material downside exposure."
    else:
        key_finding = "The completed scenario now provides a deterministic mitigation recommendation."

    snapshot = {
        "question": question or None,
        "intent_name": "shock_simulation" if "ranked_strategies" in completed_result else "scenario_simulation",
        "key_finding": key_finding,
        "main_drivers": [driver for driver in [dominant_driver] if driver],
        "potential_impact": " ".join(impact_parts).strip() or None,
        "strategic_insight": strategic_insight,
        "decision_priority": "High - completed scenario follow-up should stay on the active mitigation decision.",
        "confidence_level": "high",
        "confidence_interpretation": "Completed scenario result is being reused as the active decision context for follow-up testing.",
        "recommended_next_step": {
            "label": "Compare mitigation options",
            "reason": f"Compare {recommendation} against the next-best deterministic options before committing execution.",
        }
        if recommendation
        else None,
        "cause": cause,
        "recommended_decision": recommendation or None,
        "expected_outcome": {key: value for key, value in expected_outcome.items() if value not in (None, "", [], {})} or None,
        "supporting_metrics": dict(queued_response.get("supporting_metrics") or {}) if isinstance(queued_response.get("supporting_metrics"), dict) else None,
        "impact": {"downside_probability": downside} if downside is not None else None,
    }
    assumptions["active_result_snapshot"] = snapshot
    if recommendation:
        assumptions["active_recommendation"] = recommendation
    if dominant_driver:
        assumptions["active_driver"] = dominant_driver
    assumptions["active_intent"] = snapshot["intent_name"]
    return assumptions


def _poll_async_result(
    base_url: str,
    headers: Dict[str, str],
    queued_response: Dict[str, Any],
    timeout_seconds: int,
    interval_seconds: int,
    request_timeout: int,
) -> Tuple[Dict[str, Any], Dict[str, Any]]:
    polling_url = str(queued_response.get("polling_url") or "").strip()
    if not polling_url:
        outcome = queued_response.get("expected_outcome") if isinstance(queued_response.get("expected_outcome"), dict) else {}
        polling_url = str(outcome.get("result_url") or "").strip()
    if not polling_url:
        raise RuntimeError("Queued response did not include a polling URL.")

    if polling_url.startswith("/"):
        polling_url = f"{base_url}{polling_url}"

    deadline = time.time() + timeout_seconds
    last_payload: Dict[str, Any] = {}
    while time.time() < deadline:
        last_payload = _request_json(
            method="GET",
            url=polling_url,
            timeout=request_timeout,
            headers=headers,
        )
        status = str(last_payload.get("status") or "").strip().lower()
        if status == "completed":
            result = last_payload.get("result")
            return (result if isinstance(result, dict) else {}, last_payload)
        if status == "failed":
            raise RuntimeError(f"Async evaluation case failed: {last_payload.get('error_message') or 'unknown job failure'}")
        time.sleep(max(1, interval_seconds))
    raise RuntimeError(f"Timed out waiting for async result. Last payload: {last_payload}")


def _run_case(
    *,
    case: Dict[str, Any],
    base_url: str,
    headers: Dict[str, str],
    timeout: int,
    thread_state: Dict[str, Any],
) -> Dict[str, Any]:
    question = str(case.get("question") or "").strip()
    payload = {
        "question": question,
        "assumptions": dict(thread_state.get("assumptions") or {}),
        "history": list(thread_state.get("history") or []),
        "conversation_id": thread_state.get("conversation_id"),
    }
    response = _request_json(
        method="POST",
        url=f"{base_url}/api/v2/assistant/ask-resilytics",
        timeout=timeout,
        headers=headers,
        payload=payload,
    )
    result: Dict[str, Any] = {
        "id": case.get("id"),
        "thread": case.get("thread"),
        "question": question,
        "status": "passed",
        "checks": [],
        "response_excerpt": _summary_for_history(response)[:400],
    }

    async_config = case.get("async")
    if isinstance(async_config, dict):
        queued_failures = _evaluate_checks(response, async_config.get("queued_checks") or {})
        if queued_failures:
            result["status"] = "failed"
            result["checks"].extend(f"queued: {item}" for item in queued_failures)
            return result

        completed_payload = {}
        if async_config.get("poll_for_completed"):
            completed_payload, raw_job_result = _poll_async_result(
                base_url,
                headers,
                response,
                timeout_seconds=int(async_config.get("timeout_seconds") or 120),
                interval_seconds=int(async_config.get("interval_seconds") or 5),
                request_timeout=timeout,
            )
            completed_failures = _evaluate_checks(completed_payload, async_config.get("completed_checks") or {})
            if completed_failures:
                result["status"] = "failed"
                result["checks"].extend(f"completed: {item}" for item in completed_failures)
            result["async_job"] = raw_job_result
            thread_state["assumptions"] = _build_async_followup_assumptions(response, completed_payload)
            thread_state["history"] = [
                *payload["history"],
                {"role": "user", "content": question},
                {
                    "role": "assistant",
                    "content": _summary_for_history(
                        thread_state["assumptions"].get("active_result_snapshot")
                        if isinstance(thread_state["assumptions"].get("active_result_snapshot"), dict)
                        else completed_payload
                    ),
                },
            ]
            result["completed_excerpt"] = _summary_for_history(completed_payload)[:400]
        return result

    failures = _evaluate_checks(response, case.get("checks") or {})
    if failures:
        result["status"] = "failed"
        result["checks"] = failures

    thread_state["assumptions"] = dict(response.get("assumptions") or thread_state.get("assumptions") or {})
    thread_state["history"] = [
        *payload["history"],
        {"role": "user", "content": question},
        {"role": "assistant", "content": _summary_for_history(response)},
    ]
    return result


def _load_cases(path: Path) -> Dict[str, Any]:
    with path.open("r", encoding="utf-8") as handle:
        return json.load(handle)


def _write_report(path: Path, suite: Dict[str, Any], results: List[Dict[str, Any]]) -> None:
    payload = {
        "generated_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        "suite_name": suite.get("suite_name"),
        "version": suite.get("version"),
        "results": results,
    }
    path.write_text(json.dumps(payload, indent=2), encoding="utf-8")


def main() -> int:
    parser = argparse.ArgumentParser(description="Run the Resilytics premium copilot live evaluation pack against the Ask Resilytics API.")
    parser.add_argument("--base-url", default=DEFAULT_BASE_URL, help="Base URL for the local/backend deployment.")
    parser.add_argument("--cases-path", default=str(DEFAULT_CASES_PATH), help="Path to the Resilytics eval case JSON file.")
    parser.add_argument("--token", default=os.getenv("RESILYTICS_EVAL_TOKEN"), help="Bearer token for the API.")
    parser.add_argument("--email", default=os.getenv("RESILYTICS_EVAL_EMAIL"), help="Login email for /api/v1/auth/login-json.")
    parser.add_argument("--password", default=os.getenv("RESILYTICS_EVAL_PASSWORD"), help="Login password for /api/v1/auth/login-json.")
    parser.add_argument("--demo-login", action="store_true", help="Use /api/v1/auth/demo-login to authenticate.")
    parser.add_argument("--thread", action="append", default=[], help="Only run the specified thread id. Repeat for multiple threads.")
    parser.add_argument("--case-id", action="append", default=[], help="Only run the specified case id. Repeat for multiple ids.")
    parser.add_argument("--timeout", type=int, default=25, help="Per-request timeout in seconds.")
    parser.add_argument("--write-report", default="", help="Optional path to write a JSON report.")
    args = parser.parse_args()

    suite = _load_cases(Path(args.cases_path))
    headers = _auth_headers(
        args.base_url.rstrip("/"),
        timeout=args.timeout,
        token=args.token,
        email=args.email,
        password=args.password,
        demo_login=args.demo_login,
    )

    selected_threads = set(args.thread or [])
    selected_case_ids = set(args.case_id or [])
    cases = []
    for case in suite.get("cases", []):
        if selected_threads and str(case.get("thread")) not in selected_threads:
            continue
        if selected_case_ids and str(case.get("id")) not in selected_case_ids:
            continue
        cases.append(case)

    if not cases:
        print("No eval cases matched the provided filters.", file=sys.stderr)
        return 1

    thread_states: Dict[str, Dict[str, Any]] = {}
    results: List[Dict[str, Any]] = []
    for case in cases:
        thread = str(case.get("thread") or "default")
        state = thread_states.setdefault(
            thread,
            {
                "assumptions": {},
                "history": [],
                "conversation_id": f"resilytics-eval-{thread}",
            },
        )
        result = _run_case(
            case=case,
            base_url=args.base_url.rstrip("/"),
            headers=headers,
            timeout=args.timeout,
            thread_state=state,
        )
        results.append(result)
        marker = "PASS" if result["status"] == "passed" else "FAIL"
        print(f"[{marker}] {result['id']}: {result['question']}")
        if result["status"] != "passed":
            for item in result.get("checks", []):
                print(f"  - {item}")

    passed = sum(1 for item in results if item["status"] == "passed")
    total = len(results)
    print(f"\nResilytics copilot eval: {passed}/{total} cases passed ({(passed / total * 100):.1f}%).")

    if args.write_report:
        _write_report(Path(args.write_report), suite, results)
        print(f"Saved report to {args.write_report}")

    return 0 if passed == total else 1


if __name__ == "__main__":
    raise SystemExit(main())
