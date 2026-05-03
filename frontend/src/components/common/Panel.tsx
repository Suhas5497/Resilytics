import { memo, type ReactNode } from 'react';

interface PanelProps {
  title?: string;
  subtitle?: string;
  action?: ReactNode;
  children: ReactNode;
  density?: 'default' | 'compact';
  className?: string;
}

export const Panel = memo(function Panel({
  title,
  subtitle,
  action,
  children,
  density = 'default',
  className = '',
}: PanelProps) {
  return (
    <section className={`institutional-card print-keep-together ${className}`.trim()}>
      {(title || action) && (
        <header
          className={`flex flex-col gap-3 border-b border-slate-800 sm:flex-row sm:items-start sm:justify-between ${
            density === 'compact' ? 'px-5 py-4' : 'px-6 py-5'
          }`}
        >
          <div className="min-w-0">
            {title && (
              <h3 className={`break-words font-semibold leading-tight text-slate-100 ${density === 'compact' ? 'text-xl' : 'text-2xl'}`}>
                {title}
              </h3>
            )}
            {subtitle && (
              <p className={`mt-1 break-words text-slate-400 ${density === 'compact' ? 'text-xs leading-5' : 'text-sm leading-6'}`}>
                {subtitle}
              </p>
            )}
          </div>
          {action && <div className="w-full sm:w-auto sm:shrink-0">{action}</div>}
        </header>
      )}
      <div className={density === 'compact' ? 'p-5' : 'p-6'}>{children}</div>
    </section>
  );
});
