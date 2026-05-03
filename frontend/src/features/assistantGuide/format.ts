import type {
  AssistantDataCoverageMeta,
  AssistantRecommendedNextStep,
  AskResilyticsResponse,
  ScenarioRunResult,
  ShockResult,
  StructuredDecisionPayload,
} from '../decisionos/types';
import { mergeAssistantDecision } from '../decisionos/copilotDecisionAdapter';
import { cleanAssistantDrivers, formatAssistantDate, humanizeMetricLabel, prettifyAssistantText } from '../decisionos/copilotFormatting';

function readableKey(key: string): string {
  return humanizeMetricLabel(key);
}

function formatValue(value: unknown): string {
  if (value === null || value === undefined) {
    return 'N/A';
  }
  if (typeof value === 'number') {
    return Number.isFinite(value) ? value.toFixed(2) : 'N/A';
  }
  if (typeof value === 'boolean') {
    return value ? 'Yes' : 'No';
  }
  if (typeof value === 'string') {
    return prettifyAssistantText(value);
  }
  if (Array.isArray(value)) {
    if (!value.length) {
      return 'None';
    }
    return value.map((entry) => formatValue(entry)).join(' | ');
  }
  if (typeof value === 'object') {
    const entries = Object.entries(value as Record<string, unknown>);
    if (!entries.length) {
      return 'No detail available';
    }
    return entries.map(([key, entryValue]) => `${readableKey(key)}: ${formatValue(entryValue)}`).join('; ');
  }
  return String(value);
}

function formatRecord(title: string, value: Record<string, unknown> | undefined): string | null {
  if (!value || !Object.keys(value).length) {
    return null;
  }

  const lines = Object.entries(value).map(([key, entryValue]) => `${readableKey(key)}: ${formatValue(entryValue)}`);
  return `${title}\n${lines.join('\n')}`;
}

function formatDecision(value: string | Record<string, unknown> | undefined): string | null {
  if (!value) {
    return null;
  }
  if (typeof value === 'string') {
    return `Recommended Decision\n${prettifyAssistantText(value)}`;
  }
  return formatRecord('Recommended Decision', value);
}

function formatList(title: string, values: string[] | undefined): string | null {
  const cleanedValues = cleanAssistantDrivers(values);
  if (!cleanedValues.length) {
    return null;
  }
  return `${title}\n${cleanedValues.map((value) => `- ${value}`).join('\n')}`;
}

function formatCoverage(title: string, value: AssistantDataCoverageMeta | undefined): string | null {
  if (!value) {
    return null;
  }
  const provenanceSummary =
    value.provenance_summary && /confidence/i.test(value.provenance_summary)
      ? null
      : value.provenance_summary
        ? prettifyAssistantText(value.provenance_summary)
        : null;
  const lines = [
    provenanceSummary,
    value.days ? `Coverage: ${value.days} days` : null,
    value.window_start && value.window_end ? `Window: ${value.window_start} to ${value.window_end}` : null,
    value.last_calculated_at ? `Last calculated: ${formatAssistantDate(value.last_calculated_at)}` : null,
  ].filter((entry): entry is string => Boolean(entry && entry.trim()));
  if (!lines.length) {
    return null;
  }
  return `${title}\n${lines.join('\n')}`;
}

function formatNextStep(value: AssistantRecommendedNextStep | undefined): string | null {
  if (!value || !value.label) {
    return null;
  }
  const lines = [value.label, value.reason ? prettifyAssistantText(value.reason) : null].filter(
    (entry): entry is string => Boolean(entry && entry.trim()),
  );
  return `Recommended Next Step\n${lines.join('\n')}`;
}

function followUpMode(payload: AskResilyticsResponse): string {
  const unsafePayload = payload as AskResilyticsResponse & { assumptions?: Record<string, unknown>; intent?: Record<string, unknown> };
  const assumptions = unsafePayload.assumptions as Record<string, unknown> | undefined;
  if (assumptions && typeof assumptions.follow_up_mode === 'string' && assumptions.follow_up_mode.trim()) {
    return assumptions.follow_up_mode.trim();
  }
  const intent = unsafePayload.intent as Record<string, unknown> | undefined;
  const entities = intent?.entities as Record<string, unknown> | undefined;
  if (entities && typeof entities.follow_up_mode === 'string' && entities.follow_up_mode.trim()) {
    return entities.follow_up_mode.trim();
  }
  return '';
}

