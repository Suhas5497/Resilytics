import type { ReactNode } from 'react';
import { CheckCircle2 } from 'lucide-react';

interface CompletionBannerProps {
  title: string;
  description: string;
  actions?: ReactNode;
}

export function CompletionBanner({ title, description, actions }: CompletionBannerProps) {
  return (
    <section className="animate-stage-enter rounded-2xl border border-emerald-500/35 bg-emerald-500/10 p-5 text-emerald-50">
      <div className="flex flex-col gap-4 lg:flex-row lg:items-start lg:justify-between">
        <div className="flex items-start gap-3">
          <CheckCircle2 size={18} className="mt-0.5 shrink-0 text-emerald-200" />
          <div>
            <p className="text-sm font-semibold uppercase tracking-[0.12em] text-emerald-200">Completed</p>
            <h3 className="mt-2 text-lg font-semibold text-emerald-50">{title}</h3>
            <p className="mt-2 text-sm leading-6 text-emerald-50/85">{description}</p>
          </div>
        </div>
        {actions ? <div className="flex shrink-0 flex-wrap gap-2">{actions}</div> : null}
      </div>
    </section>
  );
}
