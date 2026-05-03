import { memo, useMemo } from 'react';

import {
  Bar,
  BarChart,
  CartesianGrid,
  ResponsiveContainer,
  Tooltip,
  XAxis,
  YAxis,
} from 'recharts';

import {
  ExecutiveChartTooltip,
  SparseChartState,
} from './chartSystem';
import {
  baseCartesianGridProps,
  baseXAxisProps,
  baseYAxisProps,
  chartPalette,
  formatChartPercentAxis,
} from './chartTheme';
import { formatPercent } from '../../lib/format';
import type { ShockDistributionBin } from '../../features/decisionos/types';

interface ProbabilityDistributionPanelProps {
  bins?: ShockDistributionBin[];
  expectedValue?: number;
  downsideProbability?: number;
  confidenceInterval95?: number[];
  reliabilityScore?: number;
  confidenceLabel?: string;
  compact?: boolean;
  chartHeight?: number;
}

function asLabel(bin: ShockDistributionBin): string {
  return `${Number(bin.bin_start || 0).toFixed(0)} to ${Number(bin.bin_end || 0).toFixed(0)}`;
}

export const ProbabilityDistributionPanel = memo(function ProbabilityDistributionPanel({
  bins,
  expectedValue,
  downsideProbability,
  confidenceInterval95,
  reliabilityScore,
  confidenceLabel,
  compact = false,
  chartHeight = 280,
}: ProbabilityDistributionPanelProps) {
  const data = useMemo(
    () =>
      (bins || []).map((bin) => ({
        label: asLabel(bin),
        probability: Number(bin.probability || 0) * 100,
      })),
    [bins],
  );

  return (
    <div className="space-y-4">
      <div className={`grid gap-3 ${compact ? 'md:grid-cols-2 xl:grid-cols-4' : 'md:grid-cols-4'}`}>
        <article className="rounded-xl border border-slate-800 bg-slate-950/60 p-4">
          <p className="text-xs uppercase tracking-[0.1em] text-slate-500">Expected Impact</p>
          <p className={`mt-2 font-semibold text-slate-100 ${compact ? 'text-xl' : 'text-2xl'}`}>
            {typeof expectedValue === 'number' ? formatPercent(expectedValue, 2) : '-'}
          </p>
        </article>
        <article className="rounded-xl border border-slate-800 bg-slate-950/60 p-4">
          <p className="text-xs uppercase tracking-[0.1em] text-slate-500">Downside Probability</p>
          <p className={`mt-2 font-semibold text-slate-100 ${compact ? 'text-xl' : 'text-2xl'}`}>
            {typeof downsideProbability === 'number' ? formatPercent(downsideProbability * 100, 1) : '-'}
          </p>
        </article>
        <article className="rounded-xl border border-slate-800 bg-slate-950/60 p-4">
          <p className="text-xs uppercase tracking-[0.1em] text-slate-500">95% Interval</p>
          <p className={`mt-2 font-semibold text-slate-100 ${compact ? 'text-xl' : 'text-2xl'}`}>
            {confidenceInterval95?.length === 2
              ? `${formatPercent(Number(confidenceInterval95[0]), 1)} / ${formatPercent(Number(confidenceInterval95[1]), 1)}`
              : '-'}
          </p>
        </article>
        <article className="rounded-xl border border-slate-800 bg-slate-950/60 p-4">
          <p className="text-xs uppercase tracking-[0.1em] text-slate-500">Reliability</p>
          <p className={`mt-2 font-semibold text-slate-100 ${compact ? 'text-xl' : 'text-2xl'}`}>
            {typeof reliabilityScore === 'number' ? formatPercent(reliabilityScore * 100, 1) : '-'}
          </p>
          {confidenceLabel ? <p className="mt-1 text-xs text-slate-400">{confidenceLabel}</p> : null}
        </article>
      </div>

      <div className="w-full rounded-2xl border border-slate-800 bg-slate-950/60 p-4" style={{ height: chartHeight }}>
        {data.length >= 3 ? (
          <ResponsiveContainer width="100%" height="100%">
            <BarChart data={data} margin={{ top: 8, right: 8, left: 4, bottom: 20 }}>
              <CartesianGrid {...baseCartesianGridProps} />
              <XAxis
                {...baseXAxisProps}
                dataKey="label"
                tick={{ fontSize: 10 }}
                minTickGap={18}
                interval="preserveStartEnd"
              />
              <YAxis
                {...baseYAxisProps}
                tickFormatter={formatChartPercentAxis}
              />
              <Tooltip
                content={
                  <ExecutiveChartTooltip
                    valueFormatter={(value) => formatPercent(Number(value || 0), 2)}
                    nameFormatter={() => 'Probability'}
                  />
                }
              />
              <Bar dataKey="probability" fill={chartPalette.primary} radius={[4, 4, 0, 0]} isAnimationActive={false} />
            </BarChart>
          </ResponsiveContainer>
        ) : data.length ? (
          <SparseChartState
            title="Probability range is still too thin to chart clearly"
            description="Use the summary metrics above until the simulation produces a broader distribution."
          />
        ) : (
          <SparseChartState
            title="Distribution data is not available yet"
            description="Run a simulation to populate the probability range and confidence envelope."
          />
        )}
      </div>
    </div>
  );
});
