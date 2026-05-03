/**
 * Shared async response contract for the Ask Resilytics assistant.
 *
 * This file is the front-end mirror of
 * ``backend/app/services/assistant/contracts/async_response.py``. The two
 * modules MUST be kept in lock-step so queued / completed / failed responses
 * shape identically whether they are produced by the synchronous backend
 * narration or rebuilt from a deterministic completion that arrives
 * out-of-band via the job poller.
 *
 * Design rules enforced here:
 *  - All deterministic numbers are passed through untouched.
 *  - Low-risk language is gated behind downside_probability_3m <= 0.05.
 *  - Queued responses must echo the user's original business trigger
 *    (churn, revenue decline, etc.) instead of leading with baseline
 *    structural risk.
 *  - Completed responses include an explicit causal-bridge sentence when
 *    the dominant deterministic driver differs from the user's trigger.
 *  - Follow-up question sets are pairwise disjoint across queued /
 *    completed / failed.
 */

export type ResultState = 'queued' | 'completed' | 'failed';

export const LOW_RISK_DOWNSIDE_THRESHOLD = 0.05;

export const LOW_RISK_PHRASES: ReadonlyArray<string> = [
  'immediate downside is contained',
  'downside is contained',
  'near-term downside remains low',
  'manageable downside profile',
  'manageable downside',
  'remains low',
];

export const METRIC_DRIVER_SUFFIXES: ReadonlyArray<string> = [
  ' score',
  ' index',
  ' probability',
  ' signal',
];

export const METRIC_DRIVER_BLOCKLIST: ReadonlySet<string> = new Set([
  'business health score',
  'composite intelligence score',
]);

export interface ScenarioTrigger {
  /** Canonical short tag used for branching. */
  label: string;
  /** Human-friendly noun phrase used directly in narration sentences. */
  subject: string;
  /** Magnitude captured from the question, e.g. "10%". Empty string if absent. */
  percentageText: string;
  modulePhrase: 'shock' | 'scenario';
  sourceQuestion: string;
  isSpecific: boolean;
  descriptor: string;
}

function normalize(text: string | null | undefined): string {
  return String(text || '').replace(/\s+/g, ' ').trim().toLowerCase();
}

function buildTrigger(
  label: string,
  subject: string,
  modulePhrase: 'shock' | 'scenario',
  percentageText: string,
  sourceQuestion: string,
): ScenarioTrigger {
  const isSpecific = label !== 'downside scenario';
  const descriptor = percentageText && isSpecific ? `${percentageText} ${label}` : label;
  return {
    label,
    subject,
    percentageText,
    modulePhrase,
    sourceQuestion,
    isSpecific,
    descriptor,
  };
}

export function scenarioFromQuestion(
  question: string | null | undefined,
  options?: { activeRecommendation?: string | null; followUpMode?: string | null },
): ScenarioTrigger {
  const normalized = normalize(question);
  const percentMatch = normalized.match(/(\d+(?:\.\d+)?)\s*%/);
  const percentageText = percentMatch ? `${percentMatch[1]}%` : '';
  const active = String(options?.activeRecommendation || '').trim();
  const mode = String(options?.followUpMode || '').trim();

  if (mode === 'simulate_recommendation' && active) {
    return buildTrigger('strategy validation', active, 'scenario', percentageText, normalized);
  }
  if (
    normalized.includes('recovery plan') ||
    (normalized.includes('recovery') && /(simulation|scenario|plan)/.test(normalized))
  ) {
    return buildTrigger('recovery plan', 'the recommended recovery plan', 'scenario', percentageText, normalized);
  }
  if (normalized.includes('customer churn') || /\bchurn\b/.test(normalized)) {
    return buildTrigger('customer churn', 'customer churn', 'shock', percentageText, normalized);
  }
  if (normalized.includes('revenue') && /(drop|decline|falls|down)/.test(normalized)) {
    return buildTrigger('revenue decline', 'revenue decline', 'shock', percentageText, normalized);
  }
  if (normalized.includes('cost') && /(increase|rise|up)/.test(normalized)) {
    return buildTrigger('cost increase', 'cost increase', 'scenario', percentageText, normalized);
  }
  if (
    normalized.includes('major customer') ||
    normalized.includes('lost customer') ||
    normalized.includes('lose customer')
  ) {
    return buildTrigger('major customer loss', 'major customer loss', 'scenario', percentageText, normalized);
  }
  if (normalized.includes('price')) {
    return buildTrigger('price change', 'price change', 'scenario', percentageText, normalized);
  }
  return buildTrigger('downside scenario', 'the requested downside scenario', 'scenario', percentageText, normalized);
}

