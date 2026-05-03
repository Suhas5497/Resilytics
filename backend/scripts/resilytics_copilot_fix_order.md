# Resilytics Premium Copilot Fix Order

This is the execution order for making Ask Resilytics consistently premium-grade.

## Stop-Ship Rule

Do not ship a premium copilot release if any `P0` benchmark question fails on:

- wrong intent
- stale context takeover
- hallucinated metric or unsupported action
- dashboard-style answer instead of the requested executive shape

## Phase 1: Intent Control

Goal: make fresh user intent win over stale follow-up context.

Fix first:

1. `What is the biggest risk to next-quarter revenue?`
2. `How do we execute Concentration Risk Reduction Program?`
3. `Should we trust this forecast enough to act? Why or why not?`
4. `What is the single most important decision leadership should take right now?`

Work:

- tighten [intent_classifier.py](/e:/Academic%20Year/resilytics/backend/app/services/assistant/intent_classifier.py)
- tighten [recommendation_context_resolver.py](/e:/Academic%20Year/resilytics/backend/app/services/assistant/recommendation_context_resolver.py)
- prevent old `follow_up_mode` from hijacking new top-level questions

## Phase 2: Contract Discipline

Goal: every supported question type gets the right answer shape.

Implement or tighten these contracts:

- `single_decision`
- `named_strategy_execution`
- `forecast_trust`
- `weekly_monitoring`
- `executive_ceo_brief`

Do not allow supported questions to fall back to the generic executive block.

## Phase 3: Evidence Alignment

Goal: actions must match evidence.

Examples:

- SKU concentration evidence should not produce account-concentration actions unless account evidence is also elevated.
- severity words such as `extreme`, `high`, and `urgent` should be threshold-backed.
- modeled outcomes should be clearly labeled as modeled or scenario-based.

## Phase 4: Executive Polish

Goal: premium communication quality without losing deterministic grounding.

Improve:

- one-paragraph CEO summaries
- 5-line board summaries
- manager reports
- chart requests

The test is simple: if the user asked for a paragraph, do not return a chart. If the user asked for a chart, do not return a report.

## Release Gate

Minimum premium gate:

- all `20` benchmark questions executed
- all `P0` cases pass
- no supported case regresses on intent
- no supported case leaks `/dashboard/` or UI-first navigation as the main answer
- no supported case substitutes a different named strategy

## Files That Now Define The Gate

- [resilytics_copilot_eval_cases.json](/e:/Academic%20Year/resilytics/backend/scripts/resilytics_copilot_eval_cases.json)
- [resilytics_copilot_contract_map.json](/e:/Academic%20Year/resilytics/backend/scripts/resilytics_copilot_contract_map.json)
- [test_resilytics_copilot_eval_pack.py](/e:/Academic%20Year/resilytics/backend/tests/test_resilytics_copilot_eval_pack.py)
