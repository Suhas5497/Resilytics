import type {
  AskResilyticsResponse,
  AssistantDataCoverageMeta,
  AssistantRecommendedNextStep,
  ScenarioOption,
  ScenarioRunResult,
  ShockResult,
  ShockStrategy,
} from './types';
import { cleanAssistantDrivers, prettifyAssistantText } from './copilotFormatting';

export type AssistantDecisionPayload = AskResilyticsResponse | ScenarioRunResult | ShockResult;
export type ExecutiveDecisionPayload = AskResilyticsResponse & Partial<ScenarioRunResult & ShockResult>;

const PROCESS_MARKERS = [
  'requested simulation',
  'requested strategic shock',
  'scenario perturbation',
  'deterministic simulation workflow',
  'background execution',
  'async workflow',
  'queued simulation',
];

const PLACEHOLDER_DRIVER_MARKERS = ['under test', 'under evaluation', 'pressure under test'];
const METRIC_DRIVER_SUFFIXES = [' score', ' index', ' probability', ' signal'];

function asNumber(value: unknown): number | null {
  if (typeof value === 'number' && Number.isFinite(value)) {
    return value;
  }
  if (typeof value === 'string') {
    const parsed = Number(value);
    return Number.isFinite(parsed) ? parsed : null;
  }
  return null;
}

function asPercent(value: number | null, digits = 1): string | null {
  if (value === null) {
    return null;
  }
  const normalized = value <= 1 ? value * 100 : value;
  return `${normalized.toFixed(digits)}%`;
}

function asFixed(value: number | null, digits = 2): string | null {
  if (value === null) {
    return null;
  }
  return value.toFixed(digits);
}

function hasProcessLanguage(value: string): boolean {
  const normalized = String(value || '').trim().toLowerCase();
  return PROCESS_MARKERS.some((marker) => normalized.includes(marker));
}

function isPlaceholderDriver(value: string): boolean {
  const normalized = String(value || '').trim().toLowerCase();
  return PLACEHOLDER_DRIVER_MARKERS.some((marker) => normalized.includes(marker));
}

function isMetricLikeDriver(value: string): boolean {
  const normalized = String(value || '').trim().toLowerCase();
  return METRIC_DRIVER_SUFFIXES.some((suffix) => normalized.endsWith(suffix));
}

function compactRecord<T extends Record<string, unknown>>(value: T): Partial<T> {
  return Object.fromEntries(
    Object.entries(value).filter(([, entry]) => entry !== null && entry !== undefined && entry !== ''),
  ) as Partial<T>;
}

function buildActiveAssumptions(
  base: AskResilyticsResponse | null,
  snapshot: Record<string, unknown>,
  activeRecommendation: string,
  activeDriver: string,
): Record<string, unknown> {
  const assumptions = { ...(((base?.assumptions || {}) as Record<string, unknown>) || {}) };
  const baseWithIntent = base as (AskResilyticsResponse & { intent?: { name?: string } }) | null;
  assumptions.active_result_snapshot = snapshot;
  const activeIntent =
    (typeof assumptions.active_intent === 'string' && assumptions.active_intent.trim()
      ? assumptions.active_intent.trim()
      : '') ||
    (typeof (snapshot.intent_name) === 'string' && String(snapshot.intent_name).trim()
      ? String(snapshot.intent_name).trim()
      : '') ||
    (typeof baseWithIntent?.intent?.name === 'string' && baseWithIntent.intent.name.trim() ? baseWithIntent.intent.name.trim() : '');
  if (activeIntent) {
    assumptions.active_intent = activeIntent;
  }
  if (activeRecommendation) {
    assumptions.active_recommendation = activeRecommendation;
  }
  if (activeDriver) {
    assumptions.active_driver = activeDriver;
  }
  return assumptions;
}

function trimWords(value: string, limit = 110): string {
  const words = String(value || '')
    .split(/\s+/)
    .filter(Boolean);
  if (words.length <= limit) {
    return words.join(' ');
  }
  return `${words.slice(0, limit).join(' ')}...`;
}

function formatDate(value: string | null | undefined): string | null {
  const normalized = String(value || '').trim();
  if (!normalized) {
    return null;
  }
  const match = normalized.match(/^\d{4}-\d{2}-\d{2}/);
  return match ? match[0] : normalized;
}

function confidenceLabel(score: number | null, fallback?: string | null): string {
  if (score !== null) {
    if (score >= 0.8) {
      return 'high';
    }
    if (score >= 0.55) {
      return 'medium';
    }
    if (score > 0) {
      return 'guarded';
    }
  }
  const normalized = String(fallback || '').trim().toLowerCase();
  return normalized || 'guided';
}

interface ScenarioContext {
  triggerLabel: string;
  triggerSubject: string;
  triggerPhrase: string;
  queuedKeyFinding: string;
  completedKeyFinding: string;
  queuedCause: string;
  queuedDriverLabel: string;
  modulePhrase: string;
}

function activeRecommendation(base: AskResilyticsResponse | null | undefined): string {
  const assumptions = (base?.assumptions || {}) as Record<string, unknown>;
  const active = typeof assumptions.active_recommendation === 'string' ? assumptions.active_recommendation.trim() : '';
  return active ? prettifyAssistantText(active) : '';
}

function followUpModeFromResponse(base: AskResilyticsResponse | null | undefined): string {
  const assumptions = (base?.assumptions || {}) as Record<string, unknown>;
  if (typeof assumptions.follow_up_mode === 'string' && assumptions.follow_up_mode.trim()) {
    return assumptions.follow_up_mode.trim();
  }
  const intent = (base as { intent?: { entities?: Record<string, unknown> } } | null)?.intent;
  if (intent?.entities && typeof intent.entities.follow_up_mode === 'string' && intent.entities.follow_up_mode.trim()) {
    return intent.entities.follow_up_mode.trim();
  }
  return '';
}

