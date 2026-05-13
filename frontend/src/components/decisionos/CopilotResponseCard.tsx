import { memo, type ReactNode } from 'react';

interface ChatTable {
  columns: string[];
  rows: Record<string, string>[];
}

interface CopilotResponseCardProps {
  message: string;
  table?: ChatTable | null;
  action?: string | null;
  followUp?: string[] | null;
  onFollowUp?: (question: string) => void;
}

function renderBoldText(text: string): ReactNode {
  const parts = text.split(/(\*\*[^*]+\*\*)/g);
  return parts.map((part, i) => {
    if (part.startsWith('**') && part.endsWith('**')) {
      return (
        <strong key={i} className="font-semibold text-white">
          {part.slice(2, -2)}
        </strong>
      );
    }
    return part;
  });
}

export const CopilotResponseCard = memo(function CopilotResponseCard({
  message,
  table,
  action,
  followUp,
  onFollowUp,
}: CopilotResponseCardProps) {
  return (
    <section className="rounded-[24px] border border-slate-800 bg-gradient-to-b from-slate-950/90 to-slate-950/65 shadow-[0_10px_28px_rgba(2,6,23,0.18)] p-5">
      <p className="text-[11px] font-semibold uppercase tracking-[0.14em] text-slate-500">Copilot Answer</p>
      <div className="mt-4 space-y-5">
        <p className="text-base leading-7 text-slate-100">{renderBoldText(message)}</p>

        {table && table.rows.length > 0 && (
          <div className="overflow-x-auto rounded-2xl border border-slate-800">
            <table className="w-full text-sm">
              <thead>
                <tr className="border-b border-slate-800 bg-slate-900/60">
                  {table.columns.map((col) => (
                    <th
                      key={col}
                      className="px-4 py-2.5 text-left text-[11px] font-semibold uppercase tracking-[0.1em] text-slate-500"
                    >
                      {col}
                    </th>
                  ))}
                </tr>
              </thead>
              <tbody>
                {table.rows.map((row, i) => (
                  <tr
                    key={i}
                    className="border-b border-slate-800/60 last:border-0 hover:bg-slate-800/30 transition"
                  >
                    {table.columns.map((col, ci) => (
                      <td
                        key={col}
                        className={`px-4 py-2.5 text-sm ${ci === 0 ? 'font-medium text-slate-100' : 'text-slate-300'}`}
                      >
                        {row[col] ?? '—'}
                      </td>
                    ))}
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}

        {action && (
          <div className="rounded-2xl border border-teal-500/18 bg-teal-500/8 p-3.5">
            <p className="text-[11px] font-semibold uppercase tracking-[0.1em] text-teal-300">Recommended Action</p>
            <p className="mt-2 text-sm leading-7 text-slate-100">{renderBoldText(action)}</p>
          </div>
        )}

        {followUp && followUp.length > 0 && onFollowUp && (
          <div>
            <p className="text-[11px] font-semibold uppercase tracking-[0.1em] text-slate-500">Ask Next</p>
            <div className="mt-2 flex flex-wrap gap-2">
              {followUp.slice(0, 3).map((q) => (
                <button
                  key={q}
                  type="button"
                  onClick={() => onFollowUp(q)}
                  className="rounded-full border border-slate-700 bg-slate-950/70 px-3 py-2 text-left text-sm text-slate-200 transition hover:border-teal-500/60 hover:text-white"
                >
                  {q}
                </button>
              ))}
            </div>
          </div>
        )}
      </div>
    </section>
  );
});
