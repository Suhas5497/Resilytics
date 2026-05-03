import { memo } from 'react';

import { chartPalette } from './chartTheme';

interface ExecutiveChartTooltipProps {
  active?: boolean;
  payload?: Array<{ name?: string; value?: number | string; color?: string }>;
  label?: string | number;
  labelFormatter?: (value: string | number | undefined) => string;
  valueFormatter?: (value: number | string | undefined, name?: string) => string;
  nameFormatter?: (name?: string) => string;
}

export const ExecutiveChartTooltip = memo(function ExecutiveChartTooltip({
  active,
  payload,
  label,
  labelFormatter,
  valueFormatter,
  nameFormatter,
}: ExecutiveChartTooltipProps) {
  const visiblePayload = (payload || []).filter(
    (entry) => entry.name !== 'bandLower' && entry.name !== 'bandRange',
  );

  if (!active || !visiblePayload.length) {
    return null;
  }

  return (
    <div className="min-w-[176px] rounded-xl border border-slate-700 bg-slate-950/95 px-3 py-2 shadow-xl shadow-slate-950/30">
      {label !== undefined ? (
        <p className="mb-2 text-xs font-semibold uppercase tracking-[0.08em] text-slate-400">
          {labelFormatter ? labelFormatter(label) : String(label)}
        </p>
      ) : null}
      <div className="space-y-1.5">
        {visiblePayload.map((entry) => (
          <div key={`${entry.name}-${entry.color}`} className="flex items-center justify-between gap-3 text-sm">
            <div className="flex items-center gap-2 text-slate-300">
              <span
                className="h-2.5 w-2.5 rounded-full"
                style={{ backgroundColor: entry.color || chartPalette.primary }}
              />
              <span>{nameFormatter ? nameFormatter(entry.name) : entry.name || 'Value'}</span>
            </div>
            <span className="font-semibold text-slate-100">
              {valueFormatter ? valueFormatter(entry.value, entry.name) : String(entry.value ?? '-')}
            </span>
          </div>
        ))}
      </div>
    </div>
  );
});

interface ChartLegendPillsProps {
  items: Array<{ label: string; color: string }>;
  maxItems?: number;
}

export const ChartLegendPills = memo(function ChartLegendPills({
  items,
  maxItems = 4,
}: ChartLegendPillsProps) {
  if (!items.length) {
    return null;
  }

  const visibleItems = items.slice(0, maxItems);
  const hiddenCount = Math.max(items.length - visibleItems.length, 0);

  return (
    <div className="mb-3 flex flex-wrap gap-2">
      {visibleItems.map((item) => (
        <span
          key={`${item.label}-${item.color}`}
          className="inline-flex items-center gap-2 rounded-full border border-slate-700 bg-slate-950/60 px-2.5 py-1 text-[11px] font-medium text-slate-300"
        >
          <span className="h-2 w-2 rounded-full" style={{ backgroundColor: item.color }} />
          {item.label}
        </span>
      ))}
      {hiddenCount ? (
        <span className="inline-flex items-center rounded-full border border-slate-700 bg-slate-950/60 px-2.5 py-1 text-[11px] font-medium text-slate-400">
          +{hiddenCount} more
        </span>
      ) : null}
    </div>
  );
});

interface SparseChartStateProps {
  title: string;
  description: string;
}

export const SparseChartState = memo(function SparseChartState({
  title,
  description,
}: SparseChartStateProps) {
  return (
    <div className="flex h-full min-h-[168px] items-center rounded-2xl border border-slate-800 bg-slate-950/60 p-5">
      <div>
        <p className="text-sm font-semibold text-slate-100">{title}</p>
        <p className="mt-1 text-sm text-slate-400">{description}</p>
      </div>
    </div>
  );
});
