You are a Principal AI Systems Architect and Backend Product Engineer.

Your task is to complete the final quality pass for Ask Resilytics so async scenario and shock answers become fully executive-grade, question-specific, and internally consistent.

CORE RULE
All business truth must remain deterministic.
Do not invent metrics.
Do not fabricate probabilities.
Do not override backend outputs.
The LLM may improve phrasing, interpretation, causal explanation, and executive narration only.

PRIMARY GOAL
Fix the remaining quality gap in Ask Resilytics async responses, especially for scenario/shock questions like:
- What happens if customer churn rises 10%?
- What happens if revenue drops 20%?
- What if costs increase?
- What happens if a major customer is lost?

The system now completes and returns a recommendation, but queued and completed answers are still not fully correct.

RESULT-STATE CONTRACT
Define separate required behavior for:
- queued
- completed
- failed

Queued responses must:
- clearly state the requested scenario is queued
- restate the user’s scenario in plain language
- explain what is being tested
- avoid presenting baseline structural risk as the final answer
- avoid definitive mitigation recommendations

Completed responses must:
- answer the exact user question first
- explain the deterministic result
- explain the structural amplifier if different from the trigger
- provide a final recommendation and next step

Failed responses must:
- state the simulation did not complete
- avoid pretending a result exists
- recommend the safest retry or review action

CURRENT PROBLEMS TO FIX

1. QUEUED ANSWERS ARE TOO BASELINE-DRIVEN
Queued answers still lead with baseline structural risk such as SKU Dependency Risk even when the user asked a scenario question like customer churn.
This makes the queued answer feel like a generic baseline diagnosis instead of a question-specific pending simulation.

Required fix:
Queued answers must remain question-specific and clearly pending.
They should say the requested scenario/shock is running and that the final recommendation will follow from the completed deterministic result.
They may reference baseline context, but only as supporting context, not as the primary answer.

2. CONTRADICTIONS IN FINAL IMPACT LANGUAGE
Completed answers sometimes say things like:
- downside stays near 47.1%
- immediate downside is contained

Required fix:
Never use low-risk phrasing unless deterministic downside probability is actually low.

Suggested rule:
- downside_probability <= 0.05 -> low-risk language allowed
- downside_probability > 0.05 -> do not use containment language

3. QUESTION-TO-ANSWER CAUSAL BRIDGE IS WEAK
If the user asks about customer churn but the deterministic result points to SKU Dependency Risk or concentration risk, the answer must explain that causal bridge.

Required behavior:
Completed answers must explain why the final deterministic driver answers the specific user question.

4. CONFIDENCE IS INTERNALLY INCONSISTENT
Responses currently may show:
- Confidence: high
- Data Coverage: ... with low confidence

Required fix:
Separate these concepts clearly:
- answer confidence
- data coverage
- provenance confidence

Do not let the executive-facing response read as contradictory.

5. FOLLOW-UP QUESTIONS DO NOT UPDATE AFTER COMPLETION
Completed answers still use queued follow-up prompts.

Required fix:
Queued follow-up questions and completed follow-up questions must be different.

6. EXECUTIVE LANGUAGE STILL NEEDS REFINEMENT
Completed answers are better, but still contain awkward or system-flavored language.

Required fix:
Make final answers sound like an executive advisor:
- concise
- strategic
- plain business language
- no workflow narration
- no contradictory phrases
- no weak causal gaps

USER-QUESTION ECHO RULE
Every queued and completed async answer must explicitly preserve the business trigger from the user question.

Examples:
- customer churn rises 10%
- revenue drops 20%
- costs increase
- major customer is lost

Even if the final dominant structural driver is different, the answer must still anchor itself to the user’s original scenario.

DRIVER VS METRIC SEPARATION
Do not treat summary metrics as structural drivers.

Examples:
- Business Health Score is a metric, not a driver
- Composite Intelligence Score is a metric, not a driver
- SKU Dependency Risk is a structural driver
- Customer Concentration Risk is a structural driver

