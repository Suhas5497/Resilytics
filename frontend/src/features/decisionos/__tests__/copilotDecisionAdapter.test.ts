import { describe, expect, it } from 'vitest';

import { mergeAssistantDecision } from '../copilotDecisionAdapter';
import {
  causalBridgeSentence,
  completedKeyFinding,
  failedKeyFinding,
  failedRecommendedDecision,
  filterStructuralDrivers,
  forbidContainmentLanguage,
  isLowRiskDownside,
  isMetricLikeLabel,
  resolveResultState,
  scenarioFromQuestion,
  stateFollowUps,
  queuedKeyFinding,
  queuedMainDrivers,
  LOW_RISK_DOWNSIDE_THRESHOLD,
} from '../asyncContract';
import type {
  AskResilyticsResponse,
  ScenarioRunResult,
  ShockResult,
} from '../types';

/**
 * Regression tests for the Ask Resilytics async response contract on the
 * front-end. These cover the queued / completed / failed result-state shaping
 * shared with the backend ``contracts/async_response.py`` module.
 *
 * Many of the integration tests below are expected to FAIL until
 * ``copilotDecisionAdapter.ts`` is updated in STEP 4 to route through the new
 * shared contract.
 */

// ---------------------------------------------------------------------------
// Pure module surface — should pass against the new asyncContract module.
// ---------------------------------------------------------------------------

describe('asyncContract.scenarioFromQuestion', () => {
  it('detects customer churn with a percentage magnitude', () => {
    const trigger = scenarioFromQuestion('What happens if customer churn rises 10%?');
    expect(trigger.label).toBe('customer churn');
    expect(trigger.percentageText).toBe('10%');
    expect(trigger.modulePhrase).toBe('shock');
    expect(trigger.isSpecific).toBe(true);
    expect(trigger.descriptor).toBe('10% customer churn');
  });

  it('detects revenue decline questions', () => {
    const trigger = scenarioFromQuestion('What happens if revenue drops 20%?');
    expect(trigger.label).toBe('revenue decline');
    expect(trigger.percentageText).toBe('20%');
  });

  it('routes simulate_recommendation mode to strategy validation', () => {
    const trigger = scenarioFromQuestion('Test the recommendation in a scenario simulation.', {
      activeRecommendation: 'Mitigation: SKU Diversification Program',
      followUpMode: 'simulate_recommendation',
    });
    expect(trigger.label).toBe('strategy validation');
    expect(trigger.subject).toBe('Mitigation: SKU Diversification Program');
  });

  it('falls back to a generic non-specific trigger', () => {
    const trigger = scenarioFromQuestion('Tell me what to do next');
    expect(trigger.label).toBe('downside scenario');
    expect(trigger.isSpecific).toBe(false);
  });
});

describe('asyncContract.resolveResultState', () => {
  it('prefers the explicit result_state field', () => {
    expect(resolveResultState({ result_state: 'failed', job_status: 'queued' })).toBe('failed');
  });

  it('falls back to job_status', () => {
    expect(resolveResultState({ job_status: 'queued' })).toBe('queued');
    expect(resolveResultState({ job_status: 'running' })).toBe('queued');
    expect(resolveResultState({ job_status: 'failed' })).toBe('failed');
  });

  it('respects the deprecated confidence_level === "queued" alias', () => {
    expect(resolveResultState({ confidence_level: 'queued' })).toBe('queued');
  });

  it('defaults to completed', () => {
    expect(resolveResultState({ confidence_level: 'high' })).toBe('completed');
  });
});

describe('asyncContract.LanguageSafety', () => {
  it.each([0, 0.01, LOW_RISK_DOWNSIDE_THRESHOLD])('treats %f as low-risk', (value) => {
    expect(isLowRiskDownside(value)).toBe(true);
  });

  it.each([0.051, 0.2, 0.471, 0.99])('treats %f as elevated', (value) => {
    expect(isLowRiskDownside(value)).toBe(false);
  });

  it('rewrites containment phrases when downside is high', () => {
    const cleaned = forbidContainmentLanguage(
      'Even though immediate downside is contained, growth is solid.',
      0.471,
    );
    expect(cleaned.toLowerCase()).not.toContain('contained');
    expect(cleaned).toMatch(/exposure remains elevated at 47\.1%/i);
  });

  it('preserves containment phrases when downside is low', () => {
    const original = 'Immediate downside is contained because deterministic signals align.';
    expect(forbidContainmentLanguage(original, 0.03)).toBe(original);
  });
});

