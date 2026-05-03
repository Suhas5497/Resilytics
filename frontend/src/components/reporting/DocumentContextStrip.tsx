interface DocumentContextItem {
  label: string;
  value: string;
}

interface DocumentContextStripProps {
  title: string;
  subtitle?: string;
  items: DocumentContextItem[];
  className?: string;
}

export function DocumentContextStrip({ title, subtitle, items, className = '' }: DocumentContextStripProps) {
  return (
    <section className={`document-context-strip institutional-card print-keep-together px-6 py-5 ${className}`.trim()}>
      <div className="flex flex-col gap-4 lg:flex-row lg:items-end lg:justify-between">
        <div className="space-y-2">
          <p className="text-xs font-semibold uppercase tracking-[0.14em] text-slate-500">Document Context</p>
          <div>
            <h2 className="text-2xl font-semibold tracking-tight text-slate-50">{title}</h2>
            {subtitle ? <p className="mt-2 max-w-3xl text-sm leading-6 text-slate-300">{subtitle}</p> : null}
          </div>
        </div>
        <div className="grid gap-3 sm:grid-cols-2 xl:grid-cols-4">
          {items.map((item) => (
            <div key={item.label} className="rounded-xl border border-slate-800 bg-slate-950/60 px-4 py-3">
              <p className="text-[11px] uppercase tracking-[0.12em] text-slate-500">{item.label}</p>
              <p className="mt-1 text-sm font-semibold text-slate-100">{item.value}</p>
            </div>
          ))}
        </div>
      </div>
    </section>
  );
}
