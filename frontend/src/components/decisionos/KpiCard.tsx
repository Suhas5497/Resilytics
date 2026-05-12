import { memo } from 'react';

interface KpiCardProps {
  label: string;
  value: string;
  note?: string;
  compact?: boolean;
}

export const KpiCard = memo(function KpiCard({ label, value, note, compact = false }: KpiCardProps) {
  return (
    <article
      className={`rounded-[22px] border border-slate-800 bg-gradient-to-b from-slate-950/90 to-slate-950/65 shadow-[0_10px_28px_rgba(2,6,23,0.18)] ${
        compact ? 'min-h-[132px] p-4' : 'min-h-[154px] p-5'
      }`}
    >
      <p className="text-[11px] font-semibold uppercase tracking-[0.14em] text-slate-500">{label}</p>
      <p
        className={`mt-3 break-words font-semibold tracking-tight text-slate-50 ${
          compact ? 'text-[1.8rem] leading-tight' : 'text-[2.15rem] leading-tight'
        }`}
      >
        {value}
      </p>
      {note ? (
        <p className={`mt-3 max-w-[28ch] text-slate-400 ${compact ? 'text-xs leading-5' : 'text-sm leading-6'}`}>
          {note}
        </p>
      ) : null}
    </article>
  );
});
