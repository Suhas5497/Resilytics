import { CheckCircle2, AlertTriangle, Loader2, Info } from 'lucide-react';

interface StateBlockProps {
  title: string;
  description?: string;
  tone?: 'neutral' | 'danger' | 'success' | 'loading';
}

export function StateBlock({ title, description, tone = 'neutral' }: StateBlockProps) {
  const toneConfig =
    tone === 'danger'
      ? {
          className: 'border-rose-500/40 bg-rose-950/30 text-rose-100',
          descriptionClassName: 'text-rose-100/85',
          icon: <AlertTriangle size={16} className="text-rose-200" />,
        }
      : tone === 'success'
        ? {
            className: 'border-emerald-500/35 bg-emerald-500/10 text-emerald-100',
            descriptionClassName: 'text-emerald-100/85',
            icon: <CheckCircle2 size={16} className="text-emerald-200" />,
          }
        : tone === 'loading'
          ? {
              className: 'border-teal-500/30 bg-teal-500/10 text-teal-100 progress-sheen',
              descriptionClassName: 'text-teal-100/85',
              icon: <Loader2 size={16} className="animate-spin text-teal-200" />,
            }
          : {
              className: 'border-slate-700/80 bg-slate-900/70 text-slate-100',
              descriptionClassName: 'text-slate-300',
              icon: <Info size={16} className="text-slate-300" />,
            };

  return (
    <div className={`animate-stage-enter rounded-2xl border px-5 py-4 ${toneConfig.className}`}>
      <div className="flex items-start gap-3">
        <div className="mt-0.5 shrink-0">{toneConfig.icon}</div>
        <div className="min-w-0">
          <h3 className="text-base font-semibold">{title}</h3>
          {description && <p className={`mt-2 text-sm ${toneConfig.descriptionClassName}`}>{description}</p>}
        </div>
      </div>
    </div>
  );
}