describe('asyncContract.causalBridgeSentence', () => {
  it('emits a bridge sentence when the trigger and driver differ', () => {
    const trigger = scenarioFromQuestion('What happens if customer churn rises 10%?');
    const sentence = causalBridgeSentence(trigger, 'SKU Dependency Risk');
    expect(sentence).not.toBeNull();
    expect(sentence!.toLowerCase()).toContain('customer churn');
    expect(sentence!.toLowerCase()).toContain('sku dependency risk');
    expect(sentence!.toLowerCase()).toContain('amplifier');
  });

  it('returns null when the driver matches the trigger', () => {
    const trigger = scenarioFromQuestion('What happens if customer churn rises 10%?');
    expect(causalBridgeSentence(trigger, 'Customer Churn')).toBeNull();
  });

  it('returns null for generic triggers', () => {
    const trigger = scenarioFromQuestion('Anything could happen.');
    expect(causalBridgeSentence(trigger, 'SKU Dependency Risk')).toBeNull();
  });
});

describe('asyncContract.stateFollowUps', () => {
  it('yields three pairwise-disjoint sets', () => {
    const trigger = scenarioFromQuestion('What happens if customer churn rises 10%?');
    const queued = new Set(stateFollowUps('queued', trigger));
    const completed = new Set(stateFollowUps('completed', trigger));
    const failed = new Set(stateFollowUps('failed', trigger));
    for (const queuedItem of queued) {
      expect(completed.has(queuedItem)).toBe(false);
      expect(failed.has(queuedItem)).toBe(false);
    }
    for (const completedItem of completed) {
      expect(failed.has(completedItem)).toBe(false);
    }
  });

  it('queued set focuses on review and waiting', () => {
    const trigger = scenarioFromQuestion('What happens if revenue drops 20%?');
    const joined = stateFollowUps('queued', trigger).join(' ').toLowerCase();
    expect(joined).toContain('review');
  });

  it('failed set offers retry guidance', () => {
    const trigger = scenarioFromQuestion('What happens if revenue drops 20%?');
    const joined = stateFollowUps('failed', trigger).join(' ').toLowerCase();
    expect(joined).toContain('retry');
  });
});

describe('asyncContract.queued helpers', () => {
  it('queued key finding includes the user percentage', () => {
    const trigger = scenarioFromQuestion('What happens if customer churn rises 10%?');
    expect(queuedKeyFinding(trigger)).toBe('The 10% customer churn simulation is queued.');
  });

  it('queued main drivers lead with the trigger pressure label', () => {
    const trigger = scenarioFromQuestion('What happens if customer churn rises 10%?');
    const drivers = queuedMainDrivers(trigger, {
      dominantDriver: 'SKU Dependency Risk',
      concentrationDrivers: ['High product concentration'],
    });
    expect(drivers[0].toLowerCase()).toContain('churn');
    expect(drivers).toContain('SKU Dependency Risk');
  });
});

describe('asyncContract.completed helpers', () => {
  it('high downside renders material exposure language', () => {
    const trigger = scenarioFromQuestion('What happens if customer churn rises 10%?');
    const finding = completedKeyFinding(trigger, { downsideProbability: 0.471 });
    expect(finding.toLowerCase()).toContain('material');
    expect(finding.toLowerCase()).toContain('10% customer churn');
    expect(finding.toLowerCase()).not.toContain('contained');
    expect(finding.toLowerCase()).not.toContain('manageable');
  });

  it('low downside still permits low-risk wording', () => {
    const trigger = scenarioFromQuestion('What happens if customer churn rises 10%?');
    const finding = completedKeyFinding(trigger, { downsideProbability: 0.03 });
    expect(finding.toLowerCase()).toContain('low');
  });
});

