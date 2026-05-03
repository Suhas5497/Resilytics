import { formatAxisCurrency, formatCompactNumber, formatPercent } from '../../lib/format';

export const chartPalette = {
  primary: '#22d3ee',
  secondary: '#f59e0b',
  positive: '#4ade80',
  accent: '#38bdf8',
  teal: '#2dd4bf',
  grid: '#334155',
  axis: '#94a3b8',
  confidenceFill: 'rgba(34, 211, 238, 0.14)',
};

export const baseCartesianGridProps = {
  strokeDasharray: '3 3',
  stroke: chartPalette.grid,
} as const;

export const baseXAxisProps = {
  tickLine: false,
  axisLine: false,
  stroke: chartPalette.axis,
  tick: { fontSize: 11 },
} as const;

export const baseYAxisProps = {
  tickLine: false,
  axisLine: false,
  stroke: chartPalette.axis,
  tick: { fontSize: 11 },
} as const;

function toNumber(value: unknown): number {
  if (typeof value === 'number') {
    return Number.isFinite(value) ? value : 0;
  }
  if (typeof value === 'string') {
    const parsed = Number(value);
    return Number.isFinite(parsed) ? parsed : 0;
  }
  return 0;
}

export function formatChartPercentAxis(value: unknown): string {
  return formatPercent(toNumber(value), 0);
}

export function formatChartCurrencyAxis(value: unknown): string {
  return formatAxisCurrency(toNumber(value));
}

export function formatChartCompactAxis(value: unknown): string {
  return formatCompactNumber(toNumber(value), 1);
}

export function withConfidenceBand<T extends object>(rows: T[], lowKey: keyof T, highKey: keyof T) {
  return rows.map((row) => {
    const record = row as Record<string, unknown>;
    const lower = toNumber(record[lowKey as string]);
    const upper = toNumber(record[highKey as string]);
    return {
      ...row,
      bandLower: lower,
      bandRange: Math.max(upper - lower, 0),
    };
  });
}