export function resolveResultState(response: Record<string, unknown> | null | undefined): ResultState {
  if (!response) {
    return 'completed';
  }
  const explicit = String((response as { result_state?: unknown }).result_state || '')
    .trim()
    .toLowerCase();
  if (explicit === 'queued' || explicit === 'completed' || explicit === 'failed') {
    return explicit;
  }
  const impact = ((response as { impact?: Record<string, unknown> }).impact || {}) as Record<string, unknown>;
  const status = String(
    (response as { job_status?: unknown }).job_status ||
      (response as { status?: unknown }).status ||
      impact.job_status ||
      '',
  )
    .trim()
    .toLowerCase();
  if (status === 'failed' || status === 'error') {
    return 'failed';
  }
  if (status === 'queued' || status === 'running') {
    return 'queued';
  }
  // TODO(v2): drop legacy alias. confidence_level === 'queued' is a
  // deprecated way to signal job state; new producers must set
  // result_state / job_status instead.
  const legacy = String((response as { confidence_level?: unknown }).confidence_level || '')
    .trim()
    .toLowerCase();
  if (legacy === 'queued') {
    return 'queued';
  }
  return 'completed';
}

export function isLowRiskDownside(value: number | null | undefined): boolean {
  if (value === null || value === undefined) {
    return false;
  }
  const numeric = typeof value === 'number' ? value : Number(value);
  return Number.isFinite(numeric) && numeric <= LOW_RISK_DOWNSIDE_THRESHOLD;
}

function elevatedPhrase(downside: number | null | undefined): string {
  if (downside === null || downside === undefined) {
    return 'exposure remains elevated';
  }
  const numeric = typeof downside === 'number' ? downside : Number(downside);
  if (!Number.isFinite(numeric)) {
    return 'exposure remains elevated';
  }
  const pct = numeric <= 1 ? numeric * 100 : numeric;
  return `exposure remains elevated at ${pct.toFixed(1)}%`;
}

function escapeRegex(value: string): string {
  return value.replace(/[.*+?^${}()|[\]\\]/g, '\\$&');
}

export function forbidContainmentLanguage(
  text: string | null | undefined,
  downside: number | null | undefined,
): string {
  const normalized = String(text || '');
  if (!normalized || isLowRiskDownside(downside)) {
    return normalized;
  }
  const replacement = elevatedPhrase(downside);
  let cleaned = normalized;
  for (const phrase of LOW_RISK_PHRASES) {
    const regex = new RegExp(escapeRegex(phrase), 'gi');
    cleaned = cleaned.replace(regex, replacement);
  }
  return cleaned;
}

export function causalBridgeSentence(
  trigger: ScenarioTrigger,
  dominantDriver: string | null | undefined,
): string | null {
  const driver = String(dominantDriver || '').trim();
  if (!driver || !trigger.isSpecific) {
    return null;
  }
  if (normalize(driver) === normalize(trigger.subject)) {
    return null;
  }
  return `The ${trigger.subject} shock creates downside through ${driver}, so ${driver} becomes the main structural amplifier of loss.`;
}