function scenarioContextFromQuestion(
  question: string | null | undefined,
  activeStrategy?: string | null,
  followUpMode?: string | null,
): ScenarioContext {
  const normalizedQuestion = String(question || '').trim().toLowerCase();
  const percentMatch = normalizedQuestion.match(/(\d+(?:\.\d+)?)\s*%/);
  const percentageText = percentMatch ? `${percentMatch[1]}%` : '';
  const activeRecommendationName = prettifyAssistantText(String(activeStrategy || '').trim());
  const normalizedFollowUpMode = String(followUpMode || '').trim();

  let triggerLabel = 'downside scenario';
  let triggerSubject = 'the requested downside scenario';
  let modulePhrase = 'scenario';

  if (normalizedFollowUpMode === 'simulate_recommendation' && activeRecommendationName) {
    triggerLabel = 'strategy validation';
    triggerSubject = activeRecommendationName;
    modulePhrase = 'scenario';
  } else if (
    normalizedQuestion.includes('recovery plan') ||
    (normalizedQuestion.includes('recovery') && /(simulation|scenario|plan)/.test(normalizedQuestion))
  ) {
    triggerLabel = 'recovery plan';
    triggerSubject = 'the recommended recovery plan';
    modulePhrase = 'scenario';
  } else if (normalizedQuestion.includes('customer churn') || /\bchurn\b/.test(normalizedQuestion)) {
    triggerLabel = 'customer churn';
    triggerSubject = 'customer churn';
    modulePhrase = 'shock';
  } else if (normalizedQuestion.includes('revenue') && /(drop|decline|falls|down)/.test(normalizedQuestion)) {
    triggerLabel = 'revenue decline';
    triggerSubject = 'revenue decline';
    modulePhrase = 'shock';
  } else if (normalizedQuestion.includes('cost') && /(increase|rise|up)/.test(normalizedQuestion)) {
    triggerLabel = 'cost increase';
    triggerSubject = 'cost increase';
    modulePhrase = 'scenario';
  } else if (normalizedQuestion.includes('major customer') || normalizedQuestion.includes('lost customer') || normalizedQuestion.includes('lose customer')) {
    triggerLabel = 'major customer loss';
    triggerSubject = 'major customer loss';
    modulePhrase = 'scenario';
  } else if (normalizedQuestion.includes('price')) {
    triggerLabel = 'price change';
    triggerSubject = 'price change';
    modulePhrase = 'scenario';
  }

  const article = percentageText && /^[aeiou]/i.test(triggerLabel) ? 'an' : 'a';
  const triggerPhrase =
    triggerLabel === 'recovery plan'
      ? 'the recommended recovery plan'
      : triggerLabel === 'strategy validation'
        ? activeRecommendationName
      : percentageText
        ? `${article} ${percentageText} ${triggerLabel} shock`
        : `the requested ${triggerLabel} shock`;
  const queuedKeyFinding =
    triggerLabel === 'recovery plan'
      ? 'The recovery plan simulation is queued.'
      : triggerLabel === 'strategy validation'
        ? `The scenario simulation for ${activeRecommendationName} is queued.`
      : percentageText
        ? `The ${percentageText} ${triggerLabel} simulation is queued.`
        : `The ${triggerLabel} simulation is queued.`;
  const completedKeyFinding =
    triggerLabel === 'recovery plan'
      ? 'The completed recovery plan simulation identifies the strongest current recovery option.'
      : triggerLabel === 'strategy validation'
        ? `${activeRecommendationName} has now been tested against the requested downside case.`
      : percentageText
        ? `A ${percentageText} ${triggerLabel} shock creates material downside exposure.`
        : `The ${triggerLabel} shock creates material downside exposure.`;

  return {
    triggerLabel,
    triggerSubject,
    triggerPhrase,
    queuedKeyFinding,
    completedKeyFinding,
    queuedCause:
      triggerLabel === 'recovery plan'
        ? 'The model is comparing recovery options against the current business structure.'
        : triggerLabel === 'strategy validation'
          ? `The model is testing whether ${activeRecommendationName} still holds under the requested business stress.`
        : `The model is testing how ${triggerPhrase} propagates through the current business structure.`,
    queuedDriverLabel:
      triggerLabel === 'recovery plan'
        ? 'Recovery pathway under evaluation'
        : triggerLabel === 'strategy validation'
          ? 'Recommendation under validation'
        : triggerLabel !== 'downside scenario'
          ? `${prettifyAssistantText(triggerLabel)} pressure under test`
          : 'Scenario pressure under test',
    modulePhrase,
  };
}

function strategyNameFromShock(result: ShockResult): string {
  const topStrategy = Array.isArray(result.ranked_strategies) ? result.ranked_strategies[0] : null;
  const rawName =
    (topStrategy && typeof topStrategy.strategy_name === 'string' ? topStrategy.strategy_name : '') ||
    (typeof result.recommended_decision === 'string' ? result.recommended_decision : '');
  return prettifyAssistantText(rawName.trim());
}

function strategyNameFromScenario(result: ScenarioRunResult): string {
  const topOption = Array.isArray(result.options) ? result.options[0] : null;
  const rawName =
    (topOption && typeof topOption.option_name === 'string' ? topOption.option_name : '') ||
    (typeof result.recommended_decision === 'string' ? result.recommended_decision : '');
  return prettifyAssistantText(rawName.trim());
}

function leadingShockStrategy(result: ShockResult): ShockStrategy | null {
  return Array.isArray(result.ranked_strategies) && result.ranked_strategies.length ? result.ranked_strategies[0] : null;
}

function leadingScenarioOption(result: ScenarioRunResult): ScenarioOption | null {
  return Array.isArray(result.options) && result.options.length ? result.options[0] : null;
}

