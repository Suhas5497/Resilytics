import { memo } from 'react';

import { formatPercent } from '../../lib/format';

export interface StrategyRankingRow {
  rank?: number;
  name: string;
  score?: number;
  revenueDeltaPct?: number;
  marginDeltaBps?: number;
  downsideProbability?: number;
  confidence?: number;
  probabilityOfSuccess?: number;
}

interface StrategyRankingTableProps {
  rows: StrategyRankingRow[];
  emptyMessage?: string;
}

function renderPercent(value: number | undefined, digits = 1) {
  if (typeof value !== 'number' || !Number.isFinite(value)) {
    return '-';
  }
  return formatPercent(value, digits);
}

export const StrategyRankingTable = memo(function StrategyRankingTable({
  rows,
  emptyMessage = 'No strategy ranking available.',
}: StrategyRankingTableProps) {
  if (!rows.length) {
    return (
      <div className="rounded-2xl border border-slate-800 bg-slate-950/60 p-4 text-sm text-slate-400">
        {emptyMessage}
      </div>
    );
  }

  return (
    <div className="overflow-x-auto rounded-2xl border border-slate-800">
      <table className="min-w-full divide-y divide-slate-800 text-sm">
        <thead className="bg-slate-950/70 text-xs uppercase tracking-[0.12em] text-slate-500">
          <tr>
            <th className="px-3 py-2 text-left font-medium">Rank</th>
            <th className="px-3 py-2 text-left font-medium">Strategy</th>
            <th className="px-3 py-2 text-left font-medium">Score</th>
            <th className="px-3 py-2 text-left font-medium">Revenue Delta</th>
            <th className="px-3 py-2 text-left font-medium">Margin Delta</th>
            <th className="px-3 py-2 text-left font-medium">Downside</th>
            <th className="px-3 py-2 text-left font-medium">Confidence</th>
            <th className="px-3 py-2 text-left font-medium">Success</th>
          </tr>
        </thead>
        <tbody className="divide-y divide-slate-800 bg-slate-900/40 text-slate-200">
          {rows.map((row, index) => (
            <tr key={`${row.name}-${index}`} className={index === 0 ? 'bg-teal-500/6' : undefined}>
              <td className="whitespace-nowrap px-3 py-2">{row.rank || index + 1}</td>
              <td className="px-3 py-2">
                <div className="flex flex-wrap items-center gap-2">
                  <span>{row.name}</span>
                  {index === 0 ? (
                    <span className="rounded-full border border-teal-500/30 bg-teal-500/10 px-2 py-0.5 text-[10px] font-semibold uppercase tracking-[0.12em] text-teal-100">
                      Best option
                    </span>
                  ) : null}
                </div>
              </td>
              <td className="whitespace-nowrap px-3 py-2">
                {typeof row.score === 'number' ? row.score.toFixed(2) : '-'}
              </td>
              <td className="whitespace-nowrap px-3 py-2">{renderPercent(row.revenueDeltaPct, 2)}</td>
              <td className="whitespace-nowrap px-3 py-2">
                {typeof row.marginDeltaBps === 'number' ? row.marginDeltaBps.toFixed(0) : '-'}
              </td>
              <td className="whitespace-nowrap px-3 py-2">{renderPercent(row.downsideProbability, 1)}</td>
              <td className="whitespace-nowrap px-3 py-2">{renderPercent(row.confidence, 1)}</td>
              <td className="whitespace-nowrap px-3 py-2">{renderPercent(row.probabilityOfSuccess, 1)}</td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
});