export function stateFollowUps(state: ResultState, trigger: ScenarioTrigger): string[] {
  if (state === 'queued') {
    if (trigger.label === 'recovery plan') {
      return [
        'Do you want to review the current recovery plan assumptions while the run completes?',
        'Should we prepare the recovery strategy comparison view for the completed result?',
        'Do you want to inspect the structural risks the recovery plan needs to reduce?',
      ];
    }
    if (trigger.label === 'strategy validation') {
      return [
        'Do you want to review the current scenario setup while the strategy test completes?',
        'Should we prepare the side-by-side strategy comparison for the completed result?',
        'Do you want to inspect the structural risks this recommendation is meant to reduce?',
      ];
    }
    return [
      `Do you want to review the current ${trigger.modulePhrase} setup while the run completes?`,
      'Should we prepare the strategy comparison view for the completed result?',
      'Do you want to inspect the baseline structural risks behind this scenario while the model runs?',
    ];
  }
  if (state === 'completed') {
    if (trigger.label === 'recovery plan') {
      return [
        'Would you like to compare the top recovery strategies side by side?',
        'Do you want to test the recommended recovery plan against another downside scenario?',
        'Should we prioritize revenue recovery or concentration reduction first?',
      ];
    }
    return [
      'Would you like to compare the top strategies side by side?',
      'Do you want to test the recommendation against another downside scenario?',
      'Should we prioritize revenue recovery or risk reduction first?',
    ];
  }
  return [
    `Do you want to retry the ${trigger.label} simulation now?`,
    'Should we inspect the simulation setup before rerunning?',
    'Do you want to review baseline business health before retrying?',
  ];
}

export function queuedKeyFinding(trigger: ScenarioTrigger): string {
  if (trigger.label === 'recovery plan') {
    return 'The recovery plan simulation is queued.';
  }
  if (trigger.label === 'strategy validation') {
    return `The scenario simulation for ${trigger.subject} is queued.`;
  }
  if (trigger.percentageText && trigger.isSpecific) {
    return `The ${trigger.percentageText} ${trigger.label} simulation is queued.`;
  }
  if (trigger.isSpecific) {
    return `The ${trigger.label} simulation is queued.`;
  }
  return 'The requested deterministic simulation is queued.';
}

export function queuedCause(trigger: ScenarioTrigger): string {
  if (trigger.label === 'recovery plan') {
    return 'The model is comparing recovery options against the current business structure.';
  }
  if (trigger.label === 'strategy validation') {
    return `The model is testing whether ${trigger.subject} still holds under the requested business stress.`;
  }
  if (trigger.isSpecific) {
    const descriptor = trigger.descriptor;
    const article = /^[aeiou]/i.test(descriptor) ? 'an' : 'a';
    const anchor = trigger.percentageText ? `${article} ${descriptor} shock` : `the requested ${trigger.label} shock`;
    return `The model is testing how ${anchor} propagates through the current business structure.`;
  }
  return 'The deterministic simulation is running before the final recommendation is issued.';
}

export function queuedStrategicInsight(
  trigger: ScenarioTrigger,
  dominantDriver?: string | null,
): string {
  const driver = String(dominantDriver || '').trim();
  if (trigger.label === 'strategy validation') {
    if (driver) {
      return `This queued run will show whether ${trigger.subject} still improves resilience if downside is amplified by ${driver}.`;
    }
    return `This queued run will confirm whether ${trigger.subject} remains the strongest deterministic option under the requested business stress.`;
  }
  if (trigger.label === 'recovery plan') {
    if (driver) {
      return `This queued run will compare recovery options against the current business structure and show whether ${driver} is the main constraint on recovery.`;
    }
    return 'This queued run will compare recovery options against the current business structure before the final recommendation is issued.';
  }
  if (trigger.isSpecific) {
    if (driver) {
      return `This queued run will show whether ${trigger.subject} stays a direct operating problem or is amplified by ${driver}.`;
    }
    return `This queued run will show how ${trigger.subject} propagates through the current business structure before the final recommendation is issued.`;
  }
  return 'The final recommendation will be grounded in the completed deterministic simulation result.';
}

function triggerPressureLabel(trigger: ScenarioTrigger): string {
  if (!trigger.isSpecific) {
    return 'Scenario pressure under test';
  }
  if (trigger.label === 'recovery plan') {
    return 'Recovery pathway under evaluation';
  }
  if (trigger.label === 'strategy validation') {
    return 'Recommendation under validation';
  }
  const descriptor = trigger.descriptor
    .split(' ')
    .filter(Boolean)
    .map((token) => token.charAt(0).toUpperCase() + token.slice(1))
    .join(' ');
  return `${descriptor} pressure under test`;
}

