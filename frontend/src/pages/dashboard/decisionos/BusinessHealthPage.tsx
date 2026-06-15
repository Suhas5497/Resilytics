import { useEffect, useMemo } from 'react';
import {
  Bar,
  BarChart,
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
import { InsightPanel } from '../../../components/decisionos/InsightPanel';
import { KpiCard } from '../../../components/decisionos/KpiCard';
import { StrategyRankingTable } from '../../../components/decisionos/StrategyRankingTable';
import { GuidedEmptyStatePanel } from '../../../components/decisionos/GuidedEmptyStatePanel';
import { ExecutiveSection } from '../../../components/decisionos/ExecutiveSection';
import {
  ExecutiveChartTooltip,
  SparseChartState,
} from '../../../components/decisionos/chartSystem';
import {
  baseCartesianGridProps,
  baseXAxisProps,
  baseYAxisProps,
  chartPalette,
} from '../../../components/decisionos/chartTheme';
import { ExecutivePageSkeleton } from '../../../components/decisionos/ExecutivePageSkeleton';
import { StateBlock } from '../../../components/common/StateBlock';
import { DecisionOSLayout } from '../../../components/layout/DecisionOSLayout';
import { resolveEmptyStateSpec } from '../../../features/decisionos/emptyStates';
import { useBusinessHealth } from '../../../features/decisionos/hooks';
import { formatPercent, titleCase } from '../../../lib/format';
import {
  asNumber,
  asNullableNumber,
  historyWindowSize,
  isBlockingDataState,
  isForecastHeadlineAuditable,
  isSampleDataState,
  resolveLayoutDensityMode,
  riskClass,
  shortDateLabel,
} from './utils';

export function BusinessHealthPage() {
  const { selectedTimeRange, setMetadata, setActiveScenario } = useIntelligenceContext();
  const { executive, decisions, isLoading, isError } = useBusinessHealth();
  const provenance = executive?.provenance;
  const forecastBacktest = executive?.forecast?.backtest;
  const forecastGate = executive?.forecast?.confidence_gate;
  const policyPreview = decisions?.policy_preview;
  const forecastHeadlineAuditable = isForecastHeadlineAuditable(executive?.forecast);

  const rdiScore = asNumber(executive?.explain?.rdi_score, 0);
  const downsideProbability = asNullableNumber(executive?.forecast?.downside_probability_3m);
  const directionalDownsideProbability = asNullableNumber(executive?.forecast?.directional_downside_probability_3m);
  const displayedDownsideProbability = forecastHeadlineAuditable
    ? (downsideProbability ?? directionalDownsideProbability ?? 0)
    : (directionalDownsideProbability ?? 0);
  const driftScore = asNumber(executive?.drift?.drift_score, 0);
  const riskDriver = titleCase(String(executive?.narrative?.primary_risk_driver || 'mixed'));
  const topRecommendation = decisions?.policy_preview?.recommendations?.[0];
  const recommendationConfidence = asNumber(topRecommendation?.deterministic_result?.confidence, 0);
  const historyPoints = useMemo(() => {
    const windowSize = historyWindowSize(selectedTimeRange);
    return (executive?.rdi_history ?? []).slice(-windowSize).map((point) => ({
      label: shortDateLabel(point.snapshot_date),
      score: asNumber(point.rdi_score, 0),
    }));
  }, [executive?.rdi_history, selectedTimeRange]);

  const driverData = useMemo(
    () => [
      {
        label: 'Structural',
        value: asNumber(executive?.risk?.structural_risk_index, 0),
      },
      {
        label: 'Growth',
        value: asNumber(executive?.risk?.growth_fragility_index, 0),
      },
      {
        label: 'Concentration',
        value: asNumber(executive?.risk?.concentration_risk_index, 0),
      },
      {
        label: 'Operational',
        value: asNumber(executive?.risk?.operational_risk_index, 0),
      },
    ],
    [executive?.risk],
  );

  const rankingRows = useMemo(
    () =>
      (decisions?.policy_preview?.recommendations ?? []).slice(0, 4).map((item, index) => ({
        rank: index + 1,
        name: item.decision || `Strategy ${index + 1}`,
        score: asNumber(item.strategy_score, 0),
        revenueDeltaPct: asNumber(item.deterministic_result?.expected_revenue_delta_percent, 0),
        marginDeltaBps: asNumber(item.deterministic_result?.expected_margin_delta, 0) * 100,
        downsideProbability: asNumber(item.risk_profile?.downside_probability, 0) * 100,
        confidence: asNumber(item.deterministic_result?.confidence, 0) * 100,
      })),
    [decisions?.policy_preview?.recommendations],
  );
  const layoutMode = useMemo(
    () => resolveLayoutDensityMode([historyPoints.length, rankingRows.length, executive?.narrative?.tactical_action]),
    [executive?.narrative?.tactical_action, historyPoints.length, rankingRows.length],
  );
  const chartHeight = layoutMode === 'full' ? 320 : 244;
  const driverChartHeight = layoutMode === 'full' ? 280 : 232;

  useEffect(() => {
    const latestHistory = executive?.rdi_history?.[executive.rdi_history.length - 1];
    const coverageWindow =
      provenance?.data_coverage_days && provenance?.data_window_start && provenance?.data_window_end
        ? `${provenance.data_coverage_days} days · ${provenance.data_window_start} to ${provenance.data_window_end}`
        : executive?.rdi_history?.length
          ? `${executive.rdi_history.length} snapshots loaded`
          : selectedTimeRange;
    setMetadata({
      modelVersion: String(provenance?.model_version || latestHistory?.model_version || 'EXECUTIVE_v1'),
      lastRecalculated: provenance?.last_calculated_at
        ? new Date(provenance.last_calculated_at).toLocaleString()
        : latestHistory?.snapshot_date
        ? new Date(latestHistory.snapshot_date).toLocaleString()
        : 'Awaiting refresh',
      dataCoverageWindow: coverageWindow,
    });
    setActiveScenario('Baseline');
  }, [executive?.rdi_history, provenance, selectedTimeRange, setActiveScenario, setMetadata]);

  if (isLoading) {
    return (
      <ExecutivePageSkeleton
        title="Business Health"
        subtitle="Preparing executive health signals, structural trajectory, and ranked actions."
      />
    );
  }

  if (isError || !executive) {
    return (
      <StateBlock
        title="Business health unavailable"
        description="Executive overview APIs did not return a valid payload."
        tone="danger"
      />
    );
  }

  if (isBlockingDataState(executive)) {
    return <DataStatePanel meta={executive} module="business-health" />;
  }

  return (
    <DecisionOSLayout
      title="Business Health"
      subtitle="Start with the current operating posture, understand what the latest intelligence says, and move directly into the next decision step."
      executiveQuestion="What is happening in the business right now?"
      keyVerdict={
        forecastHeadlineAuditable && downsideProbability !== null
          ? `Business health is ${riskClass(rdiScore).toLowerCase()} with ${formatPercent(
              downsideProbability * 100,
              1,
            )} downside probability over the next 3 months.`
          : `Business health is ${riskClass(rdiScore).toLowerCase()}. Forecast intervals are directional — showing trend and likely range while backtest coverage builds.`
      }
      whyItMatters={`The current posture is being shaped primarily by ${riskDriver.toLowerCase()} and a drift score of ${driftScore.toFixed(
        2,
      )}, which means leadership should verify whether this is a temporary fluctuation or a structural shift.`}
      recommendedAction={
        topRecommendation?.decision ||
        executive.narrative?.tactical_action ||
        'Move into Risk Drivers to understand what is changing before choosing a strategy.'
      }
      provenance={provenance}
      showSampleMode={isSampleDataState(executive)}
      sampleModeModule="business-health"
      workflowActions={[
        {
          label: 'Investigate Risk Drivers',
          path: '/dashboard/risk-drivers',
          description: 'Trace the structural reasons behind the current health verdict.',
          tone: 'primary',
        },
        {
          label: 'Compare Decision Scenarios',
          path: '/dashboard/decision-scenarios',
          description: 'Test which strategic option improves the current posture most safely.',
        },
      ]}
    >
      <DataStatePanel meta={executive} module="business-health" />

      <section className="grid gap-4 md:grid-cols-2 xl:grid-cols-4">
        <KpiCard
          label="Revenue Durability Index"
          value={rdiScore.toFixed(2)}
          note={`${riskClass(rdiScore)} posture`}
          compact={layoutMode !== 'full'}
        />
        <KpiCard
          label="Downside Probability"
          value={
            forecastHeadlineAuditable && downsideProbability !== null
              ? formatPercent(downsideProbability * 100, 1)
              : 'Directional signal'
          }
          note={
            forecastHeadlineAuditable
              ? '3-month adverse outcome likelihood'
              : executive?.forecast?.calibration_warning || 'Backtest gate has not passed yet'
          }
          compact={layoutMode !== 'full'}
        />
        <KpiCard
          label="Primary Risk Driver"
          value={riskDriver}
          note={`Drift score ${driftScore.toFixed(2)}`}
          compact={layoutMode !== 'full'}
        />
        <KpiCard
          label="Decision Confidence"
          value={formatPercent(recommendationConfidence * 100, 1)}
          note={topRecommendation?.decision || 'No ranked recommendation'}
          compact={layoutMode !== 'full'}
        />
      </section>

      <section className="grid gap-6 xl:grid-cols-2">
        <ExecutiveSection
          title="Audit Trail: Forecast Confidence"
          subtitle="Backtest quality and the gate behind the current forecast label"
          density={layoutMode === 'full' ? 'default' : 'compact'}
        >
          <div className="grid gap-3 md:grid-cols-2">
            <article className="rounded-xl border border-slate-800 bg-slate-950/60 p-4">
              <p className="text-xs uppercase tracking-[0.1em] text-slate-500">Confidence Gate</p>
              <p className="mt-2 text-xl font-semibold text-slate-100">{forecastGate?.passed ? 'Passed' : 'Provisional'}</p>
              <p className="mt-2 text-sm text-slate-400">{forecastGate?.reason || executive?.forecast?.calibration_warning || 'No gate detail available.'}</p>
            </article>
            <article className="rounded-xl border border-slate-800 bg-slate-950/60 p-4">
              <p className="text-xs uppercase tracking-[0.1em] text-slate-500">Coverage</p>
              <p className="mt-2 text-xl font-semibold text-slate-100">
                {formatPercent(asNumber(forecastBacktest?.coverage_90, 0) * 100, 1)} / {formatPercent(asNumber(forecastBacktest?.coverage_95, 0) * 100, 1)}
              </p>
              <p className="mt-2 text-sm text-slate-400">
                P90 / P95 across {asNumber(forecastBacktest?.folds, 0)} backtest folds
              </p>
            </article>
          </div>
        </ExecutiveSection>

        <ExecutiveSection
          title="Audit Trail: Recommendation Guardrails"
          subtitle="The policy constraints used before the action list was ranked"
          density={layoutMode === 'full' ? 'default' : 'compact'}
        >
          <div className="grid gap-3 md:grid-cols-2">
            <article className="rounded-xl border border-slate-800 bg-slate-950/60 p-4">
              <p className="text-xs uppercase tracking-[0.1em] text-slate-500">Policy Model</p>
              <p className="mt-2 text-xl font-semibold text-slate-100">{policyPreview?.model_version || 'Policy engine'}</p>
              <p className="mt-2 text-sm text-slate-400">
                Safe shortlist {asNumber(policyPreview?.safe_candidate_count, 0)} | Filter{' '}
                {policyPreview?.used_safe_filter ? 'enabled' : 'not required'}
              </p>
            </article>
            <article className="rounded-xl border border-slate-800 bg-slate-950/60 p-4">
              <p className="text-xs uppercase tracking-[0.1em] text-slate-500">Decision Guardrails</p>
              <p className="mt-2 text-xl font-semibold text-slate-100">
                {formatPercent(asNumber(policyPreview?.policy_constraints?.min_confidence, 0) * 100, 0)} minimum confidence
              </p>
              <p className="mt-2 text-sm text-slate-400">
                Max downside {formatPercent(asNumber(policyPreview?.policy_constraints?.max_downside_probability, 0) * 100, 0)} | Iterations{' '}
                {asNumber(policyPreview?.policy_constraints?.iterations, 0)}
              </p>
            </article>
          </div>
        </ExecutiveSection>
      </section>

      <section className="grid gap-6 xl:grid-cols-[1.35fr_0.95fr]">
        <ExecutiveSection
          title="Supporting Evidence: Health Trajectory"
          subtitle="How the business health verdict has moved across the selected executive window"
          density={layoutMode === 'full' ? 'default' : 'compact'}
        >
          {historyPoints.length >= 3 ? (
            <div className="w-full" style={{ height: chartHeight }}>
              <ResponsiveContainer width="100%" height="100%">
                <LineChart data={historyPoints} margin={{ top: 8, right: 8, left: 4, bottom: 4 }}>
                  <CartesianGrid {...baseCartesianGridProps} />
                  <XAxis {...baseXAxisProps} dataKey="label" />
                  <YAxis {...baseYAxisProps} domain={[0, 100]} />
                  <Tooltip
                    content={
                      <ExecutiveChartTooltip
                        valueFormatter={(value) => Number(value || 0).toFixed(2)}
                        nameFormatter={() => 'Health score'}
                      />
                    }
                  />
                  <Line type="monotone" dataKey="score" stroke={chartPalette.primary} strokeWidth={2.5} dot={false} isAnimationActive={false} />
                </LineChart>
              </ResponsiveContainer>
            </div>
          ) : historyPoints.length ? (
            <SparseChartState
              title="Health trajectory needs more history to be charted clearly"
              description="The current verdict is reliable, but a fuller trend needs at least three snapshots in the selected window."
            />
          ) : (
            <GuidedEmptyStatePanel
              {...resolveEmptyStateSpec('business-health', 'no_history')}
            />
          )}
        </ExecutiveSection>

        <InsightPanel
          density={layoutMode === 'full' ? 'default' : 'compact'}
          problem={`Revenue durability is ${riskClass(rdiScore).toLowerCase()} with downside probability at ${formatPercent(
            displayedDownsideProbability * 100,
            1,
          )}${forecastHeadlineAuditable ? '.' : '. Forecast intervals show direction and range; precise downside thresholds pending calibration.'}`}
          cause={`Primary risk is ${riskDriver}. Drift is currently ${String(executive.drift?.alert_flag || 'not flagged')}.`}
          impact={{
            rdi_score: rdiScore.toFixed(2),
            downside_probability_pct:
              forecastHeadlineAuditable && downsideProbability !== null
                ? formatPercent(downsideProbability * 100, 1)
                : 'Directional signal',
            drift_score: driftScore.toFixed(2),
            risk_class: riskClass(rdiScore),
          }}
          recommendedDecision={topRecommendation?.decision || executive.narrative?.tactical_action}
          expectedOutcome={{
            recommendation_confidence_pct: formatPercent(recommendationConfidence * 100, 1),
            expected_revenue_delta_pct: formatPercent(
              asNumber(topRecommendation?.deterministic_result?.expected_revenue_delta_percent, 0),
              2,
            ),
            expected_margin_delta: asNumber(topRecommendation?.deterministic_result?.expected_margin_delta, 0).toFixed(2),
          }}
        />
      </section>

      <section className="grid gap-6 xl:grid-cols-[0.9fr_1.1fr]">
        <ExecutiveSection
          title="Driver Explanation: Risk Driver Mix"
          subtitle="Which structural pressures are currently shaping the health verdict"
          density={layoutMode === 'full' ? 'default' : 'compact'}
        >
            <div className="w-full" style={{ height: driverChartHeight }}>
              <ResponsiveContainer width="100%" height="100%">
                <BarChart data={driverData} margin={{ top: 8, right: 8, left: 4, bottom: 4 }}>
                <CartesianGrid {...baseCartesianGridProps} />
                <XAxis {...baseXAxisProps} dataKey="label" />
                <YAxis {...baseYAxisProps} domain={[0, 100]} />
                <Tooltip
                  content={
                    <ExecutiveChartTooltip
                      valueFormatter={(value) => Number(value || 0).toFixed(2)}
                      nameFormatter={() => 'Driver score'}
                    />
                  }
                />
                <Bar dataKey="value" fill="#0f766e" radius={[8, 8, 0, 0]} isAnimationActive={false} />
              </BarChart>
            </ResponsiveContainer>
          </div>
        </ExecutiveSection>

        <ExecutiveSection
          title="Recommended Action Options"
          subtitle="The best currently ranked next moves from the strategy engine"
          density={layoutMode === 'full' ? 'default' : 'compact'}
        >
          {isBlockingDataState(decisions) ? (
            <DataStatePanel meta={decisions} module="decision-scenarios" actionHref="/dashboard/onboarding" />
          ) : rankingRows.length ? (
            <StrategyRankingTable rows={rankingRows} emptyMessage="No ranked strategies available for this tenant." />
          ) : (
            <GuidedEmptyStatePanel
              {...resolveEmptyStateSpec('decision-scenarios', 'no_decisions')}
            />
          )}
        </ExecutiveSection>
      </section>
    </DecisionOSLayout>
  );
}