function dominantDriver(base: AskResilyticsResponse | null): string {
  const supportingMetrics = (base?.supporting_metrics || {}) as Record<string, unknown>;
  const explicitDriver = prettifyAssistantText(String(supportingMetrics.dominant_risk_driver || '').trim());
  if (explicitDriver && !hasProcessLanguage(explicitDriver) && !isPlaceholderDriver(explicitDriver) && !isMetricLikeDriver(explicitDriver)) {
    return explicitDriver;
  }
  const drivers = cleanAssistantDrivers(base?.main_drivers);
  const candidate = drivers.find(
    (driver) => !hasProcessLanguage(driver) && !isPlaceholderDriver(driver) && !isMetricLikeDriver(driver),
  );
  if (candidate) {
    return candidate;
  }
  const topSkuShare = asNumber(supportingMetrics.top1_sku_share_percent);
  const topCityShare = asNumber(supportingMetrics.top_city_share_percent);
  if (topSkuShare !== null && topSkuShare >= 20) {
    return 'SKU concentration risk';
  }
  if (topCityShare !== null && topCityShare >= 20) {
    return 'Market concentration risk';
  }
  return candidate || '';
}

function concentrationDrivers(base: AskResilyticsResponse | null): string[] {
  const metrics = (base?.supporting_metrics || {}) as Record<string, unknown>;
  const topSkuShare = asNumber(metrics.top1_sku_share_percent);
  const topCityShare = asNumber(metrics.top_city_share_percent);
  const drivers: string[] = [];
  if (topSkuShare !== null && topSkuShare >= 20) {
    drivers.push('High product concentration');
  }
  if (topCityShare !== null && topCityShare >= 20) {
    drivers.push('Revenue is concentrated in a small group of markets');
  }
  return drivers;
}

function formatMitigation(value: unknown): string | null {
  if (!value) {
    return null;
  }
  if (typeof value === 'string') {
    return prettifyAssistantText(value);
  }
  if (typeof value !== 'object') {
    return null;
  }

  const record = value as Record<string, unknown>;
  const owner = typeof record.owner === 'string' ? `Owner: ${prettifyAssistantText(record.owner)}` : null;
  const target = typeof record.target === 'string' ? prettifyAssistantText(record.target) : null;
  const windowDays = asNumber(record.window_days);
  const window = windowDays !== null ? `Window: ${windowDays.toFixed(0)} days` : null;
  const actions = Array.isArray(record.actions)
    ? record.actions
        .map((entry) => prettifyAssistantText(String(entry || '').trim()))
        .filter(Boolean)
        .join(' ')
    : null;
  const pieces = [owner, actions, target, window].filter((entry): entry is string => Boolean(entry));
  return pieces.length ? pieces.join(' ') : null;
}

