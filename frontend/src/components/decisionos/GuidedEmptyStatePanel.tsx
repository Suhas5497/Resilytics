import type { ReactNode } from 'react';
import type { LucideIcon } from 'lucide-react';
import { ArrowRight } from 'lucide-react';
import { Link } from 'react-router-dom';

import type { EmptyStateAction } from '../../features/decisionos/emptyStates';

interface GuidedEmptyStatePanelProps {
  icon: LucideIcon;
  eyebrow: string;
  title: string;
  description: string;
  metadata?: string[];
  primaryAction?: EmptyStateAction;
  secondaryAction?: EmptyStateAction;
  actionSlot?: ReactNode;
}

export function GuidedEmptyStatePanel({
  icon: Icon,
  eyebrow,
  title,
  description,
  metadata = [],
  primaryAction,
  secondaryAction,
  actionSlot,
}: GuidedEmptyStatePanelProps) {
  return (
    <div className="rounded-2xl border border-slate-800 bg-slate-950/70 p-6">
      <div className="flex flex-col gap-4 md:flex-row md:items-start md:justify-between">
        <div className="flex gap-4">
          <span className="inline-flex h-12 w-12 shrink-0 items-center justify-center rounded-2xl border border-teal-500/30 bg-teal-500/10 text-teal-200">
            <Icon size={22} />
          </span>
          <div className="min-w-0">
            <p className="text-[11px] uppercase tracking-[0.14em] text-slate-500">{eyebrow}</p>
            <h3 className="mt-1 text-xl font-semibold text-slate-100">{title}</h3>
            <p className="mt-2 max-w-3xl text-sm leading-6 text-slate-300">{description}</p>
            {metadata.length ? (
              <div className="mt-3 flex flex-wrap gap-2 text-xs text-slate-400">
                {metadata.map((item) => (
                  <span key={item} className="rounded-full border border-slate-700 bg-slate-900/60 px-2.5 py-1">
                    {item}
                  </span>
                ))}
              </div>
            ) : null}
          </div>
        </div>

        {actionSlot ? <div className="md:shrink-0">{actionSlot}</div> : null}
      </div>

      {(primaryAction || secondaryAction) && !actionSlot ? (
        <div className="mt-5 flex flex-wrap gap-3">
          {primaryAction ? (
            <Link
              to={primaryAction.href}
              className="inline-flex items-center gap-2 rounded-lg bg-teal-600 px-4 py-2 text-sm font-semibold text-white transition hover:bg-teal-500"
            >
              {primaryAction.label}
              <ArrowRight size={15} />
            </Link>
          ) : null}
          {secondaryAction ? (
            <Link
              to={secondaryAction.href}
              className="inline-flex items-center gap-2 rounded-lg border border-slate-700 px-4 py-2 text-sm font-semibold text-slate-200 transition hover:border-slate-500"
            >
              {secondaryAction.label}
            </Link>
          ) : null}
        </div>
      ) : null}
    </div>
  );
}
