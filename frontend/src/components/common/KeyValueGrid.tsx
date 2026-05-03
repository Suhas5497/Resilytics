import { readable, titleCase } from '../../lib/format';

interface KeyValueGridProps {
  data: Record<string, unknown>;
}

export function KeyValueGrid({ data }: KeyValueGridProps) {
  const entries = Object.entries(data).filter(([, value]) => {
    return typeof value !== 'object' || value === null;
  });

  if (!entries.length) {
    return <p className="text-sm text-slate-400">No scalar metrics available.</p>;
  }

  return (
    <div className="grid gap-3 sm:grid-cols-2 lg:grid-cols-3">
      {entries.map(([key, value]) => (
        <div key={key} className="rounded-xl border border-slate-700/70 bg-slate-950/60 p-3">
          <p className="text-xs uppercase tracking-wide text-slate-400">{titleCase(key)}</p>
          <strong className="mt-2 block break-words text-lg font-semibold leading-tight text-slate-100">
            {readable(value)}
          </strong>
        </div>
      ))}
    </div>
  );
}