function buildPotentialImpact({
  scenario,
  strategyName,
  dominantRiskDriver,
  revenueDeltaPct,
  marginDeltaBps,
  downsideProbability,
  topSkuShare,
  topCityShare,
  pending = false,
}: {
  scenario: ScenarioContext;
  strategyName: string;
  dominantRiskDriver: string;
  revenueDeltaPct: number | null;
  marginDeltaBps: number | null;
  downsideProbability: number | null;
  topSkuShare: number | null;
  topCityShare: number | null;
  pending?: boolean;
}): string {
  if (pending) {
    if (scenario.triggerLabel === 'strategy validation') {
      if (dominantRiskDriver) {
        return `The model is testing whether ${scenario.triggerSubject} still holds under the requested business stress. Baseline signals suggest downside may still be amplified by ${dominantRiskDriver}, so the completed run will confirm whether the recommendation still wins.`;
      }
      return `The model is testing whether ${scenario.triggerSubject} still holds under the requested business stress. The completed deterministic run will confirm whether the recommendation remains the best option.`;
    }
    if (scenario.triggerLabel === 'recovery plan') {
      if (dominantRiskDriver) {
        return `The model is comparing recovery options against the current business structure. Baseline signals suggest recovery performance may still be constrained by ${dominantRiskDriver}, but the completed deterministic run will confirm the strongest recovery path.`;
      }
      if (topSkuShare !== null && topSkuShare >= 20) {
        return `The model is comparing recovery options against the current business structure. Baseline product concentration is already elevated at ${asPercent(topSkuShare, 2)}, so the completed run will show which recovery path best reduces concentration-led downside.`;
      }
      return 'The model is comparing recovery options against the current business structure. The completed deterministic run will identify the strongest recovery path.';
    }
    if (dominantRiskDriver) {
      return `${scenario.queuedCause} Baseline signals suggest the final downside may be amplified by ${dominantRiskDriver}, but the completed deterministic run will confirm that.`;
    }
    if (topSkuShare !== null && topSkuShare >= 20) {
      return `${scenario.queuedCause} Baseline product concentration is already elevated at ${asPercent(topSkuShare, 2)}, so the completed run will show whether concentration amplifies downside.`;
    }
    return `${scenario.queuedCause} The completed deterministic run will confirm the final downside and the best mitigation path.`;
  }

  const sentences: string[] = [];
  const revenueText = asPercent(revenueDeltaPct, 2);
  const downsideText = asPercent(downsideProbability, 1);
  const lowRisk = downsideProbability !== null && downsideProbability <= 0.05;
  const elevatedRisk = downsideProbability !== null && downsideProbability > 0.05;

  if (scenario.triggerLabel === 'recovery plan') {
    if (strategyName && (revenueText || marginDeltaBps !== null)) {
      let lead = `${strategyName} is projected to strengthen the recovery path`;
      if (revenueText) {
        lead = `${lead} with about ${revenueText} revenue upside`;
      }
      if (marginDeltaBps !== null) {
        lead = `${lead}${revenueText ? ' and' : ' with'} roughly ${marginDeltaBps.toFixed(0)} BPS of margin improvement`;
      }
      sentences.push(`${lead}.`);
    }
    if (dominantRiskDriver) {
      sentences.push(`${dominantRiskDriver} remains the main structural constraint on recovery, so the best plan is the one that reduces that dependency first.`);
    } else if (topSkuShare !== null && topSkuShare >= 20) {
      sentences.push(`Top SKU concentration remains elevated at ${asPercent(topSkuShare, 2)}, so the recovery path should stay diversification-led.`);
    }
    return sentences.join(' ').trim();
  }

  if (scenario.triggerLabel === 'strategy validation') {
    const strategyStillWins =
      strategyName && scenario.triggerSubject && strategyName.toLowerCase() === scenario.triggerSubject.toLowerCase();
    if (strategyStillWins) {
      let lead = `${scenario.triggerSubject} still holds under the tested scenario`;
      if (revenueText) {
        lead = `${lead} and is projected to improve revenue by ${revenueText}`;
      }
      if (marginDeltaBps !== null) {
        lead = `${lead}${revenueText ? ' with' : ' and'} about ${marginDeltaBps.toFixed(0)} BPS of margin improvement`;
      }
      sentences.push(`${lead}.`);
    } else if (strategyName) {
      let lead = `${scenario.triggerSubject} no longer ranks first under the tested scenario`;
      if (revenueText) {
        lead = `${lead}; ${strategyName} is now projected to improve revenue by ${revenueText}`;
      } else {
        lead = `${lead}; ${strategyName} is now the stronger option`;
      }
      if (marginDeltaBps !== null) {
        lead = `${lead} with about ${marginDeltaBps.toFixed(0)} BPS of margin improvement`;
      }
      sentences.push(`${lead}.`);
    }
    if (dominantRiskDriver) {
      sentences.push(`${dominantRiskDriver} remains the structural amplifier of downside, so the tested strategy should be judged on how well it reduces that weakness.`);
    }
    return sentences.join(' ').trim();
  }

  if (elevatedRisk) {
    let lead = `${prettifyAssistantText(scenario.triggerSubject)} leaves downside elevated at ${downsideText}`;
    if (strategyName && revenueText) {
      lead = `${lead}. ${strategyName} is projected to recover about ${revenueText} of revenue`;
      if (marginDeltaBps !== null) {
        lead = `${lead} and roughly ${marginDeltaBps.toFixed(0)} BPS of margin`;
      }
      lead = `${lead}.`;
    } else {
      lead = `${lead}.`;
    }
    sentences.push(lead);
  } else if (lowRisk) {
    let lead = `Near-term downside from ${prettifyAssistantText(scenario.triggerSubject)} remains low`;
    if (strategyName && revenueText) {
      lead = `${lead}, while ${strategyName} is projected to improve revenue by ${revenueText}`;
      if (marginDeltaBps !== null) {
        lead = `${lead} and margin by about ${marginDeltaBps.toFixed(0)} BPS`;
      }
    }
    sentences.push(`${lead}.`);
  } else if (revenueText || marginDeltaBps !== null) {
    let lead = strategyName
      ? `${strategyName} is projected to strengthen the business`
      : 'The leading scenario result is projected to improve performance';
    if (revenueText) {
      lead = `${lead} with about ${revenueText} revenue upside`;
    }
    if (marginDeltaBps !== null) {
      lead = `${lead}${revenueText ? ' and' : ' with'} roughly ${marginDeltaBps.toFixed(0)} BPS of margin improvement`;
    }
    sentences.push(`${lead}.`);
  }

  if (dominantRiskDriver) {
    if (elevatedRisk) {
      sentences.push(`${dominantRiskDriver} is still amplifying the downside, so the scenario does not stay isolated to ${prettifyAssistantText(scenario.triggerSubject)} alone.`);
    } else if (lowRisk) {
      sentences.push(`${dominantRiskDriver} remains a structural weakness, so this is still a proactive resilience move rather than a short-term reaction.`);
    } else {
      sentences.push(`${dominantRiskDriver} remains the clearest structural amplifier of this scenario.`);
    }
  } else if (topSkuShare !== null && topSkuShare >= 20) {
    if (elevatedRisk) {
      sentences.push(`Top SKU concentration remains elevated at ${asPercent(topSkuShare, 2)}, which is amplifying downside under this scenario.`);
    } else {
      sentences.push(`Top SKU concentration remains elevated at ${asPercent(topSkuShare, 2)}, so resilience still depends on diversification.`);
    }
  } else if (topCityShare !== null && topCityShare >= 20) {
    sentences.push(`Revenue concentration in the top market remains high at ${asPercent(topCityShare, 2)}, so execution should stay diversification-led.`);
  }

  return sentences.join(' ').trim();
}

function buildConfidenceInterpretation(
  label: string,
  confidenceScore: number | null,
  coverage: AssistantDataCoverageMeta | undefined,
  pending = false,
): string {
  if (pending) {
    return 'Confidence will be finalized after the queued deterministic simulation completes.';
  }
  const days = asNumber(coverage?.days);
  const formattedScore = asPercent(confidenceScore, 1);
  if (label === 'high') {
    return days !== null
      ? `High confidence because the recommendation is supported by ${days.toFixed(0)} days of live business history and consistent deterministic signals.`
      : 'High confidence because the deterministic signals are stable across the current evidence.';
  }
  if (label === 'medium') {
    return days !== null
      ? `Medium confidence because the signal is useful and has been calibrated against ${days.toFixed(0)} days of history.`
      : formattedScore
        ? `Medium confidence because the recommendation has a modeled support level of ${formattedScore}.`
        : 'Medium confidence because the recommendation is directionally useful but should still be pressure-tested.';
  }
  return 'Guarded confidence because the current evidence supports a directional move but not a higher-certainty decision.';
}

