import { memo } from 'react';

import { humanizeMetricLabel, prettifyAssistantText } from '../../features/decisionos/copilotFormatting';

interface InsightPanelProps {
  problem?: string | null;
  cause?: string | null;
  impact?: Record<string, unknown> | null;
  recommendedDecision?: string | Record<string, unknown> | null;
  expectedOutcome?: Record<string, unknown> | null;
  strategicInsight?: string | null;
  decisionPriority?: string | null;
  confidenceInterpretation?: string | null;
  density?: 'default' | 'compact';
}

function formatDetailValue(value: unknown): string {
  if (value === null || value === undefined) {
    return '-';
  }
  if (typeof value === 'number') {
    return Number.isInteger(value) ? String(value) : value.toFixed(2);
  }
  if (typeof value === 'boolean') {
    return value ? 'Yes' : 'No';
  }
  if (typeof value === 'string') {
    return prettifyAssistantText(value);
  }
  if (Array.isArray(value)) {
    if (!value.length) {
      return 'None';
    }
    return value.map((entry) => formatDetailValue(entry)).join(' | ');
  }
  if (typeof value === 'object') {
    const entries = Object.entries(value as Record<string, unknown>);
    if (!entries.length) {
      return 'No detail available';
    }
    return entries.map(([key, entryValue]) => `${humanizeMetricLabel(key)}: ${formatDetailValue(entryValue)}`).join('; ');
  }
  return String(value);
}

function renderRecord(record: Record<string, unknown> | null | undefined, density: 'default' | 'compact') {
  if (!record || !Object.keys(record).length) {
    return <p className="text-sm text-slate-400">No detail available.</p>;
  }

  return (
    <dl className={`grid text-sm text-slate-200 ${density === 'compact' ? 'gap-2 md:grid-cols-2' : 'gap-2.5'}`}>
      {Object.entries(record).map(([key, value]) => (
        <div
          key={key}
          className="grid gap-1 rounded-2xl border border-slate-800 bg-slate-950/60 px-3 py-2.5"
        >
          <dt className="text-[11px] font-semibold uppercase tracking-[0.1em] text-slate-500">{humanizeMetricLabel(key)}</dt>
          <dd className="text-sm font-medium text-slate-100">{formatDetailValue(value)}</dd>
        </div>
      ))}
    </dl>
  );
}

function renderDecision(value: string | Record<string, unknown> | null | undefined, density: 'default' | 'compact') {
  if (!value) {
    return <p className="text-sm text-slate-400">No recommendation available.</p>;
  }
  if (typeof value === 'string') {
    return <p className="text-sm leading-7 text-slate-200">{prettifyAssistantText(value)}</p>;
  }
  return renderRecord(value, density);
}

export const InsightPanel = memo(function InsightPanel({
  problem,
  cause,
  impact,
  recommendedDecision,
  expectedOutcome,
  strategicInsight,
  decisionPriority,
  confidenceInterpretation,
  density = 'default',
}: InsightPanelProps) {
  return (
    <section
      className={`rounded-[24px] border border-slate-800 bg-gradient-to-b from-slate-950/90 to-slate-950/65 shadow-[0_10px_28px_rgba(2,6,23,0.18)] ${
        density === 'compact' ? 'p-4' : 'p-5'
      }`}
    >
      <p className="text-[11px] font-semibold uppercase tracking-[0.14em] text-slate-500">Decision Insight</p>
      <div className={`mt-4 ${density === 'compact' ? 'space-y-3.5' : 'space-y-4.5'}`}>
        <div>
          <p className="text-[11px] font-semibold uppercase tracking-[0.1em] text-slate-500">Problem</p>
          <p className={`mt-1.5 text-sm text-slate-200 ${density === 'compact' ? 'leading-6' : 'leading-7'}`}>
            {prettifyAssistantText(problem || 'No current problem statement.')}
          </p>
        </div>
        <div>
          <p className="text-[11px] font-semibold uppercase tracking-[0.1em] text-slate-500">Cause</p>
          <p className={`mt-1.5 text-sm text-slate-200 ${density === 'compact' ? 'leading-6' : 'leading-7'}`}>
            {prettifyAssistantText(cause || 'No current cause explanation.')}
          </p>
        </div>
        {strategicInsight ? (
          <div className="rounded-2xl border border-sky-400/18 bg-sky-400/8 p-3.5">
            <p className="text-[11px] font-semibold uppercase tracking-[0.1em] text-sky-200">Strategic Insight</p>
            <p className={`mt-2 text-sm text-slate-100 ${density === 'compact' ? 'leading-6' : 'leading-7'}`}>
              {prettifyAssistantText(strategicInsight)}
            </p>
          </div>
        ) : null}
        {decisionPriority || confidenceInterpretation ? (
          <div className={`grid gap-2.5 ${density === 'compact' ? '' : 'md:grid-cols-2'}`}>
            {decisionPriority ? (
              <div className="rounded-2xl border border-slate-800 bg-slate-950/60 px-3 py-2.5">
                <p className="text-[11px] font-semibold uppercase tracking-[0.1em] text-slate-500">Decision Priority</p>
                <p className="mt-1.5 text-sm font-medium text-slate-100">{prettifyAssistantText(decisionPriority)}</p>
              </div>
            ) : null}
            {confidenceInterpretation ? (
              <div className="rounded-2xl border border-slate-800 bg-slate-950/60 px-3 py-2.5">
                <p className="text-[11px] font-semibold uppercase tracking-[0.1em] text-slate-500">Confidence Interpretation</p>
                <p className={`mt-1.5 text-sm text-slate-200 ${density === 'compact' ? 'leading-6' : 'leading-7'}`}>
                  {prettifyAssistantText(confidenceInterpretation)}
                </p>
              </div>
            ) : null}
          </div>
        ) : null}
        <div>
          <p className="text-[11px] font-semibold uppercase tracking-[0.1em] text-slate-500">Impact</p>
          <div className="mt-2">{renderRecord(impact, density)}</div>
        </div>
        <div className="rounded-2xl border border-teal-500/18 bg-teal-500/8 p-3.5">
          <p className="text-[11px] font-semibold uppercase tracking-[0.1em] text-teal-300">Recommended Decision</p>
          <div className="mt-2">{renderDecision(recommendedDecision, density)}</div>
        </div>
        <div>
          <p className="text-[11px] font-semibold uppercase tracking-[0.1em] text-slate-500">Expected Outcome</p>
          <div className="mt-2">{renderRecord(expectedOutcome, density)}</div>
        </div>
      </div>
    </section>
  );
});