function isArtifactQuestion(payload: AskResilyticsResponse): boolean {
  const question = String(payload.question || '').toLowerCase();
  return /graph|chart|plot|visual|table|matrix|report|manager|summary|brief|slide|deck/.test(question);
}

function answerContract(payload: AskResilyticsResponse): string {
  const expectedOutcome =
    payload.expected_outcome && typeof payload.expected_outcome === 'object'
      ? (payload.expected_outcome as Record<string, unknown>)
      : {};
  return typeof expectedOutcome.answer_contract === 'string' ? expectedOutcome.answer_contract.trim() : '';
}

function expectedOutcomeRecord(payload: AskResilyticsResponse): Record<string, unknown> {
  return payload.expected_outcome && typeof payload.expected_outcome === 'object'
    ? (payload.expected_outcome as Record<string, unknown>)
    : {};
}

function textValue(value: unknown): string {
  return prettifyAssistantText(String(value || '').trim());
}

function textList(value: unknown): string[] {
  return Array.isArray(value)
    ? value
        .map((entry) => textValue(entry))
        .filter(Boolean)
    : [];
}

function joinSections(sections: Array<string | null | undefined>): string {
  return sections.filter((section): section is string => Boolean(section && section.trim())).join('\n\n').trim();
}

function bulletSection(title: string, items: string[], limit = 4): string | null {
  const cleaned = items.filter(Boolean).slice(0, limit);
  if (!cleaned.length) {
    return null;
  }
  return `${title}\n${cleaned.map((item) => `- ${item}`).join('\n')}`;
}