function buildDecisionPriority(
  base: AskResilyticsResponse | null,
  dominantRiskDriver: string,
  downsideProbability: number | null,
  pending = false,
  scenario?: ScenarioContext,
): string {
  const metrics = (base?.supporting_metrics || {}) as Record<string, unknown>;
  const topSkuShare = asNumber(metrics.top1_sku_share_percent);
  const businessHealthScore = asNumber(metrics.business_health_score);
  if (pending) {
    return `Medium - the ${scenario?.triggerLabel || 'scenario'} simulation is already running, so wait for the computed result before committing execution.`;
  }
  if (downsideProbability !== null && downsideProbability >= 0.35) {
    return `High - downside remains elevated at ${asPercent(downsideProbability, 1)}, so this decision should be prioritized now.`;
  }
  if (topSkuShare !== null && topSkuShare >= 25) {
    return `High - SKU concentration is ${asPercent(topSkuShare, 2)}, so dependency risk should be reduced before the next major move.`;
  }
  if (businessHealthScore !== null && businessHealthScore < 60 && dominantRiskDriver) {
    return `High - ${dominantRiskDriver} is already constraining performance, and the business health score is ${businessHealthScore.toFixed(2)}.`;
  }
  if (businessHealthScore !== null && businessHealthScore < 60) {
    return `High - business health score is ${businessHealthScore.toFixed(2)}, so this decision should be prioritized now.`;
  }
  if (dominantRiskDriver) {
    return `Medium - ${dominantRiskDriver} is the clearest deterministic pressure and should be addressed next.`;
  }
  return base?.decision_priority || 'Medium - the recommendation is decision-useful and should be validated before execution.';
}

function buildRecommendedNextStep(
  strategyName: string,
  result: ScenarioRunResult | ShockResult,
  pending = false,
  scenario?: ScenarioContext,
): AssistantRecommendedNextStep {
  if (pending) {
    return 'shock_run_id' in result && result.shock_run_id
      ? {
          label: 'Open Shock Simulator',
          path: '/dashboard/shock-simulator',
          reason: `Review the queued ${scenario?.triggerLabel || 'shock'} setup and wait for the deterministic result before committing to a mitigation move.`,
        }
      : scenario?.triggerLabel === 'strategy validation'
        ? {
            label: 'Open Decision Scenarios',
            path: '/dashboard/decision-scenarios',
            reason: `Review the queued validation run for ${scenario.triggerSubject} and compare deterministic outcomes once the run completes.`,
          }
      : scenario?.triggerLabel === 'recovery plan'
        ? {
            label: 'Open Decision Scenarios',
            path: '/dashboard/decision-scenarios',
            reason: 'Review the queued recovery plan simulation and compare deterministic recovery options once the run completes.',
          }
        : scenario?.triggerLabel === 'downside scenario'
          ? {
              label: 'Open Decision Scenarios',
              path: '/dashboard/decision-scenarios',
              reason: 'Review the queued scenario and compare deterministic outcomes once the run completes.',
            }
      : {
          label: 'Open Decision Scenarios',
          path: '/dashboard/decision-scenarios',
          reason: `Review the queued ${scenario?.triggerLabel || 'scenario'} and compare deterministic outcomes once the run completes.`,
        };
  }

  return {
    label: 'Open Decision Scenarios',
    path: '/dashboard/decision-scenarios',
    reason: strategyName
      ? `Open Decision Scenarios to compare ${strategyName} against the next best deterministic options before committing execution.`
      : 'Open Decision Scenarios to compare the completed deterministic options before committing execution.',
  };
}

function buildExpectedOutcome({
  confidenceScore,
  strategyScore,
  probabilityOfSuccess,
  revenueRecoveryPct,
  marginRecoveryBps,
  riskReductionScore,
  mitigation,
}: {
  confidenceScore: number | null;
  strategyScore: number | null;
  probabilityOfSuccess: number | null;
  revenueRecoveryPct: number | null;
  marginRecoveryBps: number | null;
  riskReductionScore: number | null;
  mitigation: string | null;
}): Record<string, unknown> {
  return compactRecord({
    confidence: asPercent(confidenceScore, 1),
    strategy_score: asFixed(strategyScore, 2),
    probability_of_success: asPercent(probabilityOfSuccess, 1),
    expected_revenue_recovery_pct: asPercent(revenueRecoveryPct, 2),
    expected_margin_recovery_bps: marginRecoveryBps !== null ? `${marginRecoveryBps.toFixed(0)} BPS` : null,
    risk_reduction_score: asFixed(riskReductionScore, 2),
    mitigation,
  });
}

function buildImpactRecord({
  revenueDeltaPct,
  marginDeltaBps,
  downsideProbability,
  topSkuShare,
  topCityShare,
  pending = false,
}: {
  revenueDeltaPct: number | null;
  marginDeltaBps: number | null;
  downsideProbability: number | null;
  topSkuShare: number | null;
  topCityShare: number | null;
  pending?: boolean;
}): Record<string, unknown> {
  return compactRecord({
    simulation_status: pending ? 'Queued' : 'Completed',
    projected_revenue_delta_pct: asPercent(revenueDeltaPct, 2),
    projected_margin_delta_bps: marginDeltaBps !== null ? `${marginDeltaBps.toFixed(0)} BPS` : null,
    downside_probability: asPercent(downsideProbability, 1),
    top1_sku_share_percent: asPercent(topSkuShare, 2),
    top_city_share_percent: asPercent(topCityShare, 2),
  });
}