export function queuedMainDrivers(
  trigger: ScenarioTrigger,
  options?: { dominantDriver?: string | null; concentrationDrivers?: string[] | null },
): string[] {
  const drivers: string[] = [];
  const pressure = triggerPressureLabel(trigger);
  if (pressure) {
    drivers.push(pressure);
  }
  const dominant = String(options?.dominantDriver || '').trim();
  if (dominant && !drivers.includes(dominant)) {
    drivers.push(dominant);
  }
  for (const entry of options?.concentrationDrivers || []) {
    const cleaned = String(entry || '').trim();
    if (cleaned && !drivers.includes(cleaned)) {
      drivers.push(cleaned);
    }
  }
  return drivers;
}

export function completedKeyFinding(
  trigger: ScenarioTrigger,
  options: { downsideProbability: number | null; strategyName?: string | null },
): string {
  const { downsideProbability, strategyName } = options;
  if (trigger.label === 'strategy validation' && strategyName) {
    return `${strategyName} has now been tested against the requested downside case.`;
  }
  if (trigger.label === 'recovery plan' && strategyName) {
    return `The best current recovery option is ${strategyName}.`;
  }
  const descriptor = trigger.descriptor;
  if (downsideProbability !== null && !isLowRiskDownside(downsideProbability)) {
    if (trigger.isSpecific) {
      const article = /^[aeiou]/i.test(descriptor) ? 'An' : 'A';
      return `${article} ${descriptor} shock creates material downside exposure.`;
    }
    return 'The completed deterministic run shows material downside exposure.';
  }
  if (downsideProbability !== null && isLowRiskDownside(downsideProbability)) {
    if (trigger.isSpecific) {
      const head = descriptor.charAt(0).toUpperCase() + descriptor.slice(1);
      return `${head} produces a low-risk downside profile under the completed deterministic run.`;
    }
    return 'The completed deterministic run shows a low-risk downside profile.';
  }
  if (strategyName) {
    return `The best current strategy after the completed ${trigger.label} run is ${strategyName}.`;
  }
  return 'The completed deterministic run now provides a ranked recommendation.';
}

export function failedKeyFinding(trigger: ScenarioTrigger): string {
  if (trigger.isSpecific) {
    return `The ${trigger.label} simulation did not complete.`;
  }
  return 'The requested simulation did not complete.';
}

export function failedRecommendedDecision(trigger: ScenarioTrigger): string {
  if (trigger.isSpecific) {
    return `Review the ${trigger.label} simulation setup, then retry the run before locking in any mitigation.`;
  }
  return 'Review the simulation setup, then retry the run before locking in any mitigation.';
}

export function failedStrategicInsight(_trigger: ScenarioTrigger): string {
  return 'No deterministic result is available, so no recommendation has been issued. Treat any prior queued narrative as setup context only.';
}

export function isMetricLikeLabel(label: unknown): boolean {
  const normalized = String(label || '').trim().toLowerCase().replace(/_/g, ' ');
  if (!normalized) {
    return false;
  }
  if (METRIC_DRIVER_BLOCKLIST.has(normalized)) {
    return true;
  }
  return METRIC_DRIVER_SUFFIXES.some((suffix) => normalized.endsWith(suffix));
}

export function filterStructuralDrivers(labels: ReadonlyArray<unknown> | null | undefined): string[] {
  if (!labels || !labels.length) {
    return [];
  }
  const cleaned: string[] = [];
  const seen = new Set<string>();
  for (const label of labels) {
    const text = String(label || '').trim();
    if (!text || isMetricLikeLabel(text)) {
      continue;
    }
    const key = text.toLowerCase();
    if (seen.has(key)) {
      continue;
    }
    seen.add(key);
    cleaned.push(text);
  }
  return cleaned;
}
