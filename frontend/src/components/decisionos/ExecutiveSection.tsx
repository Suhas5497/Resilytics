import { memo, type ReactNode } from 'react';

interface ExecutiveSectionProps {
  title: string;
  subtitle?: string;
  action?: ReactNode;
  children: ReactNode;
  density?: 'default' | 'compact';
  eyebrow?: string;
}

export const ExecutiveSection = memo(function ExecutiveSection({
  title,
  subtitle,
  action,
  children,
  density = 'default',
  eyebrow = 'Executive Section',
}: ExecutiveSectionProps) {
  return (
    <section className="institutional-card">
      <header
        className={`flex flex-col gap-3 border-b border-slate-800 sm:flex-row sm:items-start sm:justify-between ${
          density === 'compact' ? 'px-5 py-4' : 'px-6 py-5'
        }`}
      >
        <div className="min-w-0">
          <p className="text-[11px] font-semibold uppercase tracking-[0.14em] text-slate-500">{eyebrow}</p>
          <h3
            className={`mt-2 break-words font-semibold leading-tight tracking-tight text-slate-100 ${
              density === 'compact' ? 'text-[1.35rem]' : 'text-[1.7rem]'
            }`}
          >
            {title}
          </h3>
          {subtitle ? (
            <p
              className={`mt-2 max-w-[70ch] break-words text-slate-400 ${
                density === 'compact' ? 'text-xs leading-5' : 'text-sm leading-6'
              }`}
            >
              {subtitle}
            </p>
          ) : null}
        </div>
        {action ? <div className="w-full sm:w-auto sm:shrink-0">{action}</div> : null}
      </header>
      <div className={density === 'compact' ? 'p-5' : 'p-6'}>{children}</div>
    </section>
  );
});