function buildNarrative(
  keyFinding: string,
  strategicInsight: string,
  potentialImpact: string,
  nextStep: AssistantRecommendedNextStep,
  confidenceInterpretation: string,
): string {
  const normalizeSentence = (value: string): string => {
    const normalized = prettifyAssistantText(String(value || '').trim());
    if (!normalized) {
      return '';
    }
    const withCapital = normalized.charAt(0).toUpperCase() + normalized.slice(1);
    return /[.!?]$/.test(withCapital) ? withCapital : `${withCapital}.`;
  };

  const pieces = [
    normalizeSentence(keyFinding),
    normalizeSentence(strategicInsight),
    normalizeSentence(potentialImpact),
    normalizeSentence(String(nextStep.reason || '')),
  ].filter(Boolean);

  const unique: string[] = [];
  const seen = new Set<string>();
  for (const piece of pieces) {
    const key = piece.toLowerCase();
    if (seen.has(key)) {
      continue;
    }
    seen.add(key);
    unique.push(piece);
  }

  const includeConfidence = !String(confidenceInterpretation || '').toLowerCase().includes('days of');
  if (includeConfidence) {
    const confidenceSentence = normalizeSentence(confidenceInterpretation);
    if (confidenceSentence) {
      unique.push(confidenceSentence);
    }
  }

  return trimWords(unique.join(' '), 85);
}

function buildQueuedFollowUps(scenario: ScenarioContext): string[] {
  if (scenario.triggerLabel === 'strategy validation') {
    return [
      'Do you want to review the current scenario setup while the strategy test completes?',
      'Should we prepare the side-by-side strategy comparison for the completed result?',
      'Do you want to inspect the structural risks this recommendation is meant to reduce?',
    ];
  }
  if (scenario.triggerLabel === 'recovery plan') {
    return [
      'Do you want to review the current recovery plan assumptions while the run completes?',
      'Should we prepare the recovery strategy comparison view for the completed result?',
      'Do you want to inspect the structural risks that the recovery plan needs to reduce?',
    ];
  }
  return [
    `Do you want to review the current ${scenario.modulePhrase} setup while the run completes?`,
    'Should we prepare the strategy comparison view for the completed result?',
    'Do you want to inspect the baseline structural risks behind this scenario while the model runs?',
  ];
}

function buildCompletedFollowUps(scenario?: ScenarioContext): string[] {
  if (scenario?.triggerLabel === 'strategy validation') {
    return [
      'Would you like to compare the strategy ranking before and after the simulation?',
      'Do you want to test the recommendation against a more severe downside case?',
      'Should we turn the winning strategy into an execution plan next?',
    ];
  }
  if (scenario?.triggerLabel === 'recovery plan') {
    return [
      'Would you like to compare the top recovery strategies side by side?',
      'Do you want to stress-test the recommended recovery plan against another downside scenario?',
      'Should we prioritize revenue recovery or concentration reduction first?',
    ];
  }
  return [
    'Would you like to compare the top strategies side by side?',
    'Do you want to test the recommendation against another downside scenario?',
    'Should we prioritize revenue recovery or risk reduction first?',
  ];
}

function queueFallback(
  queuedResponse: AskResilyticsResponse,
  completedDecision: ScenarioRunResult | ShockResult,
): ExecutiveDecisionPayload {
  const queuedMeta = queuedResponse as AskResilyticsResponse & { meta?: { question?: string } };
  const queuedFollowUpMode = followUpModeFromResponse(queuedResponse);
  const queuedActiveRecommendation = activeRecommendation(queuedResponse);
  const scenario = scenarioContextFromQuestion(
    queuedResponse.question || completedDecision.question || queuedMeta.meta?.question,
    queuedActiveRecommendation,
    queuedFollowUpMode,
  );
  const dominantRiskDriver = dominantDriver(queuedResponse);
  const topSkuShare = asNumber((queuedResponse.supporting_metrics || {}).top1_sku_share_percent);
  const topCityShare = asNumber((queuedResponse.supporting_metrics || {}).top_city_share_percent);
  const nextStep = buildRecommendedNextStep('', completedDecision, true, scenario);
  const keyFinding = scenario.queuedKeyFinding;
  const potentialImpact = buildPotentialImpact({
    scenario,
    strategyName: '',
    dominantRiskDriver,
    revenueDeltaPct: null,
    marginDeltaBps: null,
    downsideProbability: null,
    topSkuShare,
    topCityShare,
    pending: true,
  });
  const confidenceInterpretation = buildConfidenceInterpretation('queued', null, queuedResponse.data_coverage, true);
  const strategicInsight =
    scenario.triggerLabel === 'strategy validation'
      ? dominantRiskDriver
        ? `This queued run will show whether ${scenario.triggerSubject} still improves resilience if downside is amplified by ${dominantRiskDriver}.`
        : `This queued run will confirm whether ${scenario.triggerSubject} remains the strongest deterministic option under the requested business stress.`
      : scenario.triggerLabel === 'recovery plan'
      ? dominantRiskDriver
        ? `This queued run will compare recovery options against the current business structure and show whether ${dominantRiskDriver} is the main constraint on recovery.`
        : 'This queued run will compare recovery options against the current business structure before the final recommendation is issued.'
      : dominantRiskDriver
        ? `This queued run will show whether ${prettifyAssistantText(scenario.triggerSubject)} stays a direct operating problem or is amplified by ${dominantRiskDriver}.`
        : `This queued run will show how ${prettifyAssistantText(scenario.triggerSubject)} propagates through the current business structure before the final recommendation is issued.`;
  const mainDrivers = cleanAssistantDrivers(
    dominantRiskDriver
      ? [dominantRiskDriver, ...concentrationDrivers(queuedResponse)]
      : [scenario.queuedDriverLabel, ...concentrationDrivers(queuedResponse)],
  );

  return {
    ...queuedResponse,
    ...completedDecision,
    job_status: 'queued',
    status: 'queued',
    key_finding: keyFinding,
    problem: keyFinding,
    cause: scenario.queuedCause,
    main_drivers: mainDrivers,
    potential_impact: potentialImpact,
    strategic_insight: strategicInsight,
    decision_priority: buildDecisionPriority(queuedResponse, dominantRiskDriver, null, true, scenario),
    confidence_level: 'queued',
    confidence: { ...(queuedResponse.confidence || {}), label: 'queued' },
    confidence_interpretation: confidenceInterpretation,
    recommended_next_step: nextStep,
    recommended_decision: 'Wait for the completed simulation result before finalizing the mitigation decision.',
    narrative: buildNarrative(
      keyFinding,
      strategicInsight,
      potentialImpact,
      nextStep,
      confidenceInterpretation,
    ),
    impact: buildImpactRecord({
      revenueDeltaPct: null,
      marginDeltaBps: null,
      downsideProbability: null,
      topSkuShare,
      topCityShare,
      pending: true,
    }),
    expected_outcome: {
      result_url: queuedResponse.expected_outcome?.result_url || null,
      status_url: queuedResponse.expected_outcome?.status_url || null,
      scenario_run_id: queuedResponse.scenario_run_id || null,
      shock_run_id: queuedResponse.shock_run_id || null,
    },
    data_coverage: {
      ...(queuedResponse.data_coverage || {}),
      last_calculated_at: formatDate(queuedResponse.data_coverage?.last_calculated_at) || queuedResponse.data_coverage?.last_calculated_at,
    },
    follow_up_questions: buildQueuedFollowUps(scenario),
  };
}