Main Drivers must only contain:
- structural drivers
- concentration drivers
- top ranked strategy logic if appropriate

Do not mix in:
- workflow narration
- summary scores
- generic system messages

ASYNC MERGE RULE
If Ask Resilytics launches an async scenario or shock job, the final completed result must be merged back into the Ask Resilytics executive response contract.

The UI must not replace the decorated executive answer with a raw scenario/shock payload.

This means completed async results must still expose:
- key_finding
- main_drivers
- potential_impact
- strategic_insight
- decision_priority
- confidence_interpretation
- recommended_next_step
- narrative

CAUSAL BRIDGE CONTRACT
If the scenario trigger and dominant structural driver differ, the answer must explicitly explain the bridge.

Example:
User asks about customer churn.
Model finds SKU Dependency Risk is the main structural amplifier.

Required explanation:
"The churn shock creates downside through an already concentrated SKU mix, so SKU dependency becomes the main structural amplifier of loss."

LANGUAGE SAFETY RULES
Do not use low-risk wording unless downside is actually low.

Allowed only when downside_probability <= 0.05:
- downside is contained
- immediate downside is low
- near-term downside remains low

If downside_probability > 0.05:
- use exposure/risk language
- do not use containment language

ASYNC FOLLOW-UP STATE RULE
Follow-up questions must change by state.

Queued follow-ups:
- review current setup
- prepare comparison
- wait for completed result

Completed follow-ups:
- compare top strategies
- test another downside scenario
- prioritize growth vs risk reduction

Failed follow-ups:
- retry the run
- inspect setup assumptions
- review baseline health before rerunning

NON-REGRESSION RULE
Do not degrade synchronous Ask Resilytics answers while fixing async behavior.

Regression tests must also confirm that:
- business health diagnosis still works
- risk driver analysis still works
- strategy recommendation still works
- broad executive prompts still avoid unknown fallback

IMPLEMENTATION TARGETS
Update the relevant response assembly and merge/decorate layers, especially:
- backend/app/services/assistant/hybrid_agent_service.py
- backend/app/services/assistant/ask_resilytics_service.py
- frontend/src/features/decisionos/copilotDecisionAdapter.ts
- frontend/src/features/assistantGuide/format.ts
- frontend/src/features/assistantGuide/AssistantGuideContext.tsx
- any related frontend rendering if needed

TEST REQUIREMENTS
Add regression tests for:
1. queued churn simulation response
2. completed churn simulation response
3. completed response with high downside probability
4. completed response where final driver differs from question wording
5. confidence consistency between answer and coverage
6. follow-up questions changing between queued and completed states

Tests must verify:
- queued answer is scenario-specific
- queued answer does not lead with unrelated baseline risk as the primary finding
- completed answer explains causal bridge
- no contradictory low-risk wording when downside is high
- completed follow-up questions are post-result appropriate
- confidence wording is consistent
- executive narrative remains clean and business-readable

SUCCESS CRITERIA
After implementation, this question:
"What happens if customer churn rises 10%?"

should behave like this:

Queued:
Key Finding:
The 10% customer churn simulation is queued.

Potential Impact:
The model is testing how a 10% customer churn shock propagates through the current business structure. Baseline concentration signals suggest the final downside may be amplified by existing dependency risk, but the completed deterministic run will confirm that.

Completed:
Key Finding:
A 10% customer churn shock creates material downside exposure.

Cause:
The churn shock is amplified by existing concentration risk, so downside does not stay isolated to customer retention alone.

Strategic Insight:
Even though the trigger is churn, the deterministic model shows that SKU concentration is the main structural amplifier of downside.

Recommended Decision:
Prioritize Portfolio Diversification to reduce concentration-led fragility before pursuing aggressive growth.

FINAL REQUIREMENT
Implement the fixes end to end, run tests, and summarize:
- what changed
- what contradictions were removed
- what result-state behavior improved
- any remaining limitations