describe('asyncContract.failed helpers', () => {
  it('failed key finding states the simulation did not complete', () => {
    const trigger = scenarioFromQuestion('What happens if customer churn rises 10%?');
    expect(failedKeyFinding(trigger).toLowerCase()).toContain('did not complete');
  });

  it('failed recommendation says retry', () => {
    const trigger = scenarioFromQuestion('What happens if customer churn rises 10%?');
    expect(failedRecommendedDecision(trigger).toLowerCase()).toContain('retry');
  });
});

describe('asyncContract.driver filtering', () => {
  it.each([
    'Business Health Score',
    'Composite Intelligence Score',
    'Revenue Fragility Index',
    'Downside Probability',
    'Risk Signal',
  ])('flags %s as metric-like', (label) => {
    expect(isMetricLikeLabel(label)).toBe(true);
  });

  it.each(['SKU Dependency Risk', 'Customer Concentration Risk', 'Churn Risk'])(
    'preserves structural label %s',
    (label) => {
      expect(isMetricLikeLabel(label)).toBe(false);
    },
  );

  it('filterStructuralDrivers drops summary metrics', () => {
    expect(
      filterStructuralDrivers([
        'Business Health Score',
        'SKU Dependency Risk',
        'Composite Intelligence Score',
        'Customer Concentration Risk',
        '',
        null,
        'SKU Dependency Risk',
      ]),
    ).toEqual(['SKU Dependency Risk', 'Customer Concentration Risk']);
  });
});

// ---------------------------------------------------------------------------
// mergeAssistantDecision integration — these tests are EXPECTED TO FAIL
// against the current copilotDecisionAdapter.ts. They will pass once STEP 4
// updates the adapter to route through asyncContract.ts and to add a
// dedicated failed-state branch.
// ---------------------------------------------------------------------------

const QUEUED_CHURN_PAYLOAD: AskResilyticsResponse = {
  job_id: 'job_churn_42',
  job_status: 'queued',
  result_state: 'queued',
  question: 'What happens if customer churn rises 10%?',
  problem: 'The 10% customer churn simulation is queued.',
  key_finding: 'The 10% customer churn simulation is queued.',
  cause: 'The model is testing how a 10% customer churn shock propagates through the current business structure.',
  main_drivers: ['10% Customer Churn pressure under test', 'SKU Dependency Risk'],
  potential_impact:
    'The model is testing how a 10% customer churn shock propagates through the current business structure. Baseline signals suggest the final downside may be amplified by SKU Dependency Risk, but the completed deterministic run will confirm that.',
  strategic_insight:
    'This queued run will show whether customer churn stays a direct operating problem or is amplified by SKU Dependency Risk.',
  decision_priority: 'Medium - the customer churn simulation is already running, so wait for the computed result before committing execution.',
  recommended_decision: 'Wait for the completed simulation result before finalizing the mitigation decision.',
  confidence_level: 'queued',
  confidence: { label: 'queued' },
  confidence_interpretation: 'Confidence will be finalized after the queued deterministic simulation completes.',
  follow_up_questions: [],
  recommended_next_step: {
    label: 'Open Decision Scenarios',
    path: '/dashboard/decision-scenarios',
    reason: 'Review the queued customer churn scenario and compare deterministic outcomes once the run completes.',
  },
  expected_outcome: {
    result_url: '/api/v2/jobs/job_churn_42/result',
    status_url: '/api/v2/jobs/job_churn_42',
    shock_run_id: 'shock_456',
  },
  shock_run_id: 'shock_456',
  supporting_metrics: {
    dominant_risk_driver: 'SKU Dependency Risk',
    top1_sku_share_percent: 28.4,
    top_city_share_percent: 22.1,
    business_health_score: 58.0,
  },
  impact: {
    job_id: 'job_churn_42',
    job_status: 'queued',
    queue_name: 'simulations',
    dominant_risk_driver: 'SKU Dependency Risk',
    top1_sku_share_percent: 28.4,
    top_city_share_percent: 22.1,
  },
  data_coverage: {
    days: 365,
    last_calculated_at: '2025-04-30',
    provenance_summary: 'Live data window covers 365 days.',
  },
  assumptions: { follow_up_mode: '' },
  status: 'queued',
} as unknown as AskResilyticsResponse;

