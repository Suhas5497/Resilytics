import { useEffect, useMemo, useState } from 'react';
import { useNavigate } from 'react-router-dom';

import { useIntelligenceContext } from '../../../app/IntelligenceContext';
import { ExecutiveSection } from '../../../components/decisionos/ExecutiveSection';
import { ExecutivePageSkeleton } from '../../../components/decisionos/ExecutivePageSkeleton';
import { GuidedEmptyStatePanel } from '../../../components/decisionos/GuidedEmptyStatePanel';
import { InsightPanel } from '../../../components/decisionos/InsightPanel';
import { KpiCard } from '../../../components/decisionos/KpiCard';
import { ProbabilityDistributionPanel } from '../../../components/decisionos/ProbabilityDistributionPanel';
import { StrategyRankingTable } from '../../../components/decisionos/StrategyRankingTable';
import { CompletionBanner } from '../../../components/common/CompletionBanner';
import { StateBlock } from '../../../components/common/StateBlock';
import { DecisionOSLayout } from '../../../components/layout/DecisionOSLayout';
import { resolveEmptyStateSpec } from '../../../features/decisionos/emptyStates';
import { useAsyncShockResult, useShockSimulation } from '../../../features/decisionos/hooks';
import type { ShockResult, ShockScenarioRequest } from '../../../features/decisionos/types';
import { useWorkspaceStatus } from '../../../features/onboarding/hooks';
import { formatPercent, readable, titleCase } from '../../../lib/format';
import { isApiError } from '../../../lib/api';
import { asNumber, isSampleDataState, resolveLayoutDensityMode } from './utils';

const SHOCK_OPTIONS: Array<{
  value: NonNullable<ShockScenarioRequest['shock_type']>;
  label: string;
}> = [
  { value: 'revenue_decline', label: 'Revenue Decline' },
  { value: 'customer_churn', label: 'Customer Churn' },
  { value: 'product_demand_collapse', label: 'Top Product Collapse' },
  { value: 'price_change', label: 'Price Change' },
  { value: 'cost_increase', label: 'Cost Increase' },
  { value: 'marketing_budget_reduction', label: 'Marketing Reduction' },
];