function contractMessage(payload: AskResilyticsResponse, narrative: string | null): string | null {
  const contract = answerContract(payload);
  const expectedOutcome = expectedOutcomeRecord(payload);
  const keyFinding = textValue(payload.key_finding || payload.problem);
  const cause = textValue(payload.cause);
  const potentialImpact = textValue(payload.potential_impact);
  const strategicInsight = textValue(payload.strategic_insight);
  const recommendedDecision =
    typeof payload.recommended_decision === 'string' ? textValue(payload.recommended_decision) : '';

  if (contract === 'risk_diagnosis') {
    const actions = textList(expectedOutcome.primary_actions);
    const executionTarget = textValue(expectedOutcome.execution_target);
    const monitorItems = textList(expectedOutcome.monitoring_metrics);
    const expectedSummary = textValue(expectedOutcome.expected_outcome_summary || payload.potential_impact);
    const mergedActions =
      executionTarget && !actions.some((item) => item.toLowerCase() === executionTarget.toLowerCase())
        ? [...actions, executionTarget]
        : actions;
    return joinSections([
      keyFinding ? `Key Finding\n${keyFinding}` : null,
      cause || strategicInsight ? `Why It Matters\n${cause || strategicInsight}` : null,
      bulletSection('What To Do Now', mergedActions),
      bulletSection('What To Monitor', monitorItems),
      expectedSummary ? `Expected Outcome\n${expectedSummary}` : null,
    ]);
  }

  if (contract === 'forecast_outlook') {
    const monitorItems = textList(expectedOutcome.monitoring_metrics);
    const implication = textValue(expectedOutcome.decision_implication || payload.strategic_insight);
    return joinSections([
      keyFinding ? `Outlook\n${keyFinding}` : null,
      cause ? `Confidence\n${cause}` : null,
      potentialImpact ? `Main Risk\n${potentialImpact}` : null,
      implication ? `Decision Implication\n${implication}` : null,
      bulletSection('What To Watch', monitorItems),
    ]);
  }

  if (contract === 'named_strategy_execution') {
    const actions = textList(expectedOutcome.primary_actions);
    const executionTarget = textValue(expectedOutcome.execution_target);
    const monitorItems = textList(expectedOutcome.monitoring_metrics);
    const expectedSummary = textValue(expectedOutcome.expected_outcome_summary || payload.potential_impact);
    const mergedActions =
      executionTarget && !actions.some((item) => item.toLowerCase() === executionTarget.toLowerCase())
        ? [...actions, executionTarget]
        : actions;
    return joinSections([
      keyFinding ? `Key Finding\n${keyFinding}` : null,
      cause || strategicInsight ? `Why This Strategy\n${cause || strategicInsight}` : null,
      bulletSection('What To Do Now', mergedActions),
      bulletSection('What To Monitor', monitorItems),
      expectedSummary ? `Expected Outcome\n${expectedSummary}` : null,
    ]);
  }

  if (contract === 'single_decision') {
    const firstMove = textValue(expectedOutcome.first_move);
    const expectedSummary = textValue(expectedOutcome.expected_outcome_summary || payload.potential_impact);
    return joinSections([
      keyFinding ? `Key Finding\n${keyFinding}` : null,
      recommendedDecision ? `Recommended Decision\n${recommendedDecision}` : null,
      cause ? `Why Now\n${cause.replace(/^Why now:\s*/i, '')}` : null,
      firstMove ? `First Move\n${firstMove}` : null,
      expectedSummary ? `Expected Outcome\n${expectedSummary}` : null,
    ]);
  }

  if (contract === 'forecast_trust') {
    const nextReliabilityStep = textValue(expectedOutcome.next_reliability_step);
    const trustLabel = keyFinding ? `Trust Verdict\n${keyFinding}` : null;
    const nextLabel =
      nextReliabilityStep && keyFinding.toLowerCase().startsWith('no')
        ? `What Would Make This Yes\n${nextReliabilityStep}`
        : nextReliabilityStep
          ? `What Keeps This At Yes\n${nextReliabilityStep}`
          : null;
    return joinSections([
      trustLabel,
      cause ? `Why\n${cause.replace(/^Why:\s*/i, '')}` : null,
      strategicInsight ? `How To Use It\n${strategicInsight}` : null,
      nextLabel,
    ]);
  }

  if (contract === 'forecast_risk_diagnosis') {
    return joinSections([
      keyFinding ? `Key Finding\n${keyFinding}` : null,
      cause ? `Why\n${cause.replace(/^Why:\s*/i, '')}` : null,
      recommendedDecision ? `Recommended Decision\n${recommendedDecision}` : null,
      potentialImpact ? `Expected Outcome\n${potentialImpact}` : null,
    ]);
  }

  if (contract === 'weekly_monitoring') {
    const monitorItems = textList(expectedOutcome.monitoring_metrics);
    const warningSign = textValue(expectedOutcome.warning_sign);
    return joinSections([
      keyFinding ? `Key Finding\n${keyFinding}` : null,
      cause ? `Why These Metrics\n${cause}` : null,
      bulletSection('What To Monitor', monitorItems),
      warningSign ? `Warning Sign\n${warningSign}` : null,
    ]);
  }

  if (contract === 'strategy_comparison') {
    const rankedOptions = Array.isArray(expectedOutcome.ranked_options) ? expectedOutcome.ranked_options.slice(0, 3) : [];
    const optionLines = rankedOptions
      .filter((entry): entry is Record<string, unknown> => Boolean(entry && typeof entry === 'object'))
      .map((entry) => {
        const name = textValue(entry.strategy_name || 'N/A');
        const revenue = textValue(entry.expected_revenue_impact_pct || 'N/A');
        const risk = textValue(entry.risk_reduction_score || 'N/A');
        const success = textValue(entry.probability_of_success || 'N/A');
        return `${name}: revenue ${revenue} | risk reduction ${risk} | success ${success}`;
      });
    const summaryParts = [
      textValue(expectedOutcome.balanced_option) ? `${textValue(expectedOutcome.balanced_option)} is the most balanced option.` : '',
      textValue(expectedOutcome.highest_upside_option)
        ? `${textValue(expectedOutcome.highest_upside_option)} has the highest modeled upside.`
        : '',
      textValue(expectedOutcome.safest_option)
        ? `${textValue(expectedOutcome.safest_option)} is the safest downside-control option.`
        : '',
    ].filter(Boolean);
    return joinSections([
      keyFinding ? `Key Finding\n${keyFinding}` : null,
      bulletSection('Top Options', optionLines, 3),
      summaryParts.length ? `Comparison Summary\n${summaryParts.join(' ')}` : null,
      recommendedDecision ? `Recommended Decision\n${recommendedDecision}` : null,
    ]);
  }

  if (contract === 'executive_ceo_brief' || contract === 'executive_plain_english') {
    return narrative || joinSections([keyFinding, cause, strategicInsight, potentialImpact]);
  }

  if (contract === 'executive_board_brief') {
    return narrative || joinSections([
      keyFinding ? `Board Summary\n${keyFinding}` : null,
      cause || strategicInsight ? textValue(cause || strategicInsight) : null,
      recommendedDecision ? `Recommended Decision\n${recommendedDecision}` : null,
      potentialImpact || null,
    ]);
  }

  return null;
}