const COMPLETED_SHOCK_PAYLOAD: ShockResult = {
  status: 'completed',
  job_id: 'job_churn_42',
  question: 'What happens if customer churn rises 10%?',
  recommended_decision: 'Mitigation: Portfolio Diversification',
  ranked_strategies: [
    {
      strategy_name: 'Mitigation: Portfolio Diversification',
      expected_revenue_recovery_pct: 0.045,
      expected_margin_recovery_bps: 80,
      probability_of_success: 0.82,
      confidence_score: 0.82,
      strategy_score: 4.4,
      risk_reduction_score: 4.0,
      risk_profile: { downside_probability: 0.471 },
    } as unknown as ShockResult['ranked_strategies'][number],
  ],
  revenue_distribution: { downside_probability: 0.471 },
} as unknown as ShockResult;

const COMPLETED_SHOCK_PAYLOAD_LOW_RISK: ShockResult = {
  ...COMPLETED_SHOCK_PAYLOAD,
  ranked_strategies: [
    {
      ...COMPLETED_SHOCK_PAYLOAD.ranked_strategies[0],
      risk_profile: { downside_probability: 0.03 },
    } as unknown as ShockResult['ranked_strategies'][number],
  ],
  revenue_distribution: { downside_probability: 0.03 },
} as unknown as ShockResult;

const FAILED_SHOCK_PAYLOAD = {
  status: 'failed',
  job_id: 'job_churn_42',
  question: 'What happens if customer churn rises 10%?',
  error_message: 'downstream worker timed out',
} as unknown as ScenarioRunResult;

function joinNarrative(payload: Record<string, unknown> | null | undefined): string {
  if (!payload) {
    return '';
  }
  const fields = ['narrative', 'key_finding', 'problem', 'cause', 'strategic_insight', 'potential_impact', 'confidence_interpretation'];
  const parts: string[] = [];
  for (const field of fields) {
    const value = (payload as Record<string, unknown>)[field];
    if (typeof value === 'string') {
      parts.push(value);
    }
  }
  return parts.join(' ').toLowerCase();
}

describe('mergeAssistantDecision: queued state preservation', () => {
  it('returns the queued payload as-is when no completion has arrived', () => {
    const result = mergeAssistantDecision(QUEUED_CHURN_PAYLOAD, null, 'job_churn_42');
    expect(result).not.toBeNull();
    expect(resolveResultState(result as Record<string, unknown>)).toBe('queued');
  });
});

