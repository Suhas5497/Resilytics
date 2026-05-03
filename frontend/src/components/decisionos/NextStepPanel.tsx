import { ArrowRight } from 'lucide-react';
import { useNavigate } from 'react-router-dom';

interface NextStepPanelProps {
  title?: string;
  label: string;
  path: string;
  recommendation?: string;
  description?: string;
  followOnLabels?: string[];
}

export function NextStepPanel({
  title = 'Next Step',
  label,
  path,
  recommendation,
  description,
  followOnLabels = [],
}: NextStepPanelProps) {
  const navigate = useNavigate();

  return (
    <aside className="rounded-[24px] border border-teal-500/18 bg-gradient-to-b from-teal-500/10 to-slate-950/70 p-5 shadow-[0_18px_44px_rgba(2,10,26,0.26)]">
      <p className="text-[11px] uppercase tracking-[0.12em] text-teal-300/90">{title}</p>
      <div className="mt-4 space-y-4">
        {recommendation ? (
          <div className="rounded-2xl border border-teal-500/18 bg-slate-950/55 p-4">
            <p className="text-[11px] uppercase tracking-[0.1em] text-slate-500">Recommended move</p>
            <p className="mt-2 text-sm font-medium leading-6 text-slate-100">{recommendation}</p>
          </div>
        ) : null}
        {description ? <p className="text-sm leading-6 text-slate-300">{description}</p> : null}
        <button
          type="button"
          onClick={() => navigate(path)}
          className="inline-flex w-full items-center justify-between gap-3 rounded-2xl border border-teal-400/30 bg-teal-500/14 px-4 py-4 text-left transition hover:bg-teal-500/22"
        >
          <span className="text-sm font-semibold text-slate-100">{label}</span>
          <ArrowRight size={16} className="shrink-0 text-teal-200" />
        </button>
        {followOnLabels.length ? (
          <div className="rounded-xl border border-slate-800 bg-slate-950/50 p-3">
            <p className="text-[11px] uppercase tracking-[0.1em] text-slate-500">Workflow after this</p>
            <p className="mt-2 text-sm text-slate-300">{followOnLabels.join(' -> ')}</p>
          </div>
        ) : null}
      </div>
    </aside>
  );
}
