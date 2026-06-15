import { useEffect, useMemo, useRef, useState } from 'react';
import { useQuery, useQueryClient } from '@tanstack/react-query';
import { Download, Package, RefreshCw } from 'lucide-react';
import {
  CartesianGrid,
  Line,
  LineChart,
  ResponsiveContainer,
  Scatter,
  ScatterChart,
  Tooltip,
  XAxis,
  YAxis,
} from 'recharts';

import { buildDashboardScopeKey, useDashboardScopeParams } from '../../app/dashboardScope';
import { useIntelligenceContext } from '../../app/IntelligenceContext';
import { Panel } from '../../components/common/Panel';
import { StateBlock } from '../../components/common/StateBlock';
import { DocumentContextStrip } from '../../components/reporting/DocumentContextStrip';
import type { DashboardDataStateMeta } from '../../features/decisionos/types';
import { getDashboardSection } from '../../lib/api';
import { downloadDashboardBundle, downloadJsonFile, exportElementToPdf } from '../../lib/export';
import { formatAxisCurrency, formatCurrency, formatPercent, monthLabel } from '../../lib/format';
import {
  resolveForecastDownsideDisplay,
  resolveMetadataCoverageWindow,
  resolveMetadataLastRecalculated,
  resolveMetadataModelVersion,
} from './decisionos/utils';

interface ProjectionPoint {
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
  confidence_interval_3m?: number[];
  baseline_last_90d_revenue?: number;
  projection_3m?: ProjectionPoint[];
}

interface MonthlyTrendPoint {
  year?: number;
  month?: number;
  revenue?: number;
  orders?: number;
}

interface SimulationPayload extends DashboardDataStateMeta {
  forecast_3m?: ForecastPayload;
  monthly_trend?: MonthlyTrendPoint[];
}

