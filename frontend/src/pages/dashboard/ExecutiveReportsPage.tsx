import { useEffect, useMemo, useRef, useState } from 'react';
import { useNavigate } from 'react-router-dom';
import { useQuery, useQueryClient } from '@tanstack/react-query';
import {
  AlertTriangle,
  ArrowDownRight,
  ArrowUpRight,
  BrainCircuit,
  Download,
  RefreshCw,
  Sparkles,
  Target,
} from 'lucide-react';
import {
  Area,
  AreaChart,
  CartesianGrid,
  Line,
  LineChart,
  ReferenceLine,
  ResponsiveContainer,
  Tooltip,
  XAxis,
  YAxis,
} from 'recharts';

import { buildDashboardScopeKey, useDashboardScopeParams } from '../../app/dashboardScope';
import { useIntelligenceContext } from '../../app/IntelligenceContext';
import { DataStatePanel } from '../../components/decisionos/DataStatePanel';
import {
  ChartLegendPills,
  ExecutiveChartTooltip,
  SparseChartState,
} from '../../components/decisionos/chartSystem';
import {
  baseCartesianGridProps,
  baseXAxisProps,
  baseYAxisProps,
  chartPalette,
  withConfidenceBand,
} from '../../components/decisionos/chartTheme';
import { GuidedEmptyStatePanel } from '../../components/decisionos/GuidedEmptyStatePanel';
import { SampleModeCallout } from '../../components/decisionos/SampleModeCallout';
import { TrustMetadataStrip } from '../../components/decisionos/TrustMetadataStrip';
import { ExecutivePageSkeleton } from '../../components/decisionos/ExecutivePageSkeleton';
import { Panel } from '../../components/common/Panel';
import { StateBlock } from '../../components/common/StateBlock';
import { DocumentContextStrip } from '../../components/reporting/DocumentContextStrip';
import { resolveEmptyStateSpec } from '../../features/decisionos/emptyStates';
import { useDataFreshness } from '../../features/onboarding/hooks';
import type { DashboardDataStateMeta } from '../../features/decisionos/types';
import { getDashboardSection } from '../../lib/api';
import { downloadJsonFile, exportElementToPdf, exportExecutiveSummaryPdf } from '../../lib/export';
import { formatAxisCurrency, formatCurrency, formatPercent, monthLabel } from '../../lib/format';
import {
  isSampleDataState,
  resolveForecastDownsideDisplay,
  resolveMetadataCoverageWindow,
  resolveMetadataLastRecalculated,
  resolveMetadataModelVersion,
} from './decisionos/utils';

const DASHBOARD_QUERY_OPTIONS = {
  staleTime: 30_000,
  refetchOnWindowFocus: false,
  placeholderData: <T,>(previousData: T | undefined) => previousData,
} as const;

interface RiskPayload {
  structural_risk_index?: number;
  operational_risk_index?: number;
  concentration_risk_index?: number;
  growth_fragility_index?: number;
  portfolio_risk_index?: number;
}

interface ExplainPayload {
  rdi_score?: number;
  dominant_contributor?: string;
  dominant_sensitivity_driver?: string;
  component_contribution_percent?: Record<string, number>;
  snapshot_deltas?: {
    delta_rdi_score?: number;
  };
}

interface NarrativePayload {
  executive_brief?: string;
  primary_risk_driver?: string;
  secondary_risk?: string;
  tactical_action?: string;
  stability_outlook?: string;
}

interface DriftPayload {
  message?: string;
  drift_score?: number;
  alert_flag?: string;
}

interface ForecastProjectionPoint {
  year?: number;
  month?: number;
  expected_revenue?: number;
  p10_revenue?: number;
  p90_revenue?: number;
}

interface ForecastPayload {
  message?: string;
  expected_total_revenue_3m?: number;
  downside_probability_3m?: number;
  projection_horizon_days?: number;
  projection_3m?: ForecastProjectionPoint[];
}

interface ExecutivePayload extends DashboardDataStateMeta {
  risk?: RiskPayload;
  explain?: ExplainPayload;
  narrative?: NarrativePayload;
  drift?: DriftPayload;
  forecast?: ForecastPayload;
  rdi_history?: RdiHistoryPoint[];
}

interface RdiHistoryPoint {
  snapshot_date?: string;
  rdi_score?: number;
  model_version?: string;
}

interface MonthlyTrendPoint {
  year?: number;
  month?: number;
  revenue?: number;
  orders?: number;
  growth_rate?: number | null;
  moving_avg_3m?: number;
}

interface GrowthMetricsPayload {
  average_monthly_growth?: number;
  growth_std_dev?: number;
  positive_growth_month_ratio_percent?: number;
}

interface GrowthPayload extends DashboardDataStateMeta {
  growth_metrics?: GrowthMetricsPayload;
  monthly_trend?: MonthlyTrendPoint[];
  forecast_3m?: ForecastPayload;
}

interface DriftHistoryPoint {
  drift_date?: string;
  drift_score?: number;
  alert_flag?: string;
}

interface DriftMonitorPayload extends DashboardDataStateMeta {
  current_drift?: DriftPayload;
  history?: DriftHistoryPoint[];
}

interface PolicyRecommendation {
  decision?: string;
  rationale?: string;
  strategy_score?: number;
  is_safe_policy?: boolean;
  deterministic_result?: {
    expected_revenue_delta_percent?: number;
    expected_margin_delta?: number;
    confidence?: number;
  };
  risk_profile?: {
    downside_probability?: number;
    std_dev?: number;
  };
}

interface PolicyPreviewPayload {
  regime?: string;
  safe_candidate_count?: number;
  used_safe_filter?: boolean;
  recommendations?: PolicyRecommendation[];
  message?: string;
}

interface RecentDecision {
  id?: number;
  decision_type?: string;
  decision_status?: string;
  predicted_revenue_delta?: number;
  predicted_margin_delta?: number;
  simulation_confidence?: number;
  created_at?: string | null;
}

interface DecisionsPayload extends DashboardDataStateMeta {
  policy_preview?: PolicyPreviewPayload;
  scenario_comparison?: ScenarioComparison[];
  impact_tracking?: ImpactTrackingPayload;
  recent_decisions?: RecentDecision[];
}

interface ScenarioComparison {
  decision?: string;
  before?: {
    rrs?: number;
    component_contributions?: Record<string, number>;
  };
  after?: {
    rrs?: number;
    component_contributions?: Record<string, number>;
  };
  delta?: {
    rrs?: number;
    expected_revenue_delta_percent?: number;
    expected_margin_delta?: number;
  };
  confidence?: number;
  downside_probability?: number;
  strategy_score?: number;
  is_safe_policy?: boolean;
}

interface ImpactTrackingPayload {
  evaluated_decision_count?: number;
  pending_decision_count?: number;
  mean_absolute_prediction_error?: number;
  direction_accuracy_percent?: number;
  avg_predicted_revenue_delta_percent?: number;
  avg_actual_revenue_delta_percent?: number;
}

interface TrendChartPoint {
  label: string;
  revenue: number;
  movingAvg: number;
}

interface ForecastChartPoint {
  label: string;
  expected: number;
  p10: number;
  p90: number;
}

interface DriftChartPoint {
  label: string;
  score: number;
}

interface RdiHistoryChartPoint {
  label: string;
  score: number;
}

function asNumber(value: unknown, fallback = 0): number {
  if (typeof value === 'number') {
    return Number.isFinite(value) ? value : fallback;
  }
  if (typeof value === 'string') {
    const parsed = Number(value);
    return Number.isFinite(parsed) ? parsed : fallback;
  }
  return fallback;
}

function riskLabel(score: number): string {
  if (score >= 75) return 'Critical Risk';
  if (score >= 55) return 'Elevated Risk';
  if (score >= 35) return 'Guarded Risk';
  return 'Stable Risk';
}

function riskTone(score: number): 'critical' | 'elevated' | 'guarded' | 'stable' {
  if (score >= 75) return 'critical';
  if (score >= 55) return 'elevated';
  if (score >= 35) return 'guarded';
  return 'stable';
}

function shortMonthYear(month?: number, year?: number): string {
  const m = monthLabel(month);
  if (!year) {
    return m;
  }
  return `${m} '${String(year).slice(-2)}`;
}

function shortDateLabel(dateValue?: string): string {
  if (!dateValue) {
    return '-';
  }
  const parsed = new Date(dateValue);
  if (Number.isNaN(parsed.valueOf())) {
    return dateValue;
  }
  return parsed.toLocaleDateString('en-US', { month: 'short', day: 'numeric' });
}

