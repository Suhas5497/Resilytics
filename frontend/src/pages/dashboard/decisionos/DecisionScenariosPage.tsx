import { useEffect, useMemo } from 'react';
import {
  Area,
  CartesianGrid,
  Line,
  LineChart,
  ResponsiveContainer,
  Tooltip,
  XAxis,
  YAxis,
} from 'recharts';

import { useIntelligenceContext } from '../../../app/IntelligenceContext';
import { DataStatePanel } from '../../../components/decisionos/DataStatePanel';
import {
  ChartLegendPills,
  ExecutiveChartTooltip,
  SparseChartState,
} from '../../../components/decisionos/chartSystem';
import {
  baseCartesianGridProps,
  baseXAxisProps,
  baseYAxisProps,
  chartPalette,
  withConfidenceBand,
} from '../../../components/decisionos/chartTheme';
import { ExecutiveSection } from '../../../components/decisionos/ExecutiveSection';
import { GuidedEmptyStatePanel } from '../../../components/decisionos/GuidedEmptyStatePanel';
import { InsightPanel } from '../../../components/decisionos/InsightPanel';
import { KpiCard } from '../../../components/decisionos/KpiCard';
import { StrategyRankingTable } from '../../../components/decisionos/StrategyRankingTable';
import { ExecutivePageSkeleton } from '../../../components/decisionos/ExecutivePageSkeleton';
import { StateBlock } from '../../../components/common/StateBlock';
import { DecisionOSLayout } from '../../../components/layout/DecisionOSLayout';
import { resolveEmptyStateSpec } from '../../../features/decisionos/emptyStates';
import { useDecisionScenarios } from '../../../features/decisionos/hooks';
import { formatAxisCurrency, formatCurrency, formatPercent } from '../../../lib/format';
import {
  asNumber,
  asNullableNumber,
  historyWindowSize,
  isBlockingDataState,
  isForecastHeadlineAuditable,
  isSampleDataState,
  resolveLayoutDensityMode,
  shortMonthYear,
} from './utils';