describe('mergeAssistantDecision: completed state', () => {
  it('reports completed result_state once the deterministic run lands', () => {
    const merged = mergeAssistantDecision(QUEUED_CHURN_PAYLOAD, COMPLETED_SHOCK_PAYLOAD, 'job_churn_42');
    expect(merged).not.toBeNull();
    expect(resolveResultState(merged as Record<string, unknown>)).toBe('completed');
  });

  it('drops "manageable downside" wording when downside_probability > 5%', () => {
    const merged = mergeAssistantDecision(QUEUED_CHURN_PAYLOAD, COMPLETED_SHOCK_PAYLOAD, 'job_churn_42');
    const narrative = joinNarrative(merged as Record<string, unknown>);
    expect(narrative).not.toContain('manageable downside');
    expect(narrative).not.toContain('immediate downside is contained');
    expect(narrative).not.toContain('downside is contained');
  });

  it('preserves low-risk wording when downside_probability is genuinely low', () => {
    const merged = mergeAssistantDecision(QUEUED_CHURN_PAYLOAD, COMPLETED_SHOCK_PAYLOAD_LOW_RISK, 'job_churn_42');
    expect(merged).not.toBeNull();
    // It must NOT have been rewritten into elevated-exposure phrasing for a
    // 3% downside.
    const narrative = joinNarrative(merged as Record<string, unknown>);
    expect(narrative).not.toContain('exposure remains elevated at 3.0%');
  });

  it('emits a causal bridge sentence linking churn to the SKU driver', () => {
    const merged = mergeAssistantDecision(QUEUED_CHURN_PAYLOAD, COMPLETED_SHOCK_PAYLOAD, 'job_churn_42');
    const narrative = joinNarrative(merged as Record<string, unknown>);
    expect(narrative).toContain('churn');
    expect(narrative).toContain('sku');
    expect(narrative).toMatch(/amplifier|amplified/);
  });

  it('switches follow-up questions to the completed set', () => {
    const merged = mergeAssistantDecision(QUEUED_CHURN_PAYLOAD, COMPLETED_SHOCK_PAYLOAD, 'job_churn_42') as
      | (Record<string, unknown> & { follow_up_questions?: unknown })
      | null;
    expect(merged).not.toBeNull();
    const followUps = (merged?.follow_up_questions as string[] | undefined) || [];
    expect(followUps.length).toBeGreaterThan(0);
    const joined = followUps.join(' ').toLowerCase();
    expect(joined).not.toContain('while the run completes');
    expect(joined).toMatch(/compare|another|prioritize/);
  });

  it('main drivers in the completed payload contain no metric labels', () => {
    const merged = mergeAssistantDecision(QUEUED_CHURN_PAYLOAD, COMPLETED_SHOCK_PAYLOAD, 'job_churn_42') as
      | (Record<string, unknown> & { main_drivers?: unknown })
      | null;
    expect(merged).not.toBeNull();
    const drivers = (merged?.main_drivers as string[] | undefined) || [];
    for (const driver of drivers) {
      expect(isMetricLikeLabel(driver)).toBe(false);
    }
  });
});

describe('mergeAssistantDecision: failed state', () => {
  it('returns a failed contract instead of falling back to a queued payload', () => {
    const merged = mergeAssistantDecision(QUEUED_CHURN_PAYLOAD, FAILED_SHOCK_PAYLOAD, 'job_churn_42');
    expect(merged).not.toBeNull();
    expect(resolveResultState(merged as Record<string, unknown>)).toBe('failed');
  });

  it('failed state surfaces a retry-flavoured next step', () => {
    const merged = mergeAssistantDecision(QUEUED_CHURN_PAYLOAD, FAILED_SHOCK_PAYLOAD, 'job_churn_42') as
      | (Record<string, unknown> & {
          recommended_decision?: string;
          recommended_next_step?: { reason?: string };
        })
      | null;
    expect(merged).not.toBeNull();
    const decision = String(merged?.recommended_decision || '').toLowerCase();
    const reason = String(merged?.recommended_next_step?.reason || '').toLowerCase();
    expect(`${decision} ${reason}`).toMatch(/retry|review|setup/);
  });

  it('failed state uses the failed follow-up set', () => {
    const merged = mergeAssistantDecision(QUEUED_CHURN_PAYLOAD, FAILED_SHOCK_PAYLOAD, 'job_churn_42') as
      | (Record<string, unknown> & { follow_up_questions?: unknown })
      | null;
    expect(merged).not.toBeNull();
    const followUps = (merged?.follow_up_questions as string[] | undefined) || [];
    expect(followUps.join(' ').toLowerCase()).toMatch(/retry|inspect|baseline/);
  });

  it('failed state never fabricates a deterministic recommendation', () => {
    const merged = mergeAssistantDecision(QUEUED_CHURN_PAYLOAD, FAILED_SHOCK_PAYLOAD, 'job_churn_42') as
      | (Record<string, unknown> & { recommended_decision?: string })
      | null;
    expect(merged).not.toBeNull();
    const decision = String(merged?.recommended_decision || '').toLowerCase();
    expect(decision).not.toContain('mitigation: portfolio diversification');
    expect(decision).not.toContain('downside probability');
  });
});