interface Recommendation {
  decision?: string;
  strategy_score?: number;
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

interface ScenarioDelta {
  decision?: string;
  delta?: {
    rrs?: number;
    expected_revenue_delta_percent?: number;
    expected_margin_delta?: number;
  };
  confidence?: number;
  downside_probability?: number;
}

interface DecisionsPayload {
  policy_preview?: {
    recommendations?: Recommendation[];
  };
  scenario_comparison?: ScenarioDelta[];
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

function shortMonthYear(month?: number, year?: number): string {
  const m = monthLabel(month);
  if (!year) {
    return m;
  }
  return `${m} '${String(year).slice(-2)}`;
}

export function SimulationPage() {
  const queryClient = useQueryClient();
  const dashboardRef = useRef<HTMLDivElement | null>(null);
  const { setMetadata } = useIntelligenceContext();
  const scopeParams = useDashboardScopeParams();
  const scopeKey = buildDashboardScopeKey(scopeParams);

  const [horizonDays, setHorizonDays] = useState(90);
  const [simulations, setSimulations] = useState(400);
  const [monthWindow, setMonthWindow] = useState(6);
  const [isExportingPdf, setIsExportingPdf] = useState(false);
  const [isExportingBundle, setIsExportingBundle] = useState(false);

  const simulationQuery = useQuery({
    queryKey: ['dashboard', 'simulation', horizonDays, simulations, scopeKey],
    queryFn: () =>
      getDashboardSection<SimulationPayload>('simulation', {
        ...scopeParams,
        horizon_days: horizonDays,
        simulations,
      }),
  });

  const decisionsQuery = useQuery({
    queryKey: ['dashboard', 'decisions', scopeKey],
    queryFn: () => getDashboardSection<DecisionsPayload>('decisions', scopeParams),
  });

  const forecast = simulationQuery.data?.forecast_3m ?? {};
  const monthlyTrend = simulationQuery.data?.monthly_trend;
  const downsideDisplay = resolveForecastDownsideDisplay(forecast, 2);
  const recommendations = useMemo(
    () => decisionsQuery.data?.policy_preview?.recommendations ?? [],
    [decisionsQuery.data?.policy_preview?.recommendations],
  );
  const deltas = useMemo(
    () => decisionsQuery.data?.scenario_comparison ?? [],
    [decisionsQuery.data?.scenario_comparison],
  );

  const projectionData = useMemo(() => {
    return (forecast.projection_3m ?? []).map((point) => ({
      label: shortMonthYear(point.month, point.year),
      expected: asNumber(point.expected_revenue, 0),
      p10: asNumber(point.p10_revenue, 0),
      p90: asNumber(point.p90_revenue, 0),
      bandWidth: asNumber(point.p90_revenue, 0) - asNumber(point.p10_revenue, 0),
    }));
  }, [forecast.projection_3m]);

  const trendData = useMemo(() => {
    return (monthlyTrend ?? []).slice(-Math.max(3, monthWindow)).map((row) => ({
      label: shortMonthYear(row.month, row.year),
      revenue: asNumber(row.revenue, 0),
      orders: asNumber(row.orders, 0),
    }));
  }, [monthWindow, monthlyTrend]);

  const rankingRows = useMemo(
    () =>
      recommendations.map((item, index) => ({
        rank: index + 1,
        decision: item.decision || `Scenario ${index + 1}`,
        strategyScore: asNumber(item.strategy_score, 0),
        revenueDelta: asNumber(item.deterministic_result?.expected_revenue_delta_percent, 0),
        marginDelta: asNumber(item.deterministic_result?.expected_margin_delta, 0),
        downside: asNumber(item.risk_profile?.downside_probability, 0),
        confidence: asNumber(item.deterministic_result?.confidence, 0),
      })),
    [recommendations],
  );

  const scatterData = useMemo(
    () =>
      rankingRows.map((row) => ({
        x: row.downside * 100,
        y: row.revenueDelta,
        z: row.confidence * 100,
        name: row.decision,
      })),
    [rankingRows],
  );

  useEffect(() => {
    setMetadata({
      modelVersion: resolveMetadataModelVersion(simulationQuery.data, 'SCENARIO_LAB_v1'),
      lastRecalculated: resolveMetadataLastRecalculated(simulationQuery.data),
      dataCoverageWindow: resolveMetadataCoverageWindow(
        simulationQuery.data,
        trendData.length ? `${trendData.length} months in scenario context` : 'Last 90 days',
      ),
    });
  }, [setMetadata, simulationQuery.data, trendData.length]);

  const refresh = async () => {
    await Promise.all([
      queryClient.invalidateQueries({ queryKey: ['dashboard', 'simulation'] }),
      queryClient.invalidateQueries({ queryKey: ['dashboard', 'decisions'] }),
    ]);
  };

  const exportJson = () => {
    const payload = {
      generated_at: new Date().toISOString(),
      controls: {
        horizon_days: horizonDays,
        simulations,
        month_window: monthWindow,
      },
      simulation: simulationQuery.data ?? null,
      decisions: decisionsQuery.data ?? null,
    };
    downloadJsonFile(payload, `resilytics-scenario-lab-${new Date().toISOString().replace(/[:.]/g, '-')}.json`);
  };

  const exportPdf = async () => {
    if (!dashboardRef.current || isExportingPdf) {
      return;
    }
    try {
      setIsExportingPdf(true);
      await exportElementToPdf(dashboardRef.current, 'Resilytics Scenario Lab');
    } finally {
      setIsExportingPdf(false);
    }
  };

  const exportBundle = async () => {
    if (!dashboardRef.current || isExportingBundle) {
      return;
    }
    try {
      setIsExportingBundle(true);
      await downloadDashboardBundle({
        prefix: 'resilytics-scenario-lab',
        dashboardElement: dashboardRef.current,
        payload: {
          generated_at: new Date().toISOString(),
          controls: {
            horizon_days: horizonDays,
            simulations,
            month_window: monthWindow,
          },
          simulation: simulationQuery.data ?? null,
          decisions: decisionsQuery.data ?? null,
        },
      });
    } finally {
      setIsExportingBundle(false);
    }
  };

  if (simulationQuery.isLoading || decisionsQuery.isLoading) {
    return <StateBlock title="Loading Scenario Lab" description="Assembling strategic simulation environment." />;
  }

  if (simulationQuery.isError || !simulationQuery.data) {
    return (
      <StateBlock
        title="Scenario lab unavailable"
        description="Failed to retrieve simulation data from backend."
        tone="danger"
      />
    );
  }

  return (
    <div ref={dashboardRef} className="briefing-document space-y-6">
      <DocumentContextStrip
        title="Scenario Lab Briefing"
        subtitle="A scenario analysis export surface optimized for strategic review instead of interactive dashboard use."
        items={[
          { label: 'Recalculated', value: resolveMetadataLastRecalculated(simulationQuery.data) },
          { label: 'Horizon', value: `${horizonDays} days` },
          { label: 'Simulations', value: simulations.toLocaleString() },
          { label: 'Downside', value: downsideDisplay.displayValue },
        ]}
      />
      <Panel
        title="Scenario Lab"
        subtitle="Layered strategic simulation environment with risk-adjusted action ranking"
        action={
          <div className="export-omit flex flex-wrap gap-2">
            <button
              type="button"
              onClick={refresh}
              className="inline-flex items-center gap-2 rounded-lg border border-slate-600 px-3 py-2 text-xs font-semibold text-slate-200 transition hover:border-slate-400"
            >
              <RefreshCw size={14} />
              Refresh
            </button>
            <button
              type="button"
              onClick={exportJson}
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
              onClick={exportBundle}
              disabled={isExportingBundle}
              className="inline-flex items-center gap-2 rounded-lg border border-slate-600 px-3 py-2 text-xs font-semibold text-slate-200 transition hover:border-slate-400 disabled:cursor-not-allowed disabled:opacity-70"
            >
              <Package size={14} />
              {isExportingBundle ? 'Building Bundle...' : 'Download Bundle'}
            </button>
          </div>
        }
      >
        <div className="grid gap-5 xl:grid-cols-[290px_1fr_360px]">
          <section className="export-omit rounded-xl border border-slate-700 bg-slate-950/50 p-4">
            <p className="text-xs uppercase tracking-[0.12em] text-slate-400">Variables Panel</p>
            <p className="mt-2 text-sm text-slate-300">
              Adjust simulation depth and horizon to evaluate risk-adjusted strategic pathways.
            </p>
            <div className="mt-4 space-y-3">
              <label className="space-y-1">
                <span className="text-xs uppercase tracking-wide text-slate-400">Forecast horizon</span>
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
                <span className="text-xs uppercase tracking-wide text-slate-400">Monte Carlo samples</span>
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
                <span className="text-xs uppercase tracking-wide text-slate-400">History window</span>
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
            </div>
          </section>

          <section className="rounded-xl border border-slate-700 bg-slate-950/50 p-4">
            <p className="text-xs uppercase tracking-[0.12em] text-slate-400">Risk-adjusted strategy ranking</p>
            <p className="mt-2 text-sm text-slate-300">
              Recommendations ranked by expected gain, downside probability, and confidence consistency.
            </p>
            {rankingRows.length ? (
              <div className="mt-3 overflow-x-auto rounded-xl border border-slate-700">
                <table className="min-w-full divide-y divide-slate-700 text-sm">
                  <thead className="bg-slate-950/70 text-xs uppercase tracking-wide text-slate-400">
                    <tr>
                      <th className="px-3 py-2 text-left font-medium">Rank</th>
                      <th className="px-3 py-2 text-left font-medium">Strategy</th>
                      <th className="px-3 py-2 text-left font-medium">Score</th>
                      <th className="px-3 py-2 text-left font-medium">Revenue Delta</th>
                      <th className="px-3 py-2 text-left font-medium">Margin Delta</th>
                      <th className="px-3 py-2 text-left font-medium">Downside</th>
                      <th className="px-3 py-2 text-left font-medium">Confidence</th>
                    </tr>
                  </thead>
                  <tbody className="divide-y divide-slate-800 bg-slate-900/50 text-slate-200">
                    {rankingRows.map((row) => (
                      <tr key={`${row.rank}-${row.decision}`}>
                        <td className="whitespace-nowrap px-3 py-2">{row.rank}</td>
                        <td className="px-3 py-2">{row.decision}</td>
                        <td className="whitespace-nowrap px-3 py-2">{row.strategyScore.toFixed(2)}</td>
                        <td className="whitespace-nowrap px-3 py-2">{formatPercent(row.revenueDelta, 2)}</td>
                        <td className="whitespace-nowrap px-3 py-2">{row.marginDelta.toFixed(2)}</td>
                        <td className="whitespace-nowrap px-3 py-2">{formatPercent(row.downside * 100, 1)}</td>
                        <td className="whitespace-nowrap px-3 py-2">{formatPercent(row.confidence * 100, 1)}</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            ) : (
              <StateBlock title="No strategy ranking" description="Run policy engine to populate ranking outputs." />
            )}
          </section>

          <section className="space-y-4 rounded-xl border border-slate-700 bg-slate-950/50 p-4">
            <p className="text-xs uppercase tracking-[0.12em] text-slate-400">Structural impact deltas</p>
            {downsideDisplay.isDirectionalOnly ? (
              <div className="rounded-xl border border-amber-500/30 bg-amber-500/10 p-3 text-sm text-amber-100">
                Forecast intervals are provisional — trend direction and range are available. For precise downside
                thresholds, more revenue history is needed. Use scenarios to identify risk direction, not to set
                exact financial targets.
              </div>
            ) : null}
            <div className="grid gap-3 sm:grid-cols-2 xl:grid-cols-1">
              <article className="metric-tile">
                <p>Expected revenue (3M)</p>
                <strong>{formatCurrency(asNumber(forecast.expected_total_revenue_3m, 0))}</strong>
                <span>Scenario mean projection</span>
              </article>
              <article className="metric-tile">
                <p>Downside probability</p>
                <strong>{downsideDisplay.displayValue}</strong>
                <span>
                  {downsideDisplay.isDirectionalOnly
                    ? 'Directional signal — calibration building'
                    : '3-month downside envelope'}
                </span>
              </article>
              <article className="metric-tile">
                <p>Confidence interval band</p>
                <strong>
                  {Array.isArray(forecast.confidence_interval_3m) && forecast.confidence_interval_3m.length >= 2
                    ? `${formatCurrency(asNumber(forecast.confidence_interval_3m[0], 0))} - ${formatCurrency(
                        asNumber(forecast.confidence_interval_3m[1], 0),
                      )}`
                    : 'N/A'}
                </strong>
                <span>Forecast uncertainty envelope</span>
              </article>
            </div>
          </section>
        </div>
      </Panel>

      <section className="grid gap-6 xl:grid-cols-2">
        <Panel title="Confidence interval bands" subtitle="Expected path with P10/P90 corridor">
          {projectionData.length ? (
            <div className="h-[320px] w-full">
              <ResponsiveContainer width="100%" height="100%">
                <LineChart data={projectionData} margin={{ top: 8, right: 12, left: 4, bottom: 4 }}>
                  <CartesianGrid strokeDasharray="3 3" stroke="#334155" />
                  <XAxis
                    dataKey="label"
                    tickLine={false}
                    axisLine={false}
                    stroke="#94a3b8"
                    tick={{ fontSize: 11 }}
                    minTickGap={22}
                    interval="preserveStartEnd"
                  />
                  <YAxis
                    tickLine={false}
                    axisLine={false}
                    stroke="#94a3b8"
                    tick={{ fontSize: 11 }}
                    width={74}
                    tickFormatter={(value) => formatAxisCurrency(asNumber(value))}
                  />
                  <Tooltip />
                  <Line type="monotone" dataKey="p10" stroke="#f59e0b" strokeDasharray="4 4" dot={false} name="P10" />
                  <Line type="monotone" dataKey="expected" stroke="#22d3ee" strokeWidth={2.5} dot={false} name="Expected" />
                  <Line type="monotone" dataKey="p90" stroke="#4ade80" strokeDasharray="4 4" dot={false} name="P90" />
                </LineChart>
              </ResponsiveContainer>
            </div>
          ) : (
            <StateBlock title="No confidence bands" description={forecast.message || 'Projection data unavailable.'} />
          )}
        </Panel>

        <Panel title="Expected gain vs risk" subtitle="Strategic frontier (higher gain, lower risk)">
          {scatterData.length ? (
            <div className="h-[320px] w-full">
              <ResponsiveContainer width="100%" height="100%">
                <ScatterChart margin={{ top: 8, right: 12, left: 4, bottom: 4 }}>
                  <CartesianGrid strokeDasharray="3 3" stroke="#334155" />
                  <XAxis
                    type="number"
                    dataKey="x"
                    name="Downside %"
                    tickLine={false}
                    axisLine={false}
                    stroke="#94a3b8"
                    tick={{ fontSize: 11 }}
                  />
                  <YAxis
                    type="number"
                    dataKey="y"
                    name="Revenue Delta%"
                    tickLine={false}
                    axisLine={false}
                    stroke="#94a3b8"
                    tick={{ fontSize: 11 }}
                  />
                  <Tooltip
                    cursor={{ strokeDasharray: '3 3' }}
                    formatter={(value: number | string | undefined, name: string | undefined) => {
                      const safe = asNumber(value, 0);
                      if (name === 'Downside %') {
                        return [formatPercent(safe, 1), 'Downside'];
                      }
                      if (name === 'Revenue Delta%') {
                        return [formatPercent(safe, 2), 'Expected gain'];
                      }
                      return [safe.toFixed(2), name || 'value'];
                    }}
                  />
                  <Scatter data={scatterData} fill="#2dd4bf" />
                </ScatterChart>
              </ResponsiveContainer>
            </div>
          ) : (
            <StateBlock title="No strategic frontier" description="No recommendation data available for scatter mapping." />
          )}
        </Panel>
      </section>

      <section className="grid gap-6 xl:grid-cols-2">
        <Panel title="Structural delta matrix" subtitle="Scenario-level RRS and impact movements">
          {deltas.length ? (
            <div className="overflow-x-auto rounded-xl border border-slate-700">
              <table className="min-w-full divide-y divide-slate-700 text-sm">
                <thead className="bg-slate-950/70 text-xs uppercase tracking-wide text-slate-400">
                  <tr>
                    <th className="px-3 py-2 text-left font-medium">Scenario</th>
                    <th className="px-3 py-2 text-left font-medium">Delta RRS</th>
                    <th className="px-3 py-2 text-left font-medium">Revenue Delta</th>
                    <th className="px-3 py-2 text-left font-medium">Margin Delta</th>
                    <th className="px-3 py-2 text-left font-medium">Downside</th>
                    <th className="px-3 py-2 text-left font-medium">Confidence</th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-slate-800 bg-slate-900/50 text-slate-200">
                  {deltas.map((item, index) => (
                    <tr key={`${item.decision || 'scenario'}-${index}`}>
                      <td className="px-3 py-2">{item.decision || `Scenario ${index + 1}`}</td>
                      <td className="whitespace-nowrap px-3 py-2">{asNumber(item.delta?.rrs, 0).toFixed(2)}</td>
                      <td className="whitespace-nowrap px-3 py-2">
                        {formatPercent(asNumber(item.delta?.expected_revenue_delta_percent, 0), 2)}
                      </td>
                      <td className="whitespace-nowrap px-3 py-2">{asNumber(item.delta?.expected_margin_delta, 0).toFixed(2)}</td>
                      <td className="whitespace-nowrap px-3 py-2">{formatPercent(asNumber(item.downside_probability, 0) * 100, 1)}</td>
                      <td className="whitespace-nowrap px-3 py-2">{formatPercent(asNumber(item.confidence, 0) * 100, 1)}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          ) : (
            <StateBlock title="No delta matrix" description="Scenario comparison data is unavailable." />
          )}
        </Panel>

        <Panel title="Historical context" subtitle={`Last ${monthWindow} months baseline`}>
          {trendData.length ? (
            <div className="h-[320px] w-full">
              <ResponsiveContainer width="100%" height="100%">
                <LineChart data={trendData} margin={{ top: 8, right: 12, left: 4, bottom: 4 }}>
                  <CartesianGrid strokeDasharray="3 3" stroke="#334155" />
                  <XAxis
                    dataKey="label"
                    tickLine={false}
                    axisLine={false}
                    stroke="#94a3b8"
                    tick={{ fontSize: 11 }}
                    minTickGap={22}
                    interval="preserveStartEnd"
                  />
                  <YAxis
                    tickLine={false}
                    axisLine={false}
                    stroke="#94a3b8"
                    tick={{ fontSize: 11 }}
                    width={74}
                    tickFormatter={(value) => formatAxisCurrency(asNumber(value))}
                  />
                  <Tooltip />
                  <Line type="monotone" dataKey="revenue" stroke="#2dd4bf" strokeWidth={2.5} dot={false} name="Revenue" />
                </LineChart>
              </ResponsiveContainer>
            </div>
          ) : (
            <StateBlock title="No historical context" description="Monthly baseline is not available for this dataset." />
          )}
        </Panel>
      </section>
    </div>
  );
}
