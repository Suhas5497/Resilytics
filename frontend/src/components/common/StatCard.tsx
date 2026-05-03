import type { LucideIcon } from 'lucide-react';

interface StatCardProps {
  label: string;
  value: string;
  delta?: string;
  trend?: 'up' | 'down' | 'neutral';
  icon: LucideIcon;
}

export function StatCard({ label, value, delta, trend = 'neutral', icon: Icon }: StatCardProps) {
  const trendColor =
    trend === 'up'
      ? 'text-emerald-400'
      : trend === 'down'
        ? 'text-rose-400'
        : 'text-slate-400';

  const trendLabel =
    trend === 'up' ? 'Positive change' : trend === 'down' ? 'Negative change' : 'No significant change';

  return (
    <article className="group flex items-start justify-between gap-4 rounded-2xl border border-slate-800/80 bg-slate-900/80 p-4 shadow-[0_18px_45px_rgba(15,23,42,0.65)] ring-1 ring-slate-900/60 backdrop-blur-md transition-all duration-200 hover:-translate-y-0.5 hover:border-slate-500/70 hover:bg-slate-900 hover:shadow-[0_22px_55px_rgba(15,23,42,0.9)]">
      <div className="space-y-1">
        <p className="text-[11px] font-medium uppercase tracking-[0.16em] text-slate-400">
          {label}
        </p>
        <h4 className="text-3xl font-semibold tracking-tight text-slate-50 sm:text-[2.1rem]">
          {value}
        </h4>
        {delta && (
          <p className={`inline-flex items-center gap-1.5 text-xs font-medium ${trendColor}`} aria-label={trendLabel}>
            <span
              className={`inline-flex h-1.5 w-1.5 rounded-full ${
                trend === 'up'
                  ? 'bg-emerald-400 shadow-[0_0_12px_rgba(52,211,153,0.7)]'
                  : trend === 'down'
                    ? 'bg-rose-400 shadow-[0_0_12px_rgba(248,113,113,0.7)]'
                    : 'bg-slate-500'
              }`}
            />
            {delta}
          </p>
        )}
      </div>
      <div className="inline-flex h-11 w-11 items-center justify-center rounded-xl border border-slate-700/70 bg-slate-950/90 text-teal-300 shadow-inner shadow-slate-900/60 transition-colors duration-200 group-hover:border-teal-400/70 group-hover:text-teal-200">
        <Icon size={18} aria-hidden="true" />
      </div>
    </article>
  );
}