function decorateCompletedDecision(
  completedDecision: ScenarioRunResult | ShockResult,
  queuedResponse: AskResilyticsResponse | null,
): ExecutiveDecisionPayload {
  const queuedMeta = queuedResponse as (AskResilyticsResponse & { meta?: { question?: string } }) | null;
  const queuedFollowUpMode = followUpModeFromResponse(queuedResponse);
  const queuedActiveRecommendation = activeRecommendation(queuedResponse);
  const scenario = scenarioContextFromQuestion(
    completedDecision.question || queuedResponse?.question || queuedMeta?.meta?.question,
    queuedActiveRecommendation,
    queuedFollowUpMode,
  );
  const isShockResult = 'ranked_strategies' in completedDecision;
  const leadingShock = isShockResult ? leadingShockStrategy(completedDecision as ShockResult) : null;
  const leadingScenario = isShockResult ? null : leadingScenarioOption(completedDecision as ScenarioRunResult);
  const strategyName = isShockResult
    ? strategyNameFromShock(completedDecision as ShockResult)
    : strategyNameFromScenario(completedDecision as ScenarioRunResult);
  const dominantRiskDriver = dominantDriver(queuedResponse);
  const metrics = (queuedResponse?.supporting_metrics || {}) as Record<string, unknown>;
  const topSkuShare = asNumber(metrics.top1_sku_share_percent);
  const topCityShare = asNumber(metrics.top_city_share_percent);
  const confidenceScore = isShockResult
    ? asNumber(leadingShock?.confidence_score)
    : asNumber(leadingScenario?.confidence);
  const probabilityOfSuccess = isShockResult ? asNumber(leadingShock?.probability_of_success) : null;
  const revenueDeltaPct = isShockResult
    ? asNumber(leadingShock?.expected_revenue_recovery_pct)
    : asNumber(leadingScenario?.projected_revenue_delta_pct);
  const marginDeltaBps = isShockResult
    ? asNumber(leadingShock?.expected_margin_recovery_bps)
    : asNumber(leadingScenario?.projected_margin_delta_bps);
  const downsideProbability = isShockResult
    ? asNumber((leadingShock?.risk_profile || {}).downside_probability) ??
      asNumber((completedDecision as ShockResult).revenue_distribution?.downside_probability)
    : asNumber((leadingScenario?.risk_delta || {}).downside_probability);
  const strategyScore = isShockResult
    ? asNumber(leadingShock?.strategy_score)
    : asNumber(leadingScenario?.strategy_score);
  const riskReductionScore = isShockResult ? asNumber(leadingShock?.risk_reduction_score) : asNumber((leadingScenario?.risk_delta || {}).delta_rrs);
  const mitigation = isShockResult
    ? formatMitigation(leadingShock?.recommended_mitigation)
    : formatMitigation(leadingScenario?.recommended_mitigation);
  const label = confidenceLabel(confidenceScore, queuedResponse?.confidence_level || 'medium');
  const mainDrivers = cleanAssistantDrivers([
    dominantRiskDriver,
    ...concentrationDrivers(queuedResponse),
    strategyName ? `${strategyName} offers the strongest deterministic improvement path` : '',
  ]);
  const keyFinding =
    scenario.triggerLabel === 'strategy validation' && strategyName
      ? queuedActiveRecommendation && strategyName.toLowerCase() === queuedActiveRecommendation.toLowerCase()
        ? `${strategyName} still holds under the tested scenario.`
        : `${strategyName} becomes the strongest strategy under the tested scenario.`
      : scenario.triggerLabel === 'recovery plan' && strategyName
      ? `The best current recovery option is ${strategyName}.`
      : downsideProbability !== null
        ? downsideProbability > 0.05
          ? scenario.completedKeyFinding
          : `${prettifyAssistantText(scenario.triggerSubject)} produces a manageable downside profile under the completed deterministic run.`
        : strategyName
          ? `The best current strategy after the completed ${scenario.triggerLabel} run is ${strategyName}.`
          : 'The completed scenario now provides a ranked deterministic recommendation.';
  const cause =
    scenario.triggerLabel === 'strategy validation' && dominantRiskDriver
      ? `${scenario.triggerSubject} is being stress-tested against a business still amplified by ${dominantRiskDriver}, so the scenario is checking whether the recommendation remains the best way to reduce that weakness.`
      : scenario.triggerLabel === 'recovery plan' && dominantRiskDriver
      ? `The recovery options were evaluated against a business still amplified by ${dominantRiskDriver}, so the best plan is the one that reduces that structural dependency first.`
      : dominantRiskDriver
        ? `${prettifyAssistantText(scenario.triggerSubject)} ultimately concentrates downside through ${dominantRiskDriver}, so the risk does not stay isolated to the original trigger alone.`
        : `The completed ${prettifyAssistantText(scenario.triggerLabel)} run compared the live business profile against the current mitigation tradeoffs.`;
  const potentialImpact = buildPotentialImpact({
    scenario,
    strategyName,
    dominantRiskDriver,
    revenueDeltaPct,
    marginDeltaBps,
    downsideProbability,
    topSkuShare,
    topCityShare,
  });
  const strategicInsight =
    scenario.triggerLabel === 'strategy validation' && strategyName && dominantRiskDriver
      ? queuedActiveRecommendation && strategyName.toLowerCase() === queuedActiveRecommendation.toLowerCase()
        ? `${strategyName} still ranks first because ${dominantRiskDriver} remains the main structural weakness and the recommendation continues to reduce that risk better than the alternatives.`
        : `${strategyName} overtakes ${scenario.triggerSubject} under the tested scenario because ${dominantRiskDriver} becomes the main structural amplifier of downside.`
      : scenario.triggerLabel === 'recovery plan' && strategyName && dominantRiskDriver
      ? `${strategyName} is the strongest recovery option because ${dominantRiskDriver} remains the main structural constraint on performance.`
      : strategyName && dominantRiskDriver
        ? `Even though the trigger is ${prettifyAssistantText(scenario.triggerSubject)}, the deterministic model shows that ${dominantRiskDriver} is the main structural amplifier of downside, so ${strategyName} is the strongest mitigation.`
        : strategyName
          ? `${strategyName} currently offers the best deterministic tradeoff between performance improvement and resilience.`
          : queuedResponse?.strategic_insight || 'The completed scenario now provides a decision-ready recommendation.';
  const nextStep = buildRecommendedNextStep(strategyName, completedDecision, false, scenario);
  const confidenceInterpretation = buildConfidenceInterpretation(label, confidenceScore, queuedResponse?.data_coverage, false);
  const decisionPriority = buildDecisionPriority(queuedResponse, dominantRiskDriver, downsideProbability, false, scenario);
  const expectedOutcome = buildExpectedOutcome({
    confidenceScore,
    strategyScore,
    probabilityOfSuccess,
    revenueRecoveryPct: revenueDeltaPct,
    marginRecoveryBps: marginDeltaBps,
    riskReductionScore,
    mitigation,
  });
  const resolvedRecommendation =
    strategyName ||
    (typeof completedDecision.recommended_decision === 'string'
      ? completedDecision.recommended_decision
      : typeof queuedResponse?.recommended_decision === 'string'
        ? queuedResponse.recommended_decision
        : '');
  const impactRecord = buildImpactRecord({
    revenueDeltaPct,
    marginDeltaBps,
    downsideProbability,
    topSkuShare,
    topCityShare,
  });
  const assumptions = buildActiveAssumptions(
    queuedResponse,
    {
      question: completedDecision.question || queuedResponse?.question || queuedMeta?.meta?.question || null,
      key_finding: keyFinding,
      main_drivers: mainDrivers,
      potential_impact: potentialImpact,
      strategic_insight: strategicInsight,
      decision_priority: decisionPriority,
      confidence_level: label,
      confidence_interpretation: confidenceInterpretation,
      recommended_next_step: nextStep,
      cause,
      recommended_decision: resolvedRecommendation,
      expected_outcome: expectedOutcome,
      supporting_metrics: queuedResponse?.supporting_metrics || {},
      impact: impactRecord,
      data_coverage: {
        ...(queuedResponse?.data_coverage || {}),
        last_calculated_at: formatDate(queuedResponse?.data_coverage?.last_calculated_at) || queuedResponse?.data_coverage?.last_calculated_at,
      },
    },
    resolvedRecommendation,
    mainDrivers[0] || dominantRiskDriver || '',
  );

  return {
    ...(queuedResponse || {}),
    ...completedDecision,
    status: 'completed',
    job_status: 'completed',
    key_finding: keyFinding,
    problem: keyFinding,
    cause,
    main_drivers: mainDrivers,
    potential_impact: potentialImpact,
    strategic_insight: strategicInsight,
    decision_priority: decisionPriority,
    confidence_level: label,
    confidence: {
      ...(queuedResponse?.confidence || {}),
      label,
    },
    confidence_interpretation: confidenceInterpretation,
    data_coverage: {
      ...(queuedResponse?.data_coverage || {}),
      last_calculated_at: formatDate(queuedResponse?.data_coverage?.last_calculated_at) || queuedResponse?.data_coverage?.last_calculated_at,
    },
    recommended_next_step: nextStep,
    recommended_decision: resolvedRecommendation,
    impact: impactRecord,
    expected_outcome: expectedOutcome,
    narrative: buildNarrative(keyFinding, strategicInsight, potentialImpact, nextStep, confidenceInterpretation),
    follow_up_questions: buildCompletedFollowUps(scenario),
    assumptions,
  };
}

export function mergeAssistantDecision(
  queuedResponse: AskResilyticsResponse | null,
  completedDecision: ScenarioRunResult | ShockResult | null,
  activeJobId: string | null,
): AssistantDecisionPayload | null {
  if (queuedResponse) {
    const queuedJobId = typeof queuedResponse.job_id === 'string' ? queuedResponse.job_id : null;
    if (completedDecision && activeJobId && queuedJobId === activeJobId) {
      return String(completedDecision.status || '').toLowerCase() === 'completed'
        ? decorateCompletedDecision(completedDecision, queuedResponse)
        : queueFallback(queuedResponse, completedDecision);
    }
    return queuedResponse;
  }
  if (!completedDecision) {
    return null;
  }
  return String(completedDecision.status || '').toLowerCase() === 'completed'
    ? decorateCompletedDecision(completedDecision, null)
    : completedDecision;
}