function isAsyncScenarioPayload(
  payload: AskResilyticsResponse | ScenarioRunResult | ShockResult,
  askPayload: AskResilyticsResponse,
): boolean {
  const contract = answerContract(askPayload);
  if (contract === 'async_scenario') {
    return true;
  }
  return Boolean(
    askPayload.job_id ||
      askPayload.scenario_run_id ||
      askPayload.shock_run_id ||
      ('ranked_strategies' in payload && Array.isArray((payload as ShockResult).ranked_strategies)) ||
      ('options' in payload && Array.isArray((payload as ScenarioRunResult).options)),
  );
}

function asyncScenarioStatus(payload: AskResilyticsResponse): 'queued' | 'completed' | 'failed' | 'unknown' {
  const normalized = String(payload.job_status || (payload as { status?: string }).status || '').trim().toLowerCase();
  if (normalized === 'queued' || normalized === 'running') {
    return 'queued';
  }
  if (normalized === 'completed') {
    return 'completed';
  }
  if (normalized === 'failed') {
    return 'failed';
  }
  return 'unknown';
}

function buildAsyncScenarioMessage(payload: AskResilyticsResponse): string {
  const status = asyncScenarioStatus(payload);
  const keyFinding = prettifyAssistantText(String(payload.key_finding || payload.problem || '').trim());
  const recommendedDecision =
    typeof payload.recommended_decision === 'string' ? prettifyAssistantText(payload.recommended_decision) : '';
  const nextStep = payload.recommended_next_step;
  const expectedOutcome =
    payload.expected_outcome && typeof payload.expected_outcome === 'object'
      ? (payload.expected_outcome as Record<string, unknown>)
      : {};
  const impact = prettifyAssistantText(String(payload.potential_impact || '').trim());
  const revenueRecovery = prettifyAssistantText(String(expectedOutcome.expected_revenue_recovery_pct || '').trim());
  const marginRecovery = prettifyAssistantText(String(expectedOutcome.expected_margin_recovery_bps || '').trim());
  const downside = prettifyAssistantText(String(payload.impact?.downside_probability || '').trim());

  const sections: string[] = [];

  if (keyFinding) {
    sections.push(`Key Finding\n${keyFinding}`);
  }

  if (status === 'queued') {
    const queuedNextStep = [nextStep?.label, nextStep?.reason ? prettifyAssistantText(nextStep.reason) : null]
      .filter((entry): entry is string => Boolean(entry && entry.trim()))
      .join('\n');
    if (queuedNextStep) {
      sections.push(`Next Step\n${queuedNextStep}`);
    }
    return sections.join('\n\n').trim();
  }

  if (recommendedDecision) {
    sections.push(`Recommended Decision\n${recommendedDecision}`);
  }

  const outcomeParts = [impact || null].filter((entry): entry is string => Boolean(entry && entry.trim()));
  const metricLines = [
    downside ? `Modeled downside: ${downside}` : null,
    revenueRecovery ? `Modeled revenue recovery: ${revenueRecovery}` : null,
    marginRecovery ? `Modeled margin recovery: ${marginRecovery}` : null,
  ].filter((entry): entry is string => Boolean(entry && entry.trim()));

  if (outcomeParts.length) {
    sections.push(`Why It Matters\n${outcomeParts.join('\n')}`);
  }

  if (metricLines.length) {
    sections.push(`Expected Outcome\n${metricLines.join('\n')}`);
  }

  if (!sections.length && payload.narrative) {
    return prettifyAssistantText(payload.narrative);
  }

  return sections.join('\n\n').trim();
}