export function ShockSimulatorPage() {
  const navigate = useNavigate();
  const { setMetadata, setActiveScenario } = useIntelligenceContext();

  const [question, setQuestion] = useState('What happens if revenue drops 20%?');
  const [shockType, setShockType] = useState<NonNullable<ShockScenarioRequest['shock_type']>>('revenue_decline');
  const [percentageChange, setPercentageChange] = useState(20);
  const [timeHorizonDays, setTimeHorizonDays] = useState(90);
  const [iterations, setIterations] = useState(10000);
  const [affectedProduct, setAffectedProduct] = useState('');
  const [affectedCustomer, setAffectedCustomer] = useState('');
  const [activeJobId, setActiveJobId] = useState<string | null>(null);
  const [submissionError, setSubmissionError] = useState<string | null>(null);

  const shockMutation = useShockSimulation();
  const jobResultQuery = useAsyncShockResult(activeJobId, Boolean(activeJobId));
  const workspaceStatusQuery = useWorkspaceStatus();
  const workspaceStatus = workspaceStatusQuery.data || null;
  const jobStatus = String(jobResultQuery.data?.status || shockMutation.data?.status || '').toLowerCase();
  const latestResult: ShockResult | null =
    jobStatus === 'completed' ? jobResultQuery.data?.result || null : null;
  const provenance = latestResult?.provenance || null;
  const executionError =
    submissionError ||
    (jobStatus === 'failed'
      ? jobResultQuery.data?.error_message || 'Shock simulation failed.'
      : null);
  const showRunningState = Boolean(activeJobId) && !latestResult && !executionError && jobStatus !== 'cancelled';

  const activeStatus = String(jobResultQuery.data?.status || shockMutation.data?.status || latestResult?.status || 'idle');

  useEffect(() => {
    setMetadata({
      modelVersion: String(provenance?.model_version || 'SHOCK_SIM_v1'),
      lastRecalculated: provenance?.last_calculated_at
        ? new Date(provenance.last_calculated_at).toLocaleString()
        : 'Awaiting refresh',
      dataCoverageWindow:
        provenance?.data_coverage_days && provenance?.data_window_start && provenance?.data_window_end
          ? `${provenance.data_coverage_days} days · ${provenance.data_window_start} to ${provenance.data_window_end}`
          : `${timeHorizonDays} day horizon`,
    });
  }, [provenance, setMetadata, timeHorizonDays]);

  const strategyRows = useMemo(
    () =>
      (latestResult?.ranked_strategies ?? []).map((row, index) => ({
        rank: row.rank || index + 1,
        name: row.strategy_name || `Strategy ${index + 1}`,
        score: asNumber(row.strategy_score, 0),
        revenueDeltaPct: asNumber(row.expected_revenue_recovery_pct, 0),
        marginDeltaBps: asNumber(row.expected_margin_recovery_bps, 0),
        downsideProbability:
          asNumber(row.projected_downside_probability ?? row.risk_profile?.['downside_probability'], 0) * 100,
        confidence: asNumber(row.confidence_score, 0) * 100,
        probabilityOfSuccess: asNumber(row.probability_of_success, 0) * 100,
      })),
    [latestResult?.ranked_strategies],
  );

  const riskDeltaRows = useMemo(() => {
    const metricDeltas = (latestResult?.risk_impact_analysis as Record<string, unknown> | null)?.metric_deltas;
    if (!metricDeltas || typeof metricDeltas !== 'object') {
      return [];
    }
    return Object.entries(metricDeltas).map(([key, value]) => ({
      key,
      value: readable(value),
    }));
  }, [latestResult?.risk_impact_analysis]);
  const layoutMode = useMemo(
    () => resolveLayoutDensityMode([latestResult, strategyRows.length, riskDeltaRows.length]),
    [latestResult, riskDeltaRows.length, strategyRows.length],
  );

  if (workspaceStatusQuery.isLoading) {
    return (
      <ExecutivePageSkeleton
        title="Shock Simulator"
        subtitle="Preparing the downside stress-testing workspace and current tenant context."
      />
    );
  }

  const onSubmit = () => {
    setSubmissionError(null);
    shockMutation.mutate(
      {
        question: question.trim() || undefined,
        shock_type: shockType,
        percentage_change: percentageChange,
        affected_product: affectedProduct.trim() || undefined,
        affected_customer: affectedCustomer.trim() || undefined,
        time_horizon_days: timeHorizonDays,
        confidence_assumption: 0.72,
        downside_threshold_pct: 15,
        iterations,
        assumptions: {},
      },
      {
        onSuccess: (response) => {
          setActiveJobId(response.job_id || null);
          setActiveScenario(`Shock: ${titleCase(shockType)}`);
        },
        onError: (error) => {
          const fallback = typeof error === 'object' && error !== null && 'message' in error ? String(error.message) : 'Shock simulation failed.';
          setSubmissionError(isApiError(error) ? error.message : fallback);
        },
      },
    );
  };

  return (
    <DecisionOSLayout
      title="Shock Simulator"
      subtitle="Stress-test downside events, see how the business distribution changes, and identify which response should be evaluated next."
      executiveQuestion="What if downside events occur?"
      keyVerdict={
        latestResult
          ? `The simulated ${titleCase(shockType)} scenario produces ${formatPercent(
              asNumber(latestResult.revenue_distribution?.downside_probability, 0) * 100,
              1,
            )} downside probability.`
          : `No downside event has been simulated yet for ${titleCase(shockType)}.`
      }
      whyItMatters={
        latestResult
          ? `This shock changes both the revenue distribution and the structural risk profile, which means mitigation strategy should be chosen with calibrated downside evidence instead of intuition.`
          : 'Without a simulated shock, leaders cannot see how concentrated risks translate into real downside exposure.'
      }
      recommendedAction={
        (typeof latestResult?.recommended_decision === 'string'
          ? latestResult.recommended_decision
          : null) || 'Run the shock simulation, then compare mitigation strategies in Decision Scenarios.'
      }
      provenance={provenance}
      showSampleMode={Boolean(isSampleDataState(latestResult) || workspaceStatus?.data_state === 'sample_data')}
      sampleModeModule="shock-simulator"
      workflowActions={[
        {
          label: 'Compare Strategy Scenarios',
          path: '/dashboard/decision-scenarios',
          description: 'Take the simulated downside event into a ranked strategy comparison.',
          tone: 'primary',
        },
        {
          label: 'Ask For A Recommendation',
          path: '/dashboard/ask-resilytics',
          description: 'Turn the simulation output into an executive recommendation.',
        },
      ]}
    >
      <section className="grid gap-4 md:grid-cols-2 xl:grid-cols-4">
        <KpiCard
          label="Shock Type"
          value={titleCase(shockType)}
          note="Selected disruption model"
          compact={layoutMode !== 'full'}
        />
        <KpiCard
          label="Severity"
          value={formatPercent(percentageChange, 1)}
          note="Configured shock magnitude"
          compact={layoutMode !== 'full'}
        />
        <KpiCard
          label="Horizon"
          value={`${timeHorizonDays}d`}
          note={`${iterations.toLocaleString()} iterations`}
          compact={layoutMode !== 'full'}
        />
        <KpiCard
          label="Job Status"
          value={titleCase(activeStatus)}
          note={latestResult?.revenue_distribution?.output_confidence_label || 'Awaiting execution'}
          compact={layoutMode !== 'full'}
        />
      </section>

      <section className="grid gap-6 xl:grid-cols-[1.05fr_0.95fr]">
        <ExecutiveSection
          title="Define The Downside Event"
          subtitle="Set the scenario before running the calibrated shock analysis"
          density={layoutMode === 'full' ? 'default' : 'compact'}
        >
          <div className="grid gap-4">
            <label className="space-y-2">
              <span className="text-xs uppercase tracking-[0.1em] text-slate-500">Executive Question</span>
              <textarea
                value={question}
                onChange={(event) => setQuestion(event.target.value)}
                className="h-28 w-full rounded-xl border border-slate-700 bg-slate-900 px-4 py-3 text-sm text-slate-100 outline-none transition focus:border-teal-500"
              />
            </label>

            <div className="grid gap-4 md:grid-cols-2">
              <label className="space-y-2">
                <span className="text-xs uppercase tracking-[0.1em] text-slate-500">Shock Type</span>
                <select
                  value={shockType}
                  onChange={(event) => setShockType(event.target.value as NonNullable<ShockScenarioRequest['shock_type']>)}
                  className="w-full rounded-xl border border-slate-700 bg-slate-900 px-4 py-3 text-sm text-slate-100 outline-none transition focus:border-teal-500"
                >
                  {SHOCK_OPTIONS.map((option) => (
                    <option key={option.value} value={option.value}>
                      {option.label}
                    </option>
                  ))}
                </select>
              </label>

              <label className="space-y-2">
                <span className="text-xs uppercase tracking-[0.1em] text-slate-500">Percentage Change</span>
                <input
                  type="number"
                  value={percentageChange}
                  onChange={(event) => setPercentageChange(Number(event.target.value) || 0)}
                  className="w-full rounded-xl border border-slate-700 bg-slate-900 px-4 py-3 text-sm text-slate-100 outline-none transition focus:border-teal-500"
                />
              </label>

              <label className="space-y-2">
                <span className="text-xs uppercase tracking-[0.1em] text-slate-500">Affected Product</span>
                <input
                  type="text"
                  value={affectedProduct}
                  onChange={(event) => setAffectedProduct(event.target.value)}
                  className="w-full rounded-xl border border-slate-700 bg-slate-900 px-4 py-3 text-sm text-slate-100 outline-none transition focus:border-teal-500"
                  placeholder="Optional"
                />
              </label>

              <label className="space-y-2">
                <span className="text-xs uppercase tracking-[0.1em] text-slate-500">Affected Customer</span>
                <input
                  type="text"
                  value={affectedCustomer}
                  onChange={(event) => setAffectedCustomer(event.target.value)}
                  className="w-full rounded-xl border border-slate-700 bg-slate-900 px-4 py-3 text-sm text-slate-100 outline-none transition focus:border-teal-500"
                  placeholder="Optional"
                />
              </label>

              <label className="space-y-2">
                <span className="text-xs uppercase tracking-[0.1em] text-slate-500">Horizon Days</span>
                <input
                  type="number"
                  value={timeHorizonDays}
                  onChange={(event) => setTimeHorizonDays(Number(event.target.value) || 90)}
                  className="w-full rounded-xl border border-slate-700 bg-slate-900 px-4 py-3 text-sm text-slate-100 outline-none transition focus:border-teal-500"
                />
              </label>

              <label className="space-y-2">
                <span className="text-xs uppercase tracking-[0.1em] text-slate-500">Iterations</span>
                <input
                  type="number"
                  value={iterations}
                  onChange={(event) => setIterations(Number(event.target.value) || 10000)}
                  className="w-full rounded-xl border border-slate-700 bg-slate-900 px-4 py-3 text-sm text-slate-100 outline-none transition focus:border-teal-500"
                />
              </label>
            </div>

            <button
              type="button"
              onClick={onSubmit}
              disabled={shockMutation.isPending || jobResultQuery.isFetching}
              className="w-full rounded-xl bg-teal-600 px-4 py-3 text-sm font-semibold text-white transition hover:bg-teal-500 disabled:cursor-not-allowed disabled:opacity-70"
            >
              {shockMutation.isPending || jobResultQuery.isFetching ? 'Running Simulation...' : 'Run Shock Simulation'}
            </button>

            {executionError ? (
              <StateBlock title="Simulation failed" description={executionError} tone="danger" />
            ) : null}
          </div>
        </ExecutiveSection>

        <InsightPanel
          density={layoutMode === 'full' ? 'default' : 'compact'}
          problem={latestResult?.problem || 'Define a shock scenario to evaluate downside exposure.'}
          cause={latestResult?.cause || 'No simulated cause chain is available until a run completes.'}
          impact={latestResult?.impact || { status: titleCase(activeStatus) }}
          recommendedDecision={latestResult?.recommended_decision || 'Run the shock simulation to surface mitigation pathways.'}
          expectedOutcome={latestResult?.expected_outcome || { status: titleCase(activeStatus) }}
        />
      </section>

      <section className="grid gap-6">
        {latestResult ? (
          <CompletionBanner
            title="Shock simulation completed"
            description={`The ${titleCase(shockType)} run finished and the calibrated downside distribution is ready for review. Move next into Decision Scenarios to compare mitigation options or stay here to inspect the probability curve.`}
            actions={
              <button
                type="button"
                onClick={() => navigate('/dashboard/decision-scenarios')}
                className="rounded-lg border border-emerald-400/35 px-4 py-2 text-sm font-semibold text-emerald-50 transition hover:border-emerald-300/60"
              >
                Compare strategies next
              </button>
            }
          />
        ) : null}

        <ExecutiveSection
          title="Supporting Evidence: Probability Distribution"
          subtitle="How the calibrated revenue distribution changes under the configured downside event"
          density={layoutMode === 'full' ? 'default' : 'compact'}
        >
          {latestResult ? (
            <ProbabilityDistributionPanel
              bins={latestResult.revenue_distribution?.distribution_curve}
              expectedValue={latestResult.revenue_distribution?.expected_value}
              downsideProbability={latestResult.revenue_distribution?.downside_probability}
              confidenceInterval95={latestResult.revenue_distribution?.confidence_interval_95_pct}
              reliabilityScore={latestResult.revenue_distribution?.reliability_score}
              confidenceLabel={latestResult.revenue_distribution?.output_confidence_label}
              compact={layoutMode !== 'full'}
              chartHeight={layoutMode === 'full' ? 280 : 220}
            />
          ) : executionError ? (
            <StateBlock title="Simulation failed" description={executionError} tone="danger" />
          ) : showRunningState ? (
            <StateBlock title="Simulation running" description="Waiting for the worker to complete this shock run." />
          ) : (
            <GuidedEmptyStatePanel
              {...resolveEmptyStateSpec('shock-simulator', 'no_simulation_run')}
              actionSlot={
                <button
                  type="button"
                  onClick={onSubmit}
                  disabled={shockMutation.isPending || jobResultQuery.isFetching}
                  className="rounded-xl bg-teal-600 px-4 py-2 text-sm font-semibold text-white transition hover:bg-teal-500 disabled:cursor-not-allowed disabled:opacity-70"
                >
                  Run first simulation
                </button>
              }
            />
          )}
        </ExecutiveSection>

        {latestResult ? (
          <section className="grid gap-6 xl:grid-cols-[1.1fr_0.9fr]">
            <ExecutiveSection title="Recommended Action Options" subtitle="Ranked response options after the simulated downside event">
              {strategyRows.length ? (
                <StrategyRankingTable rows={strategyRows} emptyMessage="No mitigation ranking is available yet." />
              ) : (
                <StateBlock title="No mitigation ranking yet" description="The shock completed without a ranked response set." />
              )}
            </ExecutiveSection>

            <ExecutiveSection title="Driver Explanation: Risk Impact Deltas" subtitle="Which intelligence metrics changed because of the shock">
              {riskDeltaRows.length ? (
                <div className="grid gap-3">
                  {riskDeltaRows.map((row) => (
                    <article key={row.key} className="rounded-xl border border-slate-800 bg-slate-950/60 p-4">
                      <p className="text-xs uppercase tracking-[0.1em] text-slate-500">{titleCase(row.key)}</p>
                      <p className="mt-2 text-xl font-semibold text-slate-100">{row.value}</p>
                    </article>
                  ))}
                </div>
              ) : (
                <StateBlock title="No risk deltas available" description="The shock run did not produce metric delta details for this configuration." />
              )}
            </ExecutiveSection>
          </section>
        ) : null}
      </section>
    </DecisionOSLayout>
  );
}