export function DecisionScenariosPage() {
  const { selectedTimeRange, setMetadata, setActiveScenario } = useIntelligenceContext();
  const { simulation, decisions, isLoading, isError } = useDecisionScenarios();
  const provenance = decisions?.provenance || simulation?.provenance || null;

  const forecast = simulation?.forecast_3m;
  const forecastBacktest = forecast?.backtest;
  const forecastGate = forecast?.confidence_gate;
  const policyPreview = decisions?.policy_preview;
  const topRecommendation = decisions?.policy_preview?.recommendations?.[0];
  const topScenario = decisions?.scenario_comparison?.[0];
  const forecastHeadlineAuditable = isForecastHeadlineAuditable(forecast);
  const downsideProbability = asNullableNumber(forecast?.downside_probability_3m);
  const directionalDownsideProbability = asNullableNumber(forecast?.directional_downside_probability_3m);

  const projectionData = useMemo(() => {
    const points = forecast?.projection_3m ?? [];
    const windowSize = historyWindowSize(selectedTimeRange);
    return points.slice(0, Math.max(3, windowSize)).map((point) => ({
      label: shortMonthYear(point.month, point.year),
      expected: asNumber(point.expected_revenue, 0),
      p10: asNumber(point.p10_revenue, 0),
      p90: asNumber(point.p90_revenue, 0),
    }));
  }, [forecast?.projection_3m, selectedTimeRange]);
  const projectionChartData = useMemo(
    () => withConfidenceBand(projectionData, 'p10', 'p90'),
    [projectionData],
  );

  const rankingRows = useMemo(
    () =>
      (decisions?.policy_preview?.recommendations ?? []).map((item, index) => ({
        rank: index + 1,
        name: item.decision || `Scenario ${index + 1}`,
        score: asNumber(item.strategy_score, 0),
        revenueDeltaPct: asNumber(item.deterministic_result?.expected_revenue_delta_percent, 0),
        marginDeltaBps: asNumber(item.deterministic_result?.expected_margin_delta, 0) * 100,
        downsideProbability: asNumber(item.risk_profile?.downside_probability, 0) * 100,
        confidence: asNumber(item.deterministic_result?.confidence, 0) * 100,
      })),
    [decisions?.policy_preview?.recommendations],
  );
  const layoutMode = useMemo(
    () => resolveLayoutDensityMode([projectionData.length, rankingRows.length, topScenario]),
    [projectionData.length, rankingRows.length, topScenario],
  );
  const forecastChartHeight = layoutMode === 'full' ? 320 : 244;

  useEffect(() => {
    setMetadata({
      modelVersion: String(provenance?.model_version || 'DECISION_SCENARIOS_v1'),
      lastRecalculated: provenance?.last_calculated_at
        ? new Date(provenance.last_calculated_at).toLocaleString()
        : 'Awaiting refresh',
      dataCoverageWindow:
        provenance?.data_coverage_days && provenance?.data_window_start && provenance?.data_window_end
          ? `${provenance.data_coverage_days} days · ${provenance.data_window_start} to ${provenance.data_window_end}`
          : selectedTimeRange,
    });
    setActiveScenario('Decision Scenario');
  }, [provenance, selectedTimeRange, setActiveScenario, setMetadata]);

  if (isLoading) {
    return (
      <ExecutivePageSkeleton
        title="Decision Scenarios"
        subtitle="Building the scenario strategy workspace, forecast envelope, and ranked options."
      />
    );
  }

  if (isError || !simulation || !decisions) {
    return (
      <StateBlock
        title="Decision scenarios unavailable"
        description="Scenario ranking APIs did not return a complete payload."
        tone="danger"
      />
    );
  }

  if (isBlockingDataState(simulation) || isBlockingDataState(decisions)) {
    return <DataStatePanel meta={simulation || decisions} module="decision-scenarios" />;
  }

  return (
    <DecisionOSLayout
      title="Decision Scenarios"
      subtitle="Compare strategic pathways, expected revenue change, and downside risk before selecting the next executive move."
      executiveQuestion="What if we choose a different strategy?"
      keyVerdict={`The current best-ranked option is ${topRecommendation?.decision || 'not available yet'}, with ${formatPercent(
        asNumber(topRecommendation?.deterministic_result?.confidence, 0) * 100,
        1,
      )} decision confidence.`}
      whyItMatters={`This page converts simulation output into strategy tradeoffs so leadership can compare revenue impact, margin effect, and downside probability before committing resources.`}
      recommendedAction={topRecommendation?.decision || 'Run additional scenario comparisons and then ask for an executive recommendation.'}
      provenance={provenance}
      showSampleMode={isSampleDataState(simulation || decisions)}
      sampleModeModule="decision-scenarios"
      workflowActions={[
        {
          label: 'Ask Resilytics For A Decision',
          path: '/dashboard/ask-resilytics',
          description: 'Turn the ranked options into an executive recommendation.',
          tone: 'primary',
        },
        {
          label: 'Return To Risk Drivers',
          path: '/dashboard/risk-drivers',
          description: 'Recheck the structural causes if the tradeoffs still feel unclear.',
        },
      ]}
    >
      <DataStatePanel meta={simulation || decisions} module="decision-scenarios" />

      <section className="grid gap-6 xl:grid-cols-[1.1fr_0.9fr]">
        <ExecutiveSection
          title="Best Option Right Now"
          subtitle="Start with the winning scenario before reviewing the full ranking and forecast evidence."
          density={layoutMode === 'full' ? 'default' : 'compact'}
        >
          <div className="grid gap-3 md:grid-cols-3">
            <article className="rounded-2xl border border-teal-500/20 bg-teal-500/8 p-4">
              <p className="text-xs uppercase tracking-[0.14em] text-teal-300">Winning scenario</p>
              <p className="mt-2 text-lg font-semibold text-slate-50">
                {topRecommendation?.decision || 'No winning option yet'}
              </p>
              <p className="mt-2 text-sm leading-6 text-slate-200">
                {topRecommendation?.rationale ||
                  'This option currently produces the strongest risk-adjusted score in the policy engine.'}
              </p>
            </article>
            <article className="rounded-2xl border border-slate-800 bg-slate-950/60 p-4">
              <p className="text-xs uppercase tracking-[0.14em] text-slate-500">Business impact</p>
              <p className="mt-2 text-lg font-semibold text-slate-100">
                {formatPercent(
                  asNumber(topRecommendation?.deterministic_result?.expected_revenue_delta_percent, 0),
                  2,
                )}{' '}
                revenue delta
              </p>
              <p className="mt-2 text-sm leading-6 text-slate-400">
                Margin delta {asNumber(topRecommendation?.deterministic_result?.expected_margin_delta, 0).toFixed(2)} |
                Strategy score {asNumber(topRecommendation?.strategy_score, 0).toFixed(2)}
              </p>
            </article>
            <article className="rounded-2xl border border-slate-800 bg-slate-950/60 p-4">
              <p className="text-xs uppercase tracking-[0.14em] text-slate-500">Tradeoff to watch</p>
              <p className="mt-2 text-lg font-semibold text-slate-100">
                {formatPercent(asNumber(topRecommendation?.deterministic_result?.confidence, 0) * 100, 1)} confidence
              </p>
              <p className="mt-2 text-sm leading-6 text-slate-400">
                Downside probability{' '}
                {formatPercent(asNumber(topRecommendation?.risk_profile?.downside_probability, 0) * 100, 1)} |{' '}
                {forecastHeadlineAuditable ? forecast?.output_confidence_label || 'Auditable forecast' : 'Directional only'}
              </p>
            </article>
          </div>
        </ExecutiveSection>

        <ExecutiveSection
          title="Why It Wins"
          subtitle="Use this summary to compare the winner against the current baseline before opening the full table."
          density={layoutMode === 'full' ? 'default' : 'compact'}
        >
          <div className="grid gap-3 md:grid-cols-2">
            <article className="rounded-2xl border border-slate-800 bg-slate-950/60 p-4">
              <p className="text-xs uppercase tracking-[0.14em] text-slate-500">Delta vs baseline</p>
              <p className="mt-2 text-lg font-semibold text-slate-100">
                RRS {asNumber(topScenario?.delta?.rrs, 0).toFixed(2)}
              </p>
              <p className="mt-2 text-sm leading-6 text-slate-400">
                Revenue delta {formatPercent(asNumber(topScenario?.delta?.expected_revenue_delta_percent, 0), 2)} |
                Margin delta {asNumber(topScenario?.delta?.expected_margin_delta, 0).toFixed(2)}
              </p>
            </article>
            <article className="rounded-2xl border border-slate-800 bg-slate-950/60 p-4">
              <p className="text-xs uppercase tracking-[0.14em] text-slate-500">Confidence guardrail</p>
              <p className="mt-2 text-lg font-semibold text-slate-100">
                {forecastGate?.passed ? 'Reliable enough to act' : 'Provisional recommendation'}
              </p>
              <p className="mt-2 text-sm leading-6 text-slate-400">
                {forecastGate?.reason ||
                  forecast?.calibration_warning ||
                  'Forecast calibration details were not returned for this run.'}
              </p>
            </article>
          </div>
        </ExecutiveSection>
      </section>

      <section className="grid gap-4 md:grid-cols-2 xl:grid-cols-4">
        <KpiCard
          label="Expected Revenue (3M)"
          value={formatCurrency(asNumber(forecast?.expected_total_revenue_3m, 0))}
          note={forecastHeadlineAuditable ? 'Scenario mean projection' : 'Directional forecast only'}
          compact={layoutMode !== 'full'}
        />
        <KpiCard
          label="Downside Probability"
          value={
            forecastHeadlineAuditable && downsideProbability !== null
              ? formatPercent(downsideProbability * 100, 1)
              : 'Directional only'
          }
          note={
            forecastHeadlineAuditable
              ? forecast?.output_confidence_label || 'Calibrated envelope'
              : forecast?.calibration_warning || 'Calibration gate has not passed'
          }
          compact={layoutMode !== 'full'}
        />
        <KpiCard
          label="Top Strategy Score"
          value={asNumber(topRecommendation?.strategy_score, 0).toFixed(2)}
          note={topRecommendation?.decision || 'No recommendation'}
          compact={layoutMode !== 'full'}
        />
        <KpiCard
          label="Scenario Confidence"
          value={formatPercent(asNumber(topRecommendation?.deterministic_result?.confidence, 0) * 100, 1)}
          note={forecast?.distribution_family || 'scenario model'}
          compact={layoutMode !== 'full'}
        />
      </section>

      <section className="grid gap-6 xl:grid-cols-2">
        <ExecutiveSection
          title="Audit Trail: Forecast Backtest"
          subtitle="Coverage, fold count, and the confidence gate behind this forecast"
          density={layoutMode === 'full' ? 'default' : 'compact'}
        >
          <div className="grid gap-3 md:grid-cols-2">
            <article className="rounded-xl border border-slate-800 bg-slate-950/60 p-4">
              <p className="text-xs uppercase tracking-[0.1em] text-slate-500">Confidence Gate</p>
              <p className="mt-2 text-xl font-semibold text-slate-100">{forecastGate?.passed ? 'Passed' : 'Provisional'}</p>
              <p className="mt-2 text-sm text-slate-400">{forecastGate?.reason || forecast?.calibration_warning || 'No gate rationale available.'}</p>
            </article>
            <article className="rounded-xl border border-slate-800 bg-slate-950/60 p-4">
              <p className="text-xs uppercase tracking-[0.1em] text-slate-500">Backtest Coverage</p>
              <p className="mt-2 text-xl font-semibold text-slate-100">
                {formatPercent(asNumber(forecastBacktest?.coverage_90, 0) * 100, 1)} / {formatPercent(asNumber(forecastBacktest?.coverage_95, 0) * 100, 1)}
              </p>
              <p className="mt-2 text-sm text-slate-400">
                P90 / P95 across {asNumber(forecastBacktest?.folds, 0)} folds
              </p>
            </article>
            <article className="rounded-xl border border-slate-800 bg-slate-950/60 p-4">
              <p className="text-xs uppercase tracking-[0.1em] text-slate-500">Forecast Error</p>
              <p className="mt-2 text-xl font-semibold text-slate-100">
                MAE {formatCurrency(asNumber(forecastBacktest?.mae, 0))}
              </p>
              <p className="mt-2 text-sm text-slate-400">
                RMSE {formatCurrency(asNumber(forecastBacktest?.rmse, 0))}
              </p>
            </article>
            <article className="rounded-xl border border-slate-800 bg-slate-950/60 p-4">
              <p className="text-xs uppercase tracking-[0.1em] text-slate-500">Backtest Window</p>
              <p className="mt-2 text-xl font-semibold text-slate-100">
                {asNumber(forecastBacktest?.train_window_days, 0)}d train
              </p>
              <p className="mt-2 text-sm text-slate-400">
                {asNumber(forecastBacktest?.forecast_horizon_days, 0)}d forecast horizon
              </p>
            </article>
          </div>
        </ExecutiveSection>

        <ExecutiveSection
          title="Audit Trail: Recommendation Evidence"
          subtitle="Decision guardrails and the shortlist logic behind the ranked strategies"
          density={layoutMode === 'full' ? 'default' : 'compact'}
        >
          <div className="grid gap-3 md:grid-cols-2">
            <article className="rounded-xl border border-slate-800 bg-slate-950/60 p-4">
              <p className="text-xs uppercase tracking-[0.1em] text-slate-500">Policy Engine</p>
              <p className="mt-2 text-xl font-semibold text-slate-100">{policyPreview?.model_version || 'Policy engine'}</p>
              <p className="mt-2 text-sm text-slate-400">
                Safe candidates {asNumber(policyPreview?.safe_candidate_count, 0)} | Baseline RRS{' '}
                {asNumber(policyPreview?.baseline_rrs, 0).toFixed(2)}
              </p>
            </article>
            <article className="rounded-xl border border-slate-800 bg-slate-950/60 p-4">
              <p className="text-xs uppercase tracking-[0.1em] text-slate-500">Confidence Constraint</p>
              <p className="mt-2 text-xl font-semibold text-slate-100">
                {formatPercent(asNumber(policyPreview?.policy_constraints?.min_confidence, 0) * 100, 0)} minimum
              </p>
              <p className="mt-2 text-sm text-slate-400">
                Max downside {formatPercent(asNumber(policyPreview?.policy_constraints?.max_downside_probability, 0) * 100, 0)}
              </p>
            </article>
            <article className="rounded-xl border border-slate-800 bg-slate-950/60 p-4">
              <p className="text-xs uppercase tracking-[0.1em] text-slate-500">Search Budget</p>
              <p className="mt-2 text-xl font-semibold text-slate-100">
                {asNumber(policyPreview?.policy_constraints?.iterations, 0)} iterations
              </p>
              <p className="mt-2 text-sm text-slate-400">Top {asNumber(policyPreview?.policy_constraints?.top_k, 0)} options retained</p>
            </article>
            <article className="rounded-xl border border-slate-800 bg-slate-950/60 p-4">
              <p className="text-xs uppercase tracking-[0.1em] text-slate-500">Safety Filter</p>
              <p className="mt-2 text-xl font-semibold text-slate-100">
                {policyPreview?.used_safe_filter ? 'Applied' : 'Not needed'}
              </p>
              <p className="mt-2 text-sm text-slate-400">
                Ranked options were screened before executive recommendation.
              </p>
            </article>
          </div>
        </ExecutiveSection>
      </section>

      <section className="grid gap-6 xl:grid-cols-[1.35fr_1fr]">
        <ExecutiveSection
          title="Supporting Evidence: Forecast Envelope"
          subtitle="Expected path with P10 and P90 confidence bands for the active strategy set"
          density={layoutMode === 'full' ? 'default' : 'compact'}
        >
          {projectionData.length >= 3 ? (
            <div className="w-full" style={{ height: forecastChartHeight }}>
              <ChartLegendPills
                items={[
                  { label: 'Expected path', color: chartPalette.primary },
                  { label: 'Confidence band', color: chartPalette.confidenceFill },
                  { label: 'P10 floor', color: chartPalette.secondary },
                  { label: 'P90 ceiling', color: chartPalette.positive },
                ]}
              />
              <ResponsiveContainer width="100%" height="100%">
                <LineChart data={projectionChartData} margin={{ top: 8, right: 8, left: 4, bottom: 4 }}>
                  <CartesianGrid {...baseCartesianGridProps} />
                  <XAxis {...baseXAxisProps} dataKey="label" />
                  <YAxis
                    {...baseYAxisProps}
                    width={74}
                    tickFormatter={(value) => formatAxisCurrency(asNumber(value, 0))}
                  />
                  <Tooltip
                    content={
                      <ExecutiveChartTooltip
                        valueFormatter={(value) => formatCurrency(asNumber(value, 0))}
                        nameFormatter={(name) => {
                          if (name === 'expected') return 'Expected path';
                          if (name === 'p10') return 'P10 floor';
                          if (name === 'p90') return 'P90 ceiling';
                          return 'Value';
                        }}
                      />
                    }
                  />
                  <Area
                    type="monotone"
                    dataKey="bandLower"
                    stackId="confidence-band"
                    stroke="none"
                    fill="transparent"
                    isAnimationActive={false}
                  />
                  <Area
                    type="monotone"
                    dataKey="bandRange"
                    stackId="confidence-band"
                    stroke="none"
                    fill={chartPalette.confidenceFill}
                    isAnimationActive={false}
                  />
                  <Line type="monotone" dataKey="p10" stroke={chartPalette.secondary} strokeDasharray="4 4" dot={false} name="P10" isAnimationActive={false} />
                  <Line type="monotone" dataKey="expected" stroke={chartPalette.primary} strokeWidth={2.5} dot={false} name="Expected" isAnimationActive={false} />
                  <Line type="monotone" dataKey="p90" stroke={chartPalette.positive} strokeDasharray="4 4" dot={false} name="P90" isAnimationActive={false} />
                </LineChart>
              </ResponsiveContainer>
            </div>
          ) : projectionData.length ? (
            <SparseChartState
              title="Forecast envelope is still too sparse to chart clearly"
              description="Use the summary metrics and ranked strategies until the scenario workspace accumulates a fuller forecast path."
            />
          ) : (
            <StateBlock title="No forecast envelope" description={forecast?.message || 'Projection data is not available.'} />
          )}
        </ExecutiveSection>

        <InsightPanel
          density={layoutMode === 'full' ? 'default' : 'compact'}
          problem={
            forecastHeadlineAuditable && downsideProbability !== null
              ? `The active scenario stack carries ${formatPercent(downsideProbability * 100, 1)} downside probability over 3 months.`
              : `The active scenario stack has a directional forecast only, with provisional downside signals around ${formatPercent(
                  (directionalDownsideProbability || 0) * 100,
                  1,
                )}.`
          }
          cause={`Top ranked option is ${topRecommendation?.decision || 'not available'} with ${
            forecast?.output_confidence_label || 'calibrated'
          } confidence output.`}
          impact={{
            expected_total_revenue_3m: formatCurrency(asNumber(forecast?.expected_total_revenue_3m, 0)),
            downside_probability_pct:
              forecastHeadlineAuditable && downsideProbability !== null
                ? formatPercent(downsideProbability * 100, 1)
                : 'Directional only',
            scenario_delta_rrs: asNumber(topScenario?.delta?.rrs, 0).toFixed(2),
          }}
          recommendedDecision={topRecommendation?.decision || 'Run additional strategy simulations'}
          expectedOutcome={{
            expected_revenue_delta_pct: formatPercent(
              asNumber(topRecommendation?.deterministic_result?.expected_revenue_delta_percent, 0),
              2,
            ),
            expected_margin_delta: asNumber(topRecommendation?.deterministic_result?.expected_margin_delta, 0).toFixed(2),
            calibration_warning: forecast?.calibration_warning || 'None',
          }}
        />
      </section>

      <section className="grid gap-6 xl:grid-cols-[1.1fr_0.9fr]">
        <ExecutiveSection
          title="Recommended Action Options"
          subtitle="Risk-adjusted strategy pathways ordered by expected structural benefit"
          density={layoutMode === 'full' ? 'default' : 'compact'}
        >
          {rankingRows.length ? (
            <StrategyRankingTable rows={rankingRows} emptyMessage="No strategy ranking is available." />
          ) : (
            <GuidedEmptyStatePanel {...resolveEmptyStateSpec('decision-scenarios', 'no_decisions')} />
          )}
        </ExecutiveSection>

        <ExecutiveSection
          title="Driver Explanation: Scenario Comparison"
          subtitle="How the current top scenario differs from the baseline"
          density={layoutMode === 'full' ? 'default' : 'compact'}
        >
          {topScenario ? (
            <div className="space-y-3">
              <article className="rounded-xl border border-slate-800 bg-slate-950/60 p-4">
                <p className="text-xs uppercase tracking-[0.1em] text-slate-500">Scenario</p>
                <p className="mt-2 text-xl font-semibold text-slate-100">{topScenario.decision || 'Top scenario'}</p>
              </article>
              <article className="rounded-xl border border-slate-800 bg-slate-950/60 p-4">
                <p className="text-xs uppercase tracking-[0.1em] text-slate-500">Delta RRS</p>
                <p className="mt-2 text-xl font-semibold text-slate-100">{asNumber(topScenario.delta?.rrs, 0).toFixed(2)}</p>
              </article>
              <article className="rounded-xl border border-slate-800 bg-slate-950/60 p-4">
                <p className="text-xs uppercase tracking-[0.1em] text-slate-500">Revenue Delta</p>
                <p className="mt-2 text-xl font-semibold text-slate-100">
                  {formatPercent(asNumber(topScenario.delta?.expected_revenue_delta_percent, 0), 2)}
                </p>
              </article>
              <article className="rounded-xl border border-slate-800 bg-slate-950/60 p-4">
                <p className="text-xs uppercase tracking-[0.1em] text-slate-500">Confidence</p>
                <p className="mt-2 text-xl font-semibold text-slate-100">
                  {formatPercent(asNumber(topScenario.confidence, 0) * 100, 1)}
                </p>
              </article>
            </div>
          ) : (
            <GuidedEmptyStatePanel {...resolveEmptyStateSpec('decision-scenarios', 'no_decisions')} />
          )}
        </ExecutiveSection>
      </section>
    </DecisionOSLayout>
  );
}