export function buildAssistantMessage(
  payload: StructuredDecisionPayload | AskResilyticsResponse | ScenarioRunResult | ShockResult,
): string {
  const normalizedPayload =
    'key_finding' in (payload as AskResilyticsResponse) || 'recommended_next_step' in (payload as AskResilyticsResponse)
      ? payload
      : mergeAssistantDecision(null, payload as ScenarioRunResult | ShockResult, null) || payload;
  const askPayload = normalizedPayload as AskResilyticsResponse;
  const mode = followUpMode(askPayload);
  const narrative =
    'narrative' in normalizedPayload && typeof normalizedPayload.narrative === 'string' && normalizedPayload.narrative.trim()
      ? prettifyAssistantText(normalizedPayload.narrative.trim())
      : null;
  const compactFollowUp = Boolean(mode && mode !== 'simulate_recommendation');
  const artifactTurn = isArtifactQuestion(askPayload) || mode === 'artifact_creation' || Boolean(narrative && narrative.includes('```mermaid'));
  const confidenceLabel =
    typeof askPayload.confidence?.label === 'string' && askPayload.confidence.label.trim()
      ? askPayload.confidence.label.trim()
      : 'confidence_level' in normalizedPayload && typeof normalizedPayload.confidence_level === 'string'
        ? normalizedPayload.confidence_level
        : null;

  if (artifactTurn && narrative) {
    return narrative;
  }

  const contractRendered = contractMessage(askPayload, narrative);
  if (contractRendered) {
    return contractRendered;
  }

  if (isAsyncScenarioPayload(payload as AskResilyticsResponse | ScenarioRunResult | ShockResult, askPayload)) {
    return buildAsyncScenarioMessage(askPayload);
  }

  if (compactFollowUp && narrative) {
    const compactSections = [
      ('key_finding' in askPayload && askPayload.key_finding) || normalizedPayload.problem
        ? `Key Finding\n${prettifyAssistantText(askPayload.key_finding || normalizedPayload.problem || '')}`
        : null,
      formatDecision(normalizedPayload.recommended_decision),
      narrative ? `Narrative\n${narrative}` : null,
    ].filter((section): section is string => Boolean(section));
    return compactSections.join('\n\n');
  }

  const sections = [
    ('key_finding' in askPayload && askPayload.key_finding) || normalizedPayload.problem
      ? `Key Finding\n${prettifyAssistantText(askPayload.key_finding || normalizedPayload.problem || '')}`
      : null,
    formatList('Main Drivers', askPayload.main_drivers),
    ('potential_impact' in askPayload && askPayload.potential_impact) || normalizedPayload.impact
      ? `Potential Impact\n${prettifyAssistantText(askPayload.potential_impact || formatValue(normalizedPayload.impact))}`
      : null,
    'strategic_insight' in askPayload && askPayload.strategic_insight
      ? `Strategic Insight\n${prettifyAssistantText(askPayload.strategic_insight)}`
      : null,
    'decision_priority' in askPayload && askPayload.decision_priority
      ? `Decision Priority\n${prettifyAssistantText(askPayload.decision_priority)}`
      : null,
    confidenceLabel ? `Confidence\n${confidenceLabel}` : null,
    'confidence_interpretation' in askPayload && askPayload.confidence_interpretation
      ? `Confidence Interpretation\n${prettifyAssistantText(askPayload.confidence_interpretation)}`
      : null,
    formatCoverage('Data Coverage', askPayload.data_coverage),
    formatNextStep(askPayload.recommended_next_step),
    normalizedPayload.cause ? `Cause\n${prettifyAssistantText(normalizedPayload.cause)}` : null,
    formatDecision(normalizedPayload.recommended_decision),
    formatRecord('Expected Outcome', normalizedPayload.expected_outcome),
    'follow_up_questions' in askPayload ? formatList('Follow-Up Questions', askPayload.follow_up_questions) : null,
    narrative ? `Narrative\n${narrative}` : null,
  ].filter((section): section is string => Boolean(section));

  if (!sections.length) {
    return 'No structured decision response was returned.';
  }

  return sections.join('\n\n');
}