function dateTimeLabel(dateValue?: string | null): string {
  if (!dateValue) {
    return '-';
  }
  const parsed = new Date(dateValue);
  if (Number.isNaN(parsed.valueOf())) {
    return dateValue;
  }
  return parsed.toLocaleString();
}

export function ExecutiveReportsPage() {
  const navigate = useNavigate();
  const queryClient = useQueryClient();
  const dashboardRef = useRef<HTMLDivElement | null>(null);
  const { setMetadata } = useIntelligenceContext();
  const scopeParams = useDashboardScopeParams();
  const scopeKey = buildDashboardScopeKey(scopeParams);

  const [monthWindow, setMonthWindow] = useState(6);
  const [horizonDays, setHorizonDays] = useState(90);
  const [simulations, setSimulations] = useState(400);
  const [alertThreshold, setAlertThreshold] = useState(45);
  const [isExportingPdf, setIsExportingPdf] = useState(false);
  const [isExportingSummaryPdf, setIsExportingSummaryPdf] = useState(false);

  const executiveQuery = useQuery({
    queryKey: ['dashboard', 'executive', scopeKey],
    queryFn: () => getDashboardSection<ExecutivePayload>('executive', scopeParams),
    ...DASHBOARD_QUERY_OPTIONS,
  });

  const growthQuery = useQuery({
    queryKey: ['dashboard', 'growth', scopeKey],
    queryFn: () => getDashboardSection<GrowthPayload>('growth', scopeParams),
    ...DASHBOARD_QUERY_OPTIONS,
  });

  const simulationQuery = useQuery({
    queryKey: ['dashboard', 'simulation', horizonDays, simulations, scopeKey],
    queryFn: () =>
      getDashboardSection<GrowthPayload>('simulation', {
        ...scopeParams,
        horizon_days: horizonDays,
        simulations,
      }),
    ...DASHBOARD_QUERY_OPTIONS,
  });

  const driftQuery = useQuery({
    queryKey: ['dashboard', 'drift', alertThreshold, scopeKey],
    queryFn: () =>
      getDashboardSection<DriftMonitorPayload>('drift', {
        ...scopeParams,
        alert_threshold: alertThreshold,
      }),
    ...DASHBOARD_QUERY_OPTIONS,
  });

  const decisionsQuery = useQuery({
    queryKey: ['dashboard', 'decisions', scopeKey],
    queryFn: () => getDashboardSection<DecisionsPayload>('decisions', scopeParams),
    ...DASHBOARD_QUERY_OPTIONS,
  });
  const dataFreshnessQuery = useDataFreshness();

  const isLoading =
    executiveQuery.isLoading ||
    growthQuery.isLoading ||
    simulationQuery.isLoading ||
    driftQuery.isLoading ||
    decisionsQuery.isLoading;
  const executiveData = executiveQuery.data;

  const unavailableModules = [
    growthQuery.isError ? 'growth' : null,
    simulationQuery.isError ? 'simulation' : null,
    driftQuery.isError ? 'drift' : null,
    decisionsQuery.isError ? 'decisions' : null,
  ].filter((value): value is string => Boolean(value));

  const risk = executiveData?.risk ?? {};
  const explain = executiveData?.explain ?? {};
  const narrative = executiveData?.narrative ?? {};
  const fallbackDrift = executiveData?.drift ?? {};
  const growthMetrics = growthQuery.data?.growth_metrics ?? {};
  const monthlyTrend = growthQuery.data?.monthly_trend;
  const forecastFromSimulation = simulationQuery.data?.forecast_3m ?? executiveData?.forecast ?? {};
  const driftCurrent = driftQuery.data?.current_drift ?? fallbackDrift;
  const driftHistory = driftQuery.data?.history;
  const policyPreview = decisionsQuery.data?.policy_preview ?? {};
  const scenarioComparison = decisionsQuery.data?.scenario_comparison ?? [];
  const impactTracking = decisionsQuery.data?.impact_tracking ?? {};
  const recentDecisions = decisionsQuery.data?.recent_decisions ?? [];
  const recommendations = policyPreview.recommendations;

  const rdiScore = asNumber(explain.rdi_score, 0);
  const deltaRdi = asNumber(explain.snapshot_deltas?.delta_rdi_score, 0);
  const avgMonthlyGrowth = asNumber(growthMetrics.average_monthly_growth, 0);
  const downsideDisplay = resolveForecastDownsideDisplay(forecastFromSimulation, 1);
  const downsideSignalProbability = downsideDisplay.probability ?? 0;

  const riskCards = useMemo(
    () => [
      { label: 'Structural Risk Index', value: asNumber(risk.structural_risk_index, 0) },
      { label: 'Operational Risk Index', value: asNumber(risk.operational_risk_index, 0) },
      { label: 'Concentration Risk Index', value: asNumber(risk.concentration_risk_index, 0) },
      { label: 'Growth Fragility Index', value: asNumber(risk.growth_fragility_index, 0) },
      { label: 'Portfolio Risk Index', value: asNumber(risk.portfolio_risk_index, 0) },
    ],
    [
      risk.structural_risk_index,
      risk.operational_risk_index,
      risk.concentration_risk_index,
      risk.growth_fragility_index,
      risk.portfolio_risk_index,
    ],
  );

  const highestRisk = useMemo(() => {
    return riskCards.reduce((max, current) => (current.value > max.value ? current : max), riskCards[0]);
  }, [riskCards]);

  const trendData = useMemo<TrendChartPoint[]>(() => {
    return (monthlyTrend ?? []).slice(-Math.max(3, monthWindow)).map((row) => ({
      label: shortMonthYear(row.month, row.year),
      revenue: asNumber(row.revenue, 0),
      movingAvg: asNumber(row.moving_avg_3m, 0),
    }));
  }, [monthWindow, monthlyTrend]);

  const forecastData = useMemo<ForecastChartPoint[]>(() => {
    const points = forecastFromSimulation.projection_3m ?? [];
    return points.map((point) => ({
      label: shortMonthYear(point.month, point.year),
      expected: asNumber(point.expected_revenue, 0),
      p10: asNumber(point.p10_revenue, 0),
      p90: asNumber(point.p90_revenue, 0),
    }));
  }, [forecastFromSimulation.projection_3m]);
  const forecastBandData = useMemo(() => withConfidenceBand(forecastData, 'p10', 'p90'), [forecastData]);

  const driftData = useMemo<DriftChartPoint[]>(() => {
    return [...(driftHistory ?? [])]
      .sort((left, right) => String(left.drift_date || '').localeCompare(String(right.drift_date || '')))
      .slice(-12)
      .map((row) => ({
        label: shortDateLabel(row.drift_date),
        score: asNumber(row.drift_score, 0),
      }));
  }, [driftHistory]);

  const contributionData = useMemo(() => {
    const contributionPercent = explain.component_contribution_percent;
    if (!contributionPercent || typeof contributionPercent !== 'object') {
      return [] as Array<{ label: string; percent: number }>;
    }

    const labelMap: Record<string, string> = {
      growth: 'Growth',
      stability: 'Stability',
      concentration: 'Concentration',
      geo: 'Geographic',
      ops: 'Operational',
    };

    return Object.entries(contributionPercent as Record<string, unknown>)
      .map(([key, value]) => ({
        label: labelMap[key] ?? key,
        percent: Math.max(0, asNumber(value, 0)),
      }))
      .sort((left, right) => right.percent - left.percent);
  }, [explain.component_contribution_percent]);

  const rdiHistoryData = useMemo<RdiHistoryChartPoint[]>(() => {
    const rdiHistory = executiveData?.rdi_history ?? [];
    return (rdiHistory ?? []).map((point) => ({
      label: shortDateLabel(point.snapshot_date),
      score: asNumber(point.rdi_score, 0),
    }));
  }, [executiveData?.rdi_history]);

  const prioritizedActions = useMemo(() => {
    const actions: string[] = [];
    const topRecommendation = recommendations?.[0]?.decision;
    if (highestRisk.value >= 55) {
      actions.push(`Mitigate ${highestRisk.label.toLowerCase()} first to reduce immediate RDI pressure.`);
    }
    if (downsideSignalProbability >= 0.35) {
      actions.push(
        downsideDisplay.isDirectionalOnly
          ? 'Directional forecast suggests elevated downside. Validate in Scenario Lab before scaling growth spend.'
          : 'Run a downside strategy simulation before scaling growth spend.',
      );
    }
    if (topRecommendation) {
      actions.push(`Top policy move: ${topRecommendation}.`);
    }
    if (!actions.length) {
      actions.push('Current posture is stable. Keep monitoring drift and maintain weekly policy refresh.');
    }
    return actions;
  }, [downsideDisplay.isDirectionalOnly, downsideSignalProbability, highestRisk.label, highestRisk.value, recommendations]);
  const topRecommendation = recommendations?.[0];
  const executiveSummaryBullets = useMemo(
    () => [
      downsideDisplay.probability === null
        ? `Current posture is ${riskLabel(rdiScore).toLowerCase()} and forecast downside is not available yet.`
        : downsideDisplay.isDirectionalOnly
          ? `Current posture is ${riskLabel(rdiScore).toLowerCase()} with a ${downsideDisplay.formattedProbability} directional downside signal.`
          : `Current posture is ${riskLabel(rdiScore).toLowerCase()} with ${downsideDisplay.formattedProbability} downside probability.`,
      `Primary risk pressure is ${highestRisk.label.toLowerCase()} at ${highestRisk.value.toFixed(2)}.`,
      `Average monthly growth is ${formatPercent(avgMonthlyGrowth, 2)} over the current briefing window.`,
    ],
    [avgMonthlyGrowth, downsideDisplay.formattedProbability, downsideDisplay.isDirectionalOnly, downsideDisplay.probability, highestRisk.label, highestRisk.value, rdiScore],
  );
  const strategicRecommendationBullets = useMemo(() => {
    const bullets: string[] = [];
    if (topRecommendation?.rationale) {
      bullets.push(topRecommendation.rationale);
    }
    bullets.push(...prioritizedActions.slice(0, 3));
    return bullets.slice(0, 4);
  }, [prioritizedActions, topRecommendation?.rationale]);
  const reportLayoutMode = useMemo(() => {
    const activeSignals = [
      trendData.length,
      forecastData.length,
      driftData.length,
      recommendations?.length || 0,
      scenarioComparison.length,
      recentDecisions.length,
    ].filter((value) => value > 0).length;
    return activeSignals >= 5 ? 'full' : activeSignals >= 3 ? 'sparse' : 'empty';
  }, [driftData.length, forecastData.length, recommendations?.length, recentDecisions.length, scenarioComparison.length, trendData.length]);
  const reportChartHeight = reportLayoutMode === 'full' ? 248 : 208;
  const driftChartHeight = reportLayoutMode === 'full' ? 192 : 168;

  useEffect(() => {
    setMetadata({
      modelVersion: resolveMetadataModelVersion(executiveData, 'EXECUTIVE_v1'),
      lastRecalculated: resolveMetadataLastRecalculated(simulationQuery.data ?? growthQuery.data ?? executiveData),
      dataCoverageWindow: resolveMetadataCoverageWindow(
        growthQuery.data ?? executiveData,
        trendData.length ? `${trendData.length} months in briefing context` : 'Last 90 days',
      ),
    });
  }, [executiveData, growthQuery.data, setMetadata, simulationQuery.data, trendData.length]);

  const refreshAll = async () => {
    await queryClient.invalidateQueries({ queryKey: ['dashboard'] });
  };

  const exportSnapshot = () => {
    const payload = {
      generated_at: new Date().toISOString(),
      controls: {
        month_window: monthWindow,
        horizon_days: horizonDays,
        simulations,
        drift_alert_threshold: alertThreshold,
      },
      executive: executiveQuery.data,
      growth: growthQuery.data ?? null,
      simulation: simulationQuery.data ?? null,
      drift: driftQuery.data ?? null,
      decisions: decisionsQuery.data ?? null,
    };
    downloadJsonFile(payload, `resilytics-dashboard-${new Date().toISOString().replace(/[:.]/g, '-')}.json`);
  };

  const exportPdf = async () => {
    if (!dashboardRef.current || isExportingPdf) {
      return;
    }
    try {
      setIsExportingPdf(true);
      await exportElementToPdf(dashboardRef.current, 'Resilytics Executive Dashboard');
    } finally {
      setIsExportingPdf(false);
    }
  };

  const exportSummaryPdf = async () => {
    if (isExportingSummaryPdf) {
      return;
    }
    try {
      setIsExportingSummaryPdf(true);
      await exportExecutiveSummaryPdf({
        title: 'Resilytics Executive Summary',
        subtitle: `Generated ${new Date().toLocaleString()} | RDI ${rdiScore.toFixed(2)} | ${riskLabel(rdiScore)}`,
        sections: [
          {
            heading: 'Current Risk Posture',
            lines: [
              `RDI Score: ${rdiScore.toFixed(2)}`,
              `Delta vs previous snapshot: ${formatPercent(deltaRdi, 2)}`,
              `Primary risk: ${narrative.primary_risk_driver || '-'}`,
              `Dominant sensitivity: ${String(explain.dominant_sensitivity_driver || '-')}`,
            ],
          },
          {
            heading: 'Risk Contribution Share',
            lines: contributionData.length
              ? contributionData.map((row) => `${row.label}: ${formatPercent(row.percent, 2)}`)
              : ['Contribution data unavailable'],
          },
          {
            heading: 'Forecast & Drift Signals',
            lines: [
              `Expected revenue (3M): ${formatCurrency(asNumber(forecastFromSimulation.expected_total_revenue_3m, 0))}`,
              downsideDisplay.formattedProbability
                ? `Downside probability: ${downsideDisplay.formattedProbability}${
                    downsideDisplay.isDirectionalOnly ? ' (directional signal while calibration builds)' : ''
                  }`
                : 'Downside probability: N/A',
              `Current drift score: ${typeof driftCurrent.drift_score === 'number' ? asNumber(driftCurrent.drift_score).toFixed(2) : 'N/A'}`,
              `Drift alert flag: ${String(driftCurrent.alert_flag || 'N/A')}`,
            ],
          },
          {
            heading: 'Top Scenario Recommendation',
            lines: recommendations?.length
              ? [
                  `Decision: ${recommendations[0].decision || 'N/A'}`,
                  `Expected revenue delta: ${formatPercent(asNumber(recommendations[0].deterministic_result?.expected_revenue_delta_percent, 0), 2)}`,
                  `Expected margin delta: ${asNumber(recommendations[0].deterministic_result?.expected_margin_delta, 0).toFixed(2)}`,
                  `Confidence: ${formatPercent(asNumber(recommendations[0].deterministic_result?.confidence, 0) * 100, 1)}`,
                ]
              : ['No recommendation available'],
          },
          {
            heading: 'Learning Loop',
            lines: [
              `Evaluated decisions: ${asNumber(impactTracking.evaluated_decision_count, 0).toFixed(0)}`,
              `Pending decisions: ${asNumber(impactTracking.pending_decision_count, 0).toFixed(0)}`,
              `Direction accuracy: ${formatPercent(asNumber(impactTracking.direction_accuracy_percent, 0), 2)}`,
              `Mean absolute prediction error: ${asNumber(impactTracking.mean_absolute_prediction_error, 0).toFixed(4)}`,
            ],
          },
        ],
      });
    } finally {
      setIsExportingSummaryPdf(false);
    }
  };

  const riskToneClass: Record<'critical' | 'elevated' | 'guarded' | 'stable', string> = {
    critical: 'from-rose-500 to-rose-400',
    elevated: 'from-amber-500 to-orange-400',
    guarded: 'from-sky-500 to-cyan-400',
    stable: 'from-emerald-500 to-teal-400',
  };

  if (isLoading) {
    return (
      <ExecutivePageSkeleton
        title="Executive Reports"
        subtitle="Composing the board-ready briefing with risk, forecast, drift, and policy evidence."
      />
    );
  }

  if (executiveQuery.isError || !executiveData) {
    return (
      <StateBlock
        title="Executive Reports unavailable"
        description="Core executive endpoint failed. Verify backend status and your auth session."
        tone="danger"
      />
    );
  }

  if (executiveData.is_blocking_data_state) {
    return <DataStatePanel meta={executiveData} module="reports" />;
  }

  return (
    <div ref={dashboardRef} className="briefing-document space-y-6">
      <section className="institutional-card overflow-hidden">
        <div className="border-b border-slate-800 px-6 py-5">
          <p className="text-xs uppercase tracking-[0.12em] text-slate-400">Board Briefing</p>
          <div className="mt-2 flex flex-col gap-3 lg:flex-row lg:items-end lg:justify-between">
            <div>
              <h2 className="text-3xl font-semibold tracking-tight text-slate-50">Executive Decision Briefing</h2>
              <p className="mt-2 max-w-3xl text-sm leading-7 text-slate-300">
                A structured view of current risk posture, projected downside, strategic choices, and the trust basis
                behind this leadership update.
              </p>
            </div>
            <div className="grid gap-2 text-sm text-slate-300 sm:grid-cols-2 lg:min-w-[360px]">
              <div className="rounded-xl border border-slate-800 bg-slate-950/60 px-4 py-3">
                <p className="text-[11px] uppercase tracking-[0.12em] text-slate-500">Generated</p>
                <p className="mt-1 font-medium text-slate-100">{new Date().toLocaleString()}</p>
              </div>
              <div className="rounded-xl border border-slate-800 bg-slate-950/60 px-4 py-3">
                <p className="text-[11px] uppercase tracking-[0.12em] text-slate-500">Briefing Mode</p>
                <p className="mt-1 font-medium text-slate-100">Executive review</p>
              </div>
            </div>
          </div>
        </div>
        <div className="grid gap-4 px-6 py-5 md:grid-cols-3">
          <div className="rounded-xl border border-slate-800 bg-slate-950/60 px-4 py-4">
            <p className="text-[11px] uppercase tracking-[0.12em] text-slate-500">Current Posture</p>
            <p className="mt-2 text-base font-semibold text-slate-100">{riskLabel(rdiScore)}</p>
            <p className="mt-2 text-sm text-slate-400">
              {downsideDisplay.probability === null
                ? 'Forecast downside is not available yet.'
                : downsideDisplay.isDirectionalOnly
                  ? `${downsideDisplay.formattedProbability} directional downside signal over the active forecast horizon.`
                  : `${downsideDisplay.formattedProbability} downside probability over the active forecast horizon.`}
            </p>
          </div>
          <div className="rounded-xl border border-slate-800 bg-slate-950/60 px-4 py-4">
            <p className="text-[11px] uppercase tracking-[0.12em] text-slate-500">Primary Pressure</p>
            <p className="mt-2 text-base font-semibold text-slate-100">{highestRisk.label}</p>
            <p className="mt-2 text-sm text-slate-400">
              Current index {highestRisk.value.toFixed(2)} with {String(explain.dominant_sensitivity_driver || 'no')}
              {' '}dominant sensitivity signal.
            </p>
          </div>
          <div className="rounded-xl border border-slate-800 bg-slate-950/60 px-4 py-4">
            <p className="text-[11px] uppercase tracking-[0.12em] text-slate-500">Lead Recommendation</p>
            <p className="mt-2 text-base font-semibold text-slate-100">
              {topRecommendation?.decision || 'Policy recommendation pending'}
            </p>
            <p className="mt-2 text-sm text-slate-400">
              {topRecommendation?.rationale || 'Run policy optimization to surface the current lead strategic action.'}
            </p>
          </div>
        </div>
      </section>
      <DocumentContextStrip
        title="Executive Decision Briefing"
        subtitle="Structured for leadership review, export, and board-prep workflows without relying on interactive dashboard chrome."
        items={[
          { label: 'Recalculated', value: resolveMetadataLastRecalculated(simulationQuery.data ?? executiveData) },
          { label: 'Briefing Mode', value: 'Executive review' },
          {
            label: 'Coverage',
            value: executiveData.provenance?.data_coverage_days ? `${executiveData.provenance.data_coverage_days} days` : 'Coverage unavailable',
          },
          {
            label: 'Confidence',
            value: executiveData.provenance?.confidence_level || 'Context pending',
          },
        ]}
      />
      <DataStatePanel meta={executiveData} module="reports" />
      {isSampleDataState(executiveData) ? <SampleModeCallout module="reports" /> : null}

      {unavailableModules.length > 0 && (
        <StateBlock
          title="Partial data mode"
          description={`Module load issue: ${unavailableModules.join(', ')}. Showing available intelligence.`}
          tone="danger"
        />
      )}

      <Panel
        title="Briefing Controls"
        subtitle="Tune analysis depth and export the current executive briefing"
        density="compact"
        className="export-omit"
        action={
          <div className="flex flex-wrap gap-2">
            <button
              type="button"
              onClick={refreshAll}
              className="inline-flex items-center gap-2 rounded-lg border border-slate-600 px-3 py-2 text-xs font-semibold text-slate-200 transition hover:border-slate-400"
            >
              <RefreshCw size={14} />
              Refresh
            </button>
            <button
              type="button"
              onClick={exportSnapshot}
              className="inline-flex items-center gap-2 rounded-lg bg-teal-600 px-3 py-2 text-xs font-semibold text-white transition hover:bg-teal-500"
            >
              <Download size={14} />
              Export JSON
            </button>
            <button
              type="button"
              onClick={exportPdf}
              disabled={isExportingPdf}
              className="inline-flex items-center gap-2 rounded-lg border border-slate-600 px-3 py-2 text-xs font-semibold text-slate-200 transition hover:border-slate-400 disabled:cursor-not-allowed disabled:opacity-70"
            >
              <Download size={14} />
              {isExportingPdf ? 'Generating PDF...' : 'Export PDF'}
            </button>
            <button
              type="button"
              onClick={exportSummaryPdf}
              disabled={isExportingSummaryPdf}
              className="inline-flex items-center gap-2 rounded-lg border border-slate-600 px-3 py-2 text-xs font-semibold text-slate-200 transition hover:border-slate-400 disabled:cursor-not-allowed disabled:opacity-70"
            >
              <Download size={14} />
              {isExportingSummaryPdf ? 'Building Summary...' : 'Executive Summary PDF'}
            </button>
          </div>
        }
      >
        <div className="grid gap-4 sm:grid-cols-2 xl:grid-cols-4">
          <label className="space-y-1">
            <span className="text-xs uppercase tracking-wide text-slate-400">Trend Window</span>
            <select
              value={monthWindow}
              onChange={(event) => setMonthWindow(asNumber(event.target.value, 6))}
              className="w-full rounded-lg border border-slate-700 bg-slate-900 px-3 py-2 text-sm text-slate-100 outline-none focus:border-teal-500"
            >
              {[3, 6, 9, 12, 18, 24].map((option) => (
                <option key={option} value={option}>
                  Last {option} months
                </option>
              ))}
            </select>
          </label>

          <label className="space-y-1">
            <span className="text-xs uppercase tracking-wide text-slate-400">Forecast Horizon</span>
            <select
              value={horizonDays}
              onChange={(event) => setHorizonDays(asNumber(event.target.value, 90))}
              className="w-full rounded-lg border border-slate-700 bg-slate-900 px-3 py-2 text-sm text-slate-100 outline-none focus:border-teal-500"
            >
              {[60, 90, 120, 150, 180].map((option) => (
                <option key={option} value={option}>
                  {option} days
                </option>
              ))}
            </select>
          </label>

          <label className="space-y-1">
            <span className="text-xs uppercase tracking-wide text-slate-400">Monte Carlo Samples</span>
            <select
              value={simulations}
              onChange={(event) => setSimulations(asNumber(event.target.value, 400))}
              className="w-full rounded-lg border border-slate-700 bg-slate-900 px-3 py-2 text-sm text-slate-100 outline-none focus:border-teal-500"
            >
              {[200, 400, 800, 1200, 2000].map((option) => (
                <option key={option} value={option}>
                  {option} simulations
                </option>
              ))}
            </select>
          </label>

          <label className="space-y-1">
            <span className="text-xs uppercase tracking-wide text-slate-400">Drift Alert Threshold</span>
            <div className="rounded-lg border border-slate-700 bg-slate-900 px-3 py-2">
              <input
                type="range"
                min={20}
                max={80}
                step={1}
                value={alertThreshold}
                onChange={(event) => setAlertThreshold(asNumber(event.target.value, 45))}
                className="w-full accent-teal-500"
              />
              <p className="mt-1 text-xs text-slate-300">{alertThreshold.toFixed(0)} / 100</p>
            </div>
          </label>
        </div>
      </Panel>

      <section className="grid gap-6 xl:grid-cols-[1.08fr_0.92fr]">
        <Panel title="Executive Summary" subtitle="Current posture, business significance, and the minimum facts leadership should absorb first">
          <div className="space-y-5">
            <div className="rounded-3xl border border-slate-700 bg-gradient-to-br from-slate-900 to-slate-800 p-6 shadow-2xl">
              <p className="text-xs uppercase tracking-[0.2em] text-teal-300">Revenue Durability Index</p>
              <div className="mt-4 flex items-end justify-between gap-4">
                <h2 className="text-6xl font-extrabold text-teal-300">{rdiScore.toFixed(2)}</h2>
                <span className="rounded-full border border-teal-400/40 bg-teal-500/10 px-3 py-1 text-xs font-semibold text-teal-200">
                  {riskLabel(rdiScore)}
                </span>
              </div>
              <div className="mt-4 inline-flex items-center gap-2 text-sm text-slate-300">
                {deltaRdi >= 0 ? (
                  <ArrowUpRight size={16} className="text-emerald-400" />
                ) : (
                  <ArrowDownRight size={16} className="text-rose-400" />
                )}
                <span>{formatPercent(deltaRdi, 2)} vs previous snapshot</span>
              </div>
              <div className="mt-4 grid gap-3 sm:grid-cols-3">
                <article className="rounded-xl border border-slate-700 bg-slate-950/60 p-3">
                  <p className="text-[11px] uppercase tracking-wide text-slate-400">Avg Monthly Growth</p>
                  <p className="mt-1 text-lg font-semibold text-slate-100">{formatPercent(avgMonthlyGrowth, 2)}</p>
                </article>
                <article className="rounded-xl border border-slate-700 bg-slate-950/60 p-3">
                  <p className="text-[11px] uppercase tracking-wide text-slate-400">Downside Probability</p>
                  <p className="mt-1 text-lg font-semibold text-slate-100">{downsideDisplay.displayValue}</p>
                </article>
                <article className="rounded-xl border border-slate-700 bg-slate-950/60 p-3">
                  <p className="text-[11px] uppercase tracking-wide text-slate-400">Forecast Horizon</p>
                  <p className="mt-1 text-lg font-semibold text-slate-100">{horizonDays} days</p>
                </article>
              </div>
            </div>

            <div className="grid gap-3">
              {executiveSummaryBullets.map((bullet) => (
                <article
                  key={bullet}
                  className="flex items-start gap-2 rounded-xl border border-slate-800 bg-slate-950/50 p-3 text-sm text-slate-200"
                >
                  <Target size={14} className="mt-1 shrink-0 text-teal-300" />
                  <span>{bullet}</span>
                </article>
              ))}
            </div>
          </div>
        </Panel>

        <Panel title="Strategic Recommendation" subtitle="What leadership should do next, and why this is the current best path">
          <div className="space-y-4">
            <div className="inline-flex items-center gap-2 rounded-full border border-slate-600 bg-slate-950/70 px-3 py-1 text-xs text-slate-300">
              <BrainCircuit size={14} />
              <span>Executive Reasoning</span>
            </div>
            <h3 className="text-xl font-semibold text-slate-100">
              {topRecommendation?.decision || narrative.tactical_action || 'No recommendation available'}
            </h3>
            <p className="text-sm leading-6 text-slate-300">
              {narrative.executive_brief || 'Narrative engine requires complete history to generate strategic context.'}
            </p>
            <div className="rounded-2xl border border-teal-500/30 bg-teal-500/10 p-4">
              <p className="text-[11px] uppercase tracking-[0.12em] text-teal-200">Why This Matters</p>
              <p className="mt-2 text-sm text-teal-100">
                Dominant sensitivity driver: {String(explain.dominant_sensitivity_driver || '-')}
              </p>
            </div>
            <div className="grid gap-3">
              {strategicRecommendationBullets.map((bullet) => (
                <article
                  key={bullet}
                  className="flex items-start gap-2 rounded-xl border border-slate-800 bg-slate-950/50 p-3 text-sm text-slate-200"
                >
                  <Target size={14} className="mt-1 shrink-0 text-teal-300" />
                  <span>{bullet}</span>
                </article>
              ))}
            </div>
            <div className="grid gap-3 sm:grid-cols-3">
              <button
                type="button"
                onClick={() => navigate('/dashboard/decision-scenarios')}
                className="rounded-lg bg-teal-600 px-4 py-2 text-sm font-semibold text-white transition hover:bg-teal-500"
              >
                Simulate Strategy
              </button>
              <button
                type="button"
                onClick={() => navigate('/dashboard/drift-monitoring')}
                className="rounded-lg border border-slate-600 px-4 py-2 text-sm font-semibold text-slate-200 transition hover:border-slate-400"
              >
                Inspect Drift
              </button>
              <button
                type="button"
                onClick={() => navigate('/dashboard/decisions')}
                className="rounded-lg border border-slate-600 px-4 py-2 text-sm font-semibold text-slate-200 transition hover:border-slate-400"
              >
                Open Decisions
              </button>
            </div>
          </div>
        </Panel>
      </section>

      <section className="grid gap-6 xl:grid-cols-[1.08fr_0.92fr]">
        <div className="rounded-3xl border border-slate-700 bg-gradient-to-br from-slate-900 to-slate-800 p-6 shadow-2xl">
          <p className="text-xs uppercase tracking-[0.2em] text-teal-300">Revenue Durability Index</p>
          <div className="mt-4 flex items-end justify-between gap-4">
            <h2 className="text-6xl font-extrabold text-teal-300">{rdiScore.toFixed(2)}</h2>
            <span className="rounded-full border border-teal-400/40 bg-teal-500/10 px-3 py-1 text-xs font-semibold text-teal-200">
              {riskLabel(rdiScore)}
            </span>
          </div>
          <div className="mt-4 inline-flex items-center gap-2 text-sm text-slate-300">
            {deltaRdi >= 0 ? (
              <ArrowUpRight size={16} className="text-emerald-400" />
            ) : (
              <ArrowDownRight size={16} className="text-rose-400" />
            )}
            <span>{formatPercent(deltaRdi, 2)} vs previous snapshot</span>
          </div>
          <div className="mt-4 grid gap-3 sm:grid-cols-3">
            <article className="rounded-xl border border-slate-700 bg-slate-950/60 p-3">
              <p className="text-[11px] uppercase tracking-wide text-slate-400">Avg Monthly Growth</p>
              <p className="mt-1 text-lg font-semibold text-slate-100">{formatPercent(avgMonthlyGrowth, 2)}</p>
            </article>
            <article className="rounded-xl border border-slate-700 bg-slate-950/60 p-3">
              <p className="text-[11px] uppercase tracking-wide text-slate-400">Downside Probability</p>
              <p className="mt-1 text-lg font-semibold text-slate-100">{downsideDisplay.displayValue}</p>
            </article>
            <article className="rounded-xl border border-slate-700 bg-slate-950/60 p-3">
              <p className="text-[11px] uppercase tracking-wide text-slate-400">Forecast Horizon</p>
              <p className="mt-1 text-lg font-semibold text-slate-100">{horizonDays} days</p>
            </article>
          </div>
        </div>

        <div className="rounded-3xl border border-slate-700 bg-slate-900/70 p-6 shadow-2xl">
          <div className="inline-flex items-center gap-2 rounded-full border border-slate-600 bg-slate-950/70 px-3 py-1 text-xs text-slate-300">
            <BrainCircuit size={14} />
            <span>AI Executive Reasoning</span>
          </div>
          <h3 className="mt-5 text-xl font-semibold text-slate-100">
            {narrative.primary_risk_driver || 'Primary driver unavailable'}
          </h3>
          <p className="mt-3 text-sm leading-6 text-slate-300">
            {narrative.executive_brief || 'Narrative engine requires complete history to generate strategic context.'}
          </p>
          <p className="mt-3 text-xs text-slate-400">
            Dominant sensitivity driver: {String(explain.dominant_sensitivity_driver || '-')}
          </p>

          <ul className="mt-5 space-y-2">
            {prioritizedActions.map((action) => (
              <li key={action} className="flex items-start gap-2 text-sm text-slate-300">
                <Target size={14} className="mt-1 text-teal-300" />
                <span>{action}</span>
              </li>
            ))}
          </ul>

          <div className="mt-6 grid gap-3 sm:grid-cols-3">
            <button
              type="button"
              onClick={() => navigate('/dashboard/decision-scenarios')}
              className="rounded-lg bg-teal-600 px-4 py-2 text-sm font-semibold text-white transition hover:bg-teal-500"
            >
              Simulate Strategy
            </button>
            <button
              type="button"
              onClick={() => navigate('/dashboard/drift-monitoring')}
              className="rounded-lg border border-slate-600 px-4 py-2 text-sm font-semibold text-slate-200 transition hover:border-slate-400"
            >
              Inspect Drift
            </button>
            <button
              type="button"
              onClick={() => navigate('/dashboard/decisions')}
              className="rounded-lg border border-slate-600 px-4 py-2 text-sm font-semibold text-slate-200 transition hover:border-slate-400"
            >
              Open Decisions
            </button>
          </div>
        </div>
      </section>

      <Panel title="Key Evidence: Risk Heatmap" subtitle="Prioritized decomposition of structural exposure" density="compact">
        <div className="grid gap-3 sm:grid-cols-2 xl:grid-cols-5">
          {riskCards.map((card, index) => {
            const tone = riskTone(card.value);
            return (
              <article
                key={card.label}
                className="animate-fade-in-up rounded-xl border border-slate-700 bg-slate-950/60 p-3"
                style={{ animationDelay: `${index * 60}ms` }}
              >
                <div className="flex items-center justify-between gap-2">
                  <p className="min-w-0 pr-2 text-[11px] uppercase tracking-wide text-slate-400">{card.label}</p>
                  <span className="shrink-0 text-xs font-semibold text-slate-300">{riskLabel(card.value)}</span>
                </div>
                <p className="mt-2 text-2xl font-semibold text-slate-100">{card.value.toFixed(2)}</p>
                <div className="mt-3 h-2 overflow-hidden rounded-full bg-slate-800">
                  <div
                    className={`h-full rounded-full bg-gradient-to-r ${riskToneClass[tone]}`}
                    style={{ width: `${Math.max(0, Math.min(100, card.value))}%` }}
                  />
                </div>
              </article>
            );
          })}
        </div>
      </Panel>

      <section className="grid gap-6 xl:grid-cols-2">
        <Panel title="Key Evidence: Contribution Drivers" subtitle="Relative contribution share in current RDI" density="compact">
          {contributionData.length ? (
            <div className="space-y-3">
              {contributionData.map((row) => (
                <article key={row.label} className="rounded-xl border border-slate-700 bg-slate-950/60 p-3">
                  <div className="flex items-center justify-between gap-3">
                    <p className="text-sm font-semibold text-slate-100">{row.label}</p>
                    <p className="text-sm font-semibold text-slate-200">{formatPercent(row.percent, 2)}</p>
                  </div>
                  <div className="mt-2 h-2 overflow-hidden rounded-full bg-slate-800">
                    <div
                      className="h-full rounded-full bg-gradient-to-r from-teal-400 to-cyan-400"
                      style={{ width: `${Math.max(0, Math.min(100, row.percent))}%` }}
                    />
                  </div>
                </article>
              ))}
            </div>
          ) : (
            <GuidedEmptyStatePanel {...resolveEmptyStateSpec('reports', 'no_history')} />
          )}
        </Panel>

        <Panel title="Key Evidence: Historical RDI Trend" subtitle="Snapshot score progression" density="compact">
          {rdiHistoryData.length >= 3 ? (
            <div className="w-full" style={{ height: reportChartHeight }}>
              <ResponsiveContainer width="100%" height="100%">
                <LineChart data={rdiHistoryData} margin={{ top: 8, right: 12, left: 4, bottom: 4 }}>
                  <CartesianGrid {...baseCartesianGridProps} />
                  <XAxis {...baseXAxisProps} dataKey="label" minTickGap={18} interval="preserveStartEnd" />
                  <YAxis {...baseYAxisProps} width={56} domain={[0, 100]} />
                  <Tooltip
                    content={
                      <ExecutiveChartTooltip
                        valueFormatter={(value) => asNumber(value).toFixed(2)}
                        nameFormatter={() => 'RDI'}
                      />
                    }
                  />
                  <Line type="monotone" dataKey="score" stroke={chartPalette.primary} strokeWidth={2.5} dot={false} isAnimationActive={false} />
                </LineChart>
              </ResponsiveContainer>
            </div>
          ) : rdiHistoryData.length ? (
            <SparseChartState
              title="RDI history is still too thin to chart cleanly"
              description="Use the risk heatmap and contribution drivers until more snapshot points are available."
            />
          ) : (
            <GuidedEmptyStatePanel {...resolveEmptyStateSpec('reports', 'no_history')} />
          )}
        </Panel>
      </section>

      <section className="grid gap-6 xl:grid-cols-2">
        <Panel title="Key Evidence: Revenue Momentum" subtitle={`Last ${monthWindow} months`} density="compact">
          {trendData.length >= 3 ? (
            <div className="w-full" style={{ height: reportChartHeight }}>
              <ChartLegendPills
                items={[
                  { label: 'Revenue', color: chartPalette.teal },
                  { label: '3M moving average', color: chartPalette.accent },
                ]}
              />
              <ResponsiveContainer width="100%" height="100%">
                <AreaChart data={trendData} margin={{ top: 8, right: 12, left: 4, bottom: 4 }}>
                  <defs>
                    <linearGradient id="executiveRevenueFill" x1="0" y1="0" x2="0" y2="1">
                      <stop offset="5%" stopColor="#2dd4bf" stopOpacity={0.35} />
                      <stop offset="95%" stopColor="#2dd4bf" stopOpacity={0.04} />
                    </linearGradient>
                  </defs>
                  <CartesianGrid {...baseCartesianGridProps} />
                  <XAxis {...baseXAxisProps} dataKey="label" minTickGap={22} interval="preserveStartEnd" />
                  <YAxis {...baseYAxisProps} width={74} tickFormatter={(value) => formatAxisCurrency(asNumber(value))} />
                  <Tooltip
                    content={
                      <ExecutiveChartTooltip
                        valueFormatter={(value) => formatCurrency(asNumber(value))}
                        nameFormatter={(name) => (name === 'movingAvg' ? '3M moving average' : 'Revenue')}
                      />
                    }
                  />
                  <Area
                    type="monotone"
                    dataKey="revenue"
                    stroke="#2dd4bf"
                    strokeWidth={2}
                    fill="url(#executiveRevenueFill)"
                    name="Revenue"
                    isAnimationActive={false}
                  />
                  <Line
                    type="monotone"
                    dataKey="movingAvg"
                    stroke="#38bdf8"
                    strokeDasharray="4 4"
                    strokeWidth={2}
                    dot={false}
                    name="3M Moving Avg"
                    isAnimationActive={false}
                  />
                </AreaChart>
              </ResponsiveContainer>
            </div>
          ) : trendData.length ? (
            <SparseChartState
              title="Revenue momentum needs more monthly points"
              description="Resilytics is tracking the available data, but a charted trend becomes meaningful after at least three periods."
            />
          ) : (
            <div className="flex items-start gap-3 rounded-xl border border-slate-700 bg-slate-950/60 p-4">
              <Sparkles size={18} className="mt-0.5 text-teal-300" />
              <div>
                <p className="text-sm font-semibold text-slate-100">No monthly trend available</p>
                <p className="mt-1 text-sm text-slate-400">
                  Ingest additional sales history to render momentum analytics.
                </p>
              </div>
            </div>
          )}
        </Panel>

        <Panel
          title="Impact Projection: Forecast Envelope"
          subtitle={`${horizonDays} day horizon | ${simulations} simulations`}
          density="compact"
        >
          {downsideDisplay.isDirectionalOnly ? (
            <div className="mb-4 rounded-xl border border-amber-500/30 bg-amber-500/10 p-3 text-sm text-amber-100">
              Forecast intervals are provisional. Use this to identify which risks need attention and in which direction
              they're moving. Do not use these figures as committed financial projections — precision improves as more
              revenue history accumulates.
            </div>
          ) : null}
          {forecastData.length >= 3 ? (
            <div className="w-full" style={{ height: reportChartHeight }}>
              <ChartLegendPills
                items={[
                  { label: 'Expected path', color: chartPalette.primary },
                  { label: 'Confidence band', color: chartPalette.confidenceFill },
                  { label: 'P10 floor', color: chartPalette.secondary },
                  { label: 'P90 ceiling', color: chartPalette.positive },
                ]}
              />
              <ResponsiveContainer width="100%" height="100%">
                <LineChart data={forecastBandData} margin={{ top: 8, right: 12, left: 4, bottom: 4 }}>
                  <CartesianGrid {...baseCartesianGridProps} />
                  <XAxis {...baseXAxisProps} dataKey="label" minTickGap={22} interval="preserveStartEnd" />
                  <YAxis {...baseYAxisProps} width={74} tickFormatter={(value) => formatAxisCurrency(asNumber(value))} />
                  <Tooltip
                    content={
                      <ExecutiveChartTooltip
                        valueFormatter={(value) => formatCurrency(asNumber(value))}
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
                    stackId="forecast-band"
                    stroke="none"
                    fill="transparent"
                    isAnimationActive={false}
                  />
                  <Area
                    type="monotone"
                    dataKey="bandRange"
                    stackId="forecast-band"
                    stroke="none"
                    fill={chartPalette.confidenceFill}
                    isAnimationActive={false}
                  />
                  <Line type="monotone" dataKey="p10" stroke={chartPalette.secondary} strokeDasharray="4 4" dot={false} name="P10 Floor" isAnimationActive={false} />
                  <Line type="monotone" dataKey="expected" stroke={chartPalette.primary} strokeWidth={2.5} dot={false} name="Expected" isAnimationActive={false} />
                  <Line type="monotone" dataKey="p90" stroke={chartPalette.positive} strokeDasharray="4 4" dot={false} name="P90 Ceiling" isAnimationActive={false} />
                </LineChart>
              </ResponsiveContainer>
            </div>
          ) : forecastData.length ? (
            <SparseChartState
              title="Forecast envelope is too short to present as a full chart"
              description="Use the forecast summary and downside probability until more projection points are available."
            />
          ) : (
            <div className="flex items-start gap-3 rounded-xl border border-slate-700 bg-slate-950/60 p-4">
              <Sparkles size={18} className="mt-0.5 text-teal-300" />
              <div>
                <p className="text-sm font-semibold text-slate-100">
                  {forecastFromSimulation.message || 'Insufficient history for confidence projection.'}
                </p>
                <p className="mt-1 text-sm text-slate-400">
                  Forecasting requires at least 30 daily revenue points.
                </p>
              </div>
            </div>
          )}
        </Panel>
      </section>

      <section className="grid gap-6 xl:grid-cols-2">
        <Panel title="Impact Projection: Drift Stability" subtitle={`Alert threshold set to ${alertThreshold.toFixed(0)}`} density="compact">
          {typeof driftCurrent.drift_score === 'number' ? (
            <div className="space-y-4">
              <div className="grid gap-3 sm:grid-cols-2">
                <article className="rounded-xl border border-slate-700 bg-slate-950/60 p-4">
                  <p className="text-xs uppercase tracking-wide text-slate-400">Current Drift Score</p>
                  <p className="mt-2 text-2xl font-semibold text-slate-100">
                    {asNumber(driftCurrent.drift_score).toFixed(2)}
                  </p>
                </article>
                <article className="rounded-xl border border-slate-700 bg-slate-950/60 p-4">
                  <p className="text-xs uppercase tracking-wide text-slate-400">Alert Flag</p>
                  <p className="mt-2 text-2xl font-semibold text-slate-100">
                    {String(driftCurrent.alert_flag || '-')}
                  </p>
                </article>
              </div>

              {driftData.length >= 3 ? (
                <div className="w-full" style={{ height: driftChartHeight }}>
                  <ResponsiveContainer width="100%" height="100%">
                    <LineChart data={driftData} margin={{ top: 8, right: 12, left: 4, bottom: 4 }}>
                      <CartesianGrid {...baseCartesianGridProps} />
                      <XAxis {...baseXAxisProps} dataKey="label" minTickGap={18} interval="preserveStartEnd" />
                      <YAxis {...baseYAxisProps} width={52} domain={[0, 100]} />
                      <Tooltip
                        content={
                          <ExecutiveChartTooltip
                            valueFormatter={(value) => asNumber(value).toFixed(2)}
                            nameFormatter={() => 'Drift score'}
                          />
                        }
                      />
                      <ReferenceLine y={alertThreshold} stroke="#f59e0b" strokeDasharray="5 5" />
                      <Line type="monotone" dataKey="score" stroke={chartPalette.accent} strokeWidth={2.5} dot={false} isAnimationActive={false} />
                    </LineChart>
                  </ResponsiveContainer>
                </div>
              ) : driftData.length ? (
                <SparseChartState
                  title="Drift timeline is still too sparse for a full chart"
                  description="The latest drift score is available, but the historical signal needs more points to show a reliable trend."
                />
              ) : (
                <p className="rounded-xl border border-slate-700 bg-slate-950/60 p-3 text-sm text-slate-300">
                  Drift history not yet available. Current drift still reflects latest structural state.
                </p>
              )}
            </div>
          ) : (
            <div className="flex items-start gap-3 rounded-xl border border-slate-700 bg-slate-950/60 p-4">
              <AlertTriangle size={18} className="mt-0.5 text-amber-300" />
              <div>
                <p className="text-sm font-semibold text-slate-100">
                  {driftCurrent.message || 'Insufficient daily revenue history for drift detection.'}
                </p>
                <p className="mt-1 text-sm text-slate-400">
                  Continue daily ingestion and snapshot generation to activate drift scoring.
                </p>
              </div>
            </div>
          )}
        </Panel>

        <Panel
          title="Decision Options Comparison"
          subtitle={`Regime: ${policyPreview.regime || 'unavailable'} | Safe candidates: ${asNumber(
            policyPreview.safe_candidate_count,
            0,
          )}`}
          density="compact"
        >
          {recommendations?.length ? (
            <div className="space-y-3">
              {(recommendations ?? []).map((recommendation, index) => (
                <article
                  key={`${recommendation.decision || 'recommendation'}-${index}`}
                  className="rounded-xl border border-slate-700 bg-slate-950/60 p-4"
                >
                  <div className="flex flex-wrap items-center gap-2">
                    <h4 className="text-sm font-semibold text-slate-100">
                      {recommendation.decision || 'Untitled recommendation'}
                    </h4>
                    <span
                      className={`rounded-full px-2 py-0.5 text-[11px] font-semibold ${
                        recommendation.is_safe_policy
                          ? 'border border-emerald-500/40 bg-emerald-500/10 text-emerald-300'
                          : 'border border-amber-500/40 bg-amber-500/10 text-amber-200'
                      }`}
                    >
                      {recommendation.is_safe_policy ? 'Safe policy' : 'Needs review'}
                    </span>
                  </div>
                  <p className="mt-2 text-sm text-slate-300">
                    {recommendation.rationale || 'No rationale provided.'}
                  </p>
                  <div className="mt-3 grid gap-2 sm:grid-cols-2">
                    <p className="text-xs text-slate-400">
                      Revenue delta:{' '}
                      <span className="font-semibold text-slate-200">
                        {formatPercent(
                          asNumber(recommendation.deterministic_result?.expected_revenue_delta_percent),
                          2,
                        )}
                      </span>
                    </p>
                    <p className="text-xs text-slate-400">
                      Margin delta:{' '}
                      <span className="font-semibold text-slate-200">
                        {asNumber(recommendation.deterministic_result?.expected_margin_delta, 0).toFixed(2)}
                      </span>
                    </p>
                    <p className="text-xs text-slate-400">
                      Confidence:{' '}
                      <span className="font-semibold text-slate-200">
                        {formatPercent(asNumber(recommendation.deterministic_result?.confidence, 0) * 100, 1)}
                      </span>
                    </p>
                    <p className="text-xs text-slate-400">
                      Downside probability:{' '}
                      <span className="font-semibold text-slate-200">
                        {formatPercent(asNumber(recommendation.risk_profile?.downside_probability, 0) * 100, 1)}
                      </span>
                    </p>
                  </div>
                </article>
              ))}

              <button
                type="button"
                onClick={() => navigate('/dashboard/decisions')}
                className="w-full rounded-lg border border-slate-600 px-4 py-2 text-sm font-semibold text-slate-100 transition hover:border-teal-500/70 hover:text-teal-300"
              >
                Open Decision Hub
              </button>
            </div>
          ) : (
            <div className="flex items-start gap-3 rounded-xl border border-slate-700 bg-slate-950/60 p-4">
              <Sparkles size={18} className="mt-0.5 text-teal-300" />
              <div>
                <p className="text-sm font-semibold text-slate-100">
                  {policyPreview.message || 'No policy recommendation generated yet.'}
                </p>
                <p className="mt-1 text-sm text-slate-400">
                  Ensure sales data is ingested, then open Decisions to run policy optimization.
                </p>
              </div>
            </div>
          )}
        </Panel>
      </section>

      <section className="grid gap-6 xl:grid-cols-2">
        <Panel title="Decision Options Comparison: Scenario Effects" subtitle="Before vs after top policy pathways" density="compact">
          {scenarioComparison.length ? (
            <div className="space-y-3">
              {scenarioComparison.slice(0, 3).map((scenario, index) => (
                <article
                  key={`${scenario.decision || 'scenario'}-${index}`}
                  className="rounded-xl border border-slate-700 bg-slate-950/60 p-4"
                >
                  <div className="flex flex-wrap items-center justify-between gap-2">
                    <h4 className="text-sm font-semibold text-slate-100">{scenario.decision || 'Unnamed scenario'}</h4>
                    <span className="text-xs text-slate-300">
                      Confidence {formatPercent(asNumber(scenario.confidence, 0) * 100, 1)}
                    </span>
                  </div>
                  <div className="mt-3 grid gap-2 sm:grid-cols-3">
                    <p className="text-xs text-slate-400">
                      Before RRS: <span className="font-semibold text-slate-200">{asNumber(scenario.before?.rrs, 0).toFixed(2)}</span>
                    </p>
                    <p className="text-xs text-slate-400">
                      After RRS: <span className="font-semibold text-slate-200">{asNumber(scenario.after?.rrs, 0).toFixed(2)}</span>
                    </p>
                    <p className="text-xs text-slate-400">
                      Delta RRS: <span className="font-semibold text-slate-200">{asNumber(scenario.delta?.rrs, 0).toFixed(2)}</span>
                    </p>
                    <p className="text-xs text-slate-400">
                      Revenue delta: <span className="font-semibold text-slate-200">{formatPercent(asNumber(scenario.delta?.expected_revenue_delta_percent, 0), 2)}</span>
                    </p>
                    <p className="text-xs text-slate-400">
                      Margin delta: <span className="font-semibold text-slate-200">{asNumber(scenario.delta?.expected_margin_delta, 0).toFixed(2)}</span>
                    </p>
                    <p className="text-xs text-slate-400">
                      Downside: <span className="font-semibold text-slate-200">{formatPercent(asNumber(scenario.downside_probability, 0) * 100, 1)}</span>
                    </p>
                  </div>
                </article>
              ))}
            </div>
          ) : (
            <GuidedEmptyStatePanel {...resolveEmptyStateSpec('reports', 'no_decisions')} />
          )}
        </Panel>

        <Panel title="Decision Impact Tracking" subtitle="Learning loop from predicted vs actual outcomes" density="compact">
          <div className="grid gap-3 sm:grid-cols-2">
            <article className="rounded-xl border border-slate-700 bg-slate-950/60 p-4">
              <p className="text-xs uppercase tracking-wide text-slate-400">Evaluated Decisions</p>
              <p className="mt-2 text-2xl font-semibold text-slate-100">
                {asNumber(impactTracking.evaluated_decision_count, 0).toFixed(0)}
              </p>
            </article>
            <article className="rounded-xl border border-slate-700 bg-slate-950/60 p-4">
              <p className="text-xs uppercase tracking-wide text-slate-400">Pending Decisions</p>
              <p className="mt-2 text-2xl font-semibold text-slate-100">
                {asNumber(impactTracking.pending_decision_count, 0).toFixed(0)}
              </p>
            </article>
            <article className="rounded-xl border border-slate-700 bg-slate-950/60 p-4">
              <p className="text-xs uppercase tracking-wide text-slate-400">Direction Accuracy</p>
              <p className="mt-2 text-2xl font-semibold text-slate-100">
                {formatPercent(asNumber(impactTracking.direction_accuracy_percent, 0), 2)}
              </p>
            </article>
            <article className="rounded-xl border border-slate-700 bg-slate-950/60 p-4">
              <p className="text-xs uppercase tracking-wide text-slate-400">Mean Abs Prediction Error</p>
              <p className="mt-2 text-2xl font-semibold text-slate-100">
                {asNumber(impactTracking.mean_absolute_prediction_error, 0).toFixed(4)}
              </p>
            </article>
          </div>
          <p className="mt-4 text-xs text-slate-400">
            Avg predicted delta {formatPercent(asNumber(impactTracking.avg_predicted_revenue_delta_percent, 0), 2)} vs
            avg actual delta {formatPercent(asNumber(impactTracking.avg_actual_revenue_delta_percent, 0), 2)}.
          </p>
        </Panel>
      </section>

      <Panel title="Decision Log Appendix" subtitle="Latest persisted recommendations and outcomes" density="compact">
        {recentDecisions.length ? (
          <div className="overflow-x-auto rounded-xl border border-slate-700">
            <table className="min-w-full divide-y divide-slate-700 text-sm">
              <thead className="bg-slate-950/70 text-xs uppercase tracking-wide text-slate-400">
                <tr>
                  <th className="px-3 py-2 text-left font-medium">Decision</th>
                  <th className="px-3 py-2 text-left font-medium">Status</th>
                  <th className="px-3 py-2 text-left font-medium">Revenue Delta</th>
                  <th className="px-3 py-2 text-left font-medium">Margin Delta</th>
                  <th className="px-3 py-2 text-left font-medium">Confidence</th>
                  <th className="px-3 py-2 text-left font-medium">Created At</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-slate-800 bg-slate-900/50 text-slate-200">
                {recentDecisions.slice(0, 8).map((decision) => (
                  <tr key={`${decision.id || 0}-${decision.decision_type || 'decision'}`}>
                    <td className="whitespace-nowrap px-3 py-2">{decision.decision_type || '-'}</td>
                    <td className="whitespace-nowrap px-3 py-2">{decision.decision_status || '-'}</td>
                    <td className="whitespace-nowrap px-3 py-2">
                      {formatPercent(asNumber(decision.predicted_revenue_delta, 0), 2)}
                    </td>
                    <td className="whitespace-nowrap px-3 py-2">
                      {asNumber(decision.predicted_margin_delta, 0).toFixed(2)}
                    </td>
                    <td className="whitespace-nowrap px-3 py-2">
                      {formatPercent(asNumber(decision.simulation_confidence, 0) * 100, 1)}
                    </td>
                    <td className="whitespace-nowrap px-3 py-2">{dateTimeLabel(decision.created_at)}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        ) : (
          <div className="flex items-start gap-3 rounded-xl border border-slate-700 bg-slate-950/60 p-4">
            <Sparkles size={18} className="mt-0.5 text-teal-300" />
            <div>
              <p className="text-sm font-semibold text-slate-100">No decision logs yet</p>
              <p className="mt-1 text-sm text-slate-400">
                Run policy recommendations and persist from the Decisions module to populate this panel.
              </p>
            </div>
          </div>
        )}
      </Panel>

      <Panel title="Strategic Context Notes" subtitle="Model-generated strategic context for the current briefing" density="compact">
        <div className="grid gap-3 sm:grid-cols-3">
          <article className="rounded-xl border border-slate-700 bg-slate-950/60 p-4">
            <p className="text-xs uppercase tracking-wide text-slate-400">Primary Risk Driver</p>
            <p className="mt-2 text-sm font-semibold text-slate-200">{narrative.primary_risk_driver || '-'}</p>
          </article>
          <article className="rounded-xl border border-slate-700 bg-slate-950/60 p-4">
            <p className="text-xs uppercase tracking-wide text-slate-400">Secondary Risk</p>
            <p className="mt-2 text-sm font-semibold text-slate-200">{narrative.secondary_risk || '-'}</p>
          </article>
          <article className="rounded-xl border border-slate-700 bg-slate-950/60 p-4">
            <p className="text-xs uppercase tracking-wide text-slate-400">Stability Outlook</p>
            <p className="mt-2 text-sm font-semibold text-slate-200">{narrative.stability_outlook || '-'}</p>
          </article>
        </div>
        <div className="mt-4 rounded-xl border border-teal-500/30 bg-teal-500/10 p-4">
          <p className="text-xs uppercase tracking-wide text-teal-200">Tactical Recommendation</p>
          <p className="mt-2 text-sm font-medium text-teal-100">
            {narrative.tactical_action || 'No tactical action available.'}
          </p>
        </div>
      </Panel>

      <Panel title="Trust and Provenance" subtitle="Data coverage, freshness, and model context for this executive briefing" density="compact">
        <TrustMetadataStrip provenance={executiveData.provenance} dataFreshness={dataFreshnessQuery.data} />
      </Panel>
    </div>
  );
}
