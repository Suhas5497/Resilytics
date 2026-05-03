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
import { ExecutiveSection } from '../../../components/decisionos/ExecutiveSection';
import { GuidedEmptyStatePanel } from '../../../components/decisionos/GuidedEmptyStatePanel';
import { InsightPanel } from '../../../components/decisionos/InsightPanel';
import { KpiCard } from '../../../components/decisionos/KpiCard';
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
import { useRiskDrivers } from '../../../features/decisionos/hooks';
import { formatPercent, titleCase } from '../../../lib/format';
import {
  asNumber,
  historyWindowSize,
  isBlockingDataState,
  isSampleDataState,
  readableKey,
  resolveLayoutDensityMode,
  shortDateLabel,
} from './utils';

function flattenScalars(value: unknown, prefix = ''): Array<{ key: string; value: number | string }> {
  if (!value || typeof value !== 'object' || Array.isArray(value)) {
    return [];
  }

  return Object.entries(value as Record<string, unknown>).flatMap(([key, nested]) => {
    const composed = prefix ? `${prefix}_${key}` : key;
    if (typeof nested === 'number' || typeof nested === 'string') {
      return [{ key: composed, value: nested }];
    }
    return flattenScalars(nested, composed);
  });
}

export function RiskDriversPage() {
  const { selectedTimeRange, setMetadata, setActiveScenario } = useIntelligenceContext();
  const { executive, risk, drift, isLoading, isError } = useRiskDrivers();
  const provenance = risk?.provenance || executive?.provenance || drift?.provenance || null;

  const structuralRisk = asNumber(executive?.risk?.structural_risk_index, 0);
  const concentrationRisk = asNumber(executive?.risk?.concentration_risk_index, 0);
  const operationalRisk = asNumber(executive?.risk?.operational_risk_index, 0);
  const growthFragility = asNumber(executive?.risk?.growth_fragility_index, 0);
  const driftScore = asNumber(drift?.current_drift?.drift_score ?? executive?.drift?.drift_score, 0);
  const driftFlag = String(drift?.current_drift?.alert_flag || executive?.drift?.alert_flag || 'N/A');

  const driverData = useMemo(
    () => [
      { label: 'Structural', value: structuralRisk },
      { label: 'Concentration', value: concentrationRisk },
      { label: 'Operational', value: operationalRisk },
      { label: 'Growth', value: growthFragility },
      { label: 'Drift', value: driftScore },
    ],
    [concentrationRisk, driftScore, growthFragility, operationalRisk, structuralRisk],
  );

  const driftHistory = useMemo(() => {
    const windowSize = historyWindowSize(selectedTimeRange);
    return (drift?.history ?? []).slice(-windowSize).map((item) => ({
      label: shortDateLabel(item.drift_date),
      score: asNumber(item.drift_score, 0),
    }));
  }, [drift?.history, selectedTimeRange]);

  const evidenceRows = useMemo(() => {
    const rows = flattenScalars(risk).filter((item) => typeof item.value === 'number').slice(0, 8);
    return rows.map((item) => ({
      label: readableKey(item.key),
      value:
        typeof item.value === 'number' && Number.isFinite(item.value)
          ? item.value.toFixed(2)
          : String(item.value),
    }));
  }, [risk]);

  const topDriver = useMemo(() => {
    return [...driverData].sort((left, right) => right.value - left.value)[0];
  }, [driverData]);
  const layoutMode = useMemo(
    () => resolveLayoutDensityMode([driftHistory.length, evidenceRows.length, topDriver?.value]),
    [driftHistory.length, evidenceRows.length, topDriver?.value],
  );
  const driverChartHeight = layoutMode === 'full' ? 320 : 240;
  const driftChartHeight = layoutMode === 'full' ? 280 : 220;

  useEffect(() => {
    setMetadata({
      modelVersion: String(provenance?.model_version || 'RISK_DRIVERS_v1'),
      lastRecalculated: provenance?.last_calculated_at
        ? new Date(provenance.last_calculated_at).toLocaleString()
        : 'Awaiting refresh',
      dataCoverageWindow:
        provenance?.data_coverage_days && provenance?.data_window_start && provenance?.data_window_end
          ? `${provenance.data_coverage_days} days · ${provenance.data_window_start} to ${provenance.data_window_end}`
          : selectedTimeRange,
    });
    setActiveScenario('Risk Diagnosis');
  }, [provenance, selectedTimeRange, setActiveScenario, setMetadata]);

  if (isLoading) {
    return (
      <ExecutivePageSkeleton
        title="Risk Drivers"
        subtitle="Preparing root-cause risk decomposition, drift evidence, and structural driver signals."
        metricCount={5}
      />
    );
  }

  if (isError || !executive) {
    return (
      <StateBlock
        title="Risk drivers unavailable"
        description="Structural risk and drift payloads are not available."
        tone="danger"
      />
    );
  }

  if (isBlockingDataState(executive) || isBlockingDataState(risk)) {
    return <DataStatePanel meta={risk || executive} module="risk-drivers" />;
  }

  return (
    <DecisionOSLayout
      title="Risk Drivers"
      subtitle="Explain why the current posture is changing, where exposure is concentrated, and which driver deserves executive attention first."
      executiveQuestion="Why is the operating posture changing?"
      keyVerdict={`The strongest current pressure is ${topDriver?.label?.toLowerCase() || 'mixed exposure'}, with a ${driftFlag.toLowerCase()} drift signal reinforcing the diagnosis.`}
      whyItMatters={`If ${topDriver?.label?.toLowerCase() || 'the leading driver'} remains elevated, leadership risks reacting to symptoms instead of the structural source of the problem.`}
      recommendedAction={`Validate ${topDriver?.label || 'the dominant driver'} through downside simulation before committing to a mitigation strategy.`}
      provenance={provenance}
      showSampleMode={isSampleDataState(risk || executive || drift)}
      sampleModeModule="risk-drivers"
      workflowActions={[
        {
          label: 'Stress Test The Risk',
          path: '/dashboard/shock-simulator',
          description: 'Simulate what happens if this driver worsens under a downside event.',
          tone: 'primary',
        },
        {
          label: 'Compare Strategy Responses',
          path: '/dashboard/decision-scenarios',
          description: 'Evaluate which strategic path best reduces the current driver stack.',
        },
      ]}
    >
      <DataStatePanel meta={risk || executive} module="risk-drivers" />

      <section className="grid gap-4 md:grid-cols-2 xl:grid-cols-3">
        <KpiCard
          label="Structural Risk"
          value={structuralRisk.toFixed(2)}
          note="Primary fragility index"
          compact={layoutMode !== 'full'}
        />
        <KpiCard
          label="Concentration Risk"
          value={concentrationRisk.toFixed(2)}
          note="Dependency pressure"
          compact={layoutMode !== 'full'}
        />
        <KpiCard
          label="Operational Volatility"
          value={operationalRisk.toFixed(2)}
          note="Execution variance"
          compact={layoutMode !== 'full'}
        />
        <KpiCard
          label="Growth Fragility"
          value={growthFragility.toFixed(2)}
          note="Stability under scale"
          compact={layoutMode !== 'full'}
        />
        <KpiCard
          label="Drift Alert"
          value={driftFlag}
          note={`Drift score ${driftScore.toFixed(2)}`}
          compact={layoutMode !== 'full'}
        />
      </section>

      <section className="grid gap-6 xl:grid-cols-[1.2fr_1fr]">
        <ExecutiveSection
          title="Supporting Evidence: Driver Decomposition"
          subtitle="How the current risk stack is split across the core structural drivers"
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
                <Bar dataKey="value" fill={chartPalette.secondary} radius={[8, 8, 0, 0]} isAnimationActive={false} />
              </BarChart>
            </ResponsiveContainer>
          </div>
        </ExecutiveSection>

        <InsightPanel
          density={layoutMode === 'full' ? 'default' : 'compact'}
          problem={`The risk stack is led by ${topDriver?.label.toLowerCase() || 'mixed exposure'} and a ${driftFlag.toLowerCase()} drift flag.`}
          cause={`Top driver ${topDriver?.label || 'N/A'} is registering ${topDriver?.value.toFixed(2) || '0.00'}, while drift is ${driftScore.toFixed(
            2,
          )}.`}
          impact={{
            structural_risk: structuralRisk.toFixed(2),
            concentration_risk: concentrationRisk.toFixed(2),
            operational_volatility: operationalRisk.toFixed(2),
            drift_score: driftScore.toFixed(2),
          }}
          recommendedDecision={`Prioritize ${topDriver?.label || 'structural'} mitigation before accelerating growth commitments.`}
          expectedOutcome={{
            target_driver_reduction: formatPercent(Math.max(topDriver?.value || 0, 0) * 0.15, 1),
            monitoring_focus: titleCase(String(executive.narrative?.primary_risk_driver || topDriver?.label || 'mixed')),
          }}
        />
      </section>

      <section className="grid gap-6 xl:grid-cols-[1fr_1fr]">
        <ExecutiveSection
          title="Supporting Evidence: Drift Timeline"
          subtitle="How the structural drift signal has changed across the selected context window"
          density={layoutMode === 'full' ? 'default' : 'compact'}
        >
          {isBlockingDataState(drift) ? (
            <DataStatePanel meta={drift} module="risk-drivers" actionHref="/dashboard/onboarding" />
          ) : driftHistory.length >= 3 ? (
            <div className="w-full" style={{ height: driftChartHeight }}>
              <ResponsiveContainer width="100%" height="100%">
                <LineChart data={driftHistory} margin={{ top: 8, right: 8, left: 4, bottom: 4 }}>
                  <CartesianGrid {...baseCartesianGridProps} />
                  <XAxis {...baseXAxisProps} dataKey="label" />
                  <YAxis {...baseYAxisProps} domain={[0, 100]} />
                  <Tooltip
                    content={
                      <ExecutiveChartTooltip
                        valueFormatter={(value) => Number(value || 0).toFixed(2)}
                        nameFormatter={() => 'Drift score'}
                      />
                    }
                  />
                  <Line type="monotone" dataKey="score" stroke={chartPalette.accent} strokeWidth={2.5} dot={false} isAnimationActive={false} />
                </LineChart>
              </ResponsiveContainer>
            </div>
          ) : driftHistory.length ? (
            <SparseChartState
              title="Drift history is too thin for a reliable trend line"
              description="Use the current drift score and analytical evidence until more snapshots accumulate."
            />
          ) : (
            <GuidedEmptyStatePanel {...resolveEmptyStateSpec('risk-drivers', 'no_history')} />
          )}
        </ExecutiveSection>

        <ExecutiveSection
          title="Driver Explanation: Analytical Evidence"
          subtitle="The specific metrics that explain why this driver stack matters now"
          density={layoutMode === 'full' ? 'default' : 'compact'}
        >
          {evidenceRows.length ? (
            <div className="grid gap-3 md:grid-cols-2">
              {evidenceRows.map((row) => (
                <article key={row.label} className="rounded-xl border border-slate-800 bg-slate-950/60 p-4">
                  <p className="text-xs uppercase tracking-[0.1em] text-slate-500">{row.label}</p>
                  <p className="mt-2 text-2xl font-semibold text-slate-100">{row.value}</p>
                </article>
              ))}
            </div>
          ) : (
            <GuidedEmptyStatePanel
              {...resolveEmptyStateSpec('risk-drivers', 'insufficient_data', risk || executive)}
            />
          )}
        </ExecutiveSection>
      </section>
    </DecisionOSLayout>
  );
}
