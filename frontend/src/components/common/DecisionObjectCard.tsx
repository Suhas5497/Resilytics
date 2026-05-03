import { formatPercent, titleCase } from '../../lib/format';

export interface DecisionObject {
  id: string;
  risk_statement: string;
  financial_impact_range?: {
    unit?: string;
    low?: number;
    high?: number;
  };
  confidence_band?: string;
  recommended_lever?: string;
  expected_metric_delta?: {
    metric?: string;
    delta?: number;
    supporting_margin_delta?: number;
  };
  owner?: string;
  due_window?: string;
  lifecycle_status?: string;
  downside_probability?: number;
  confidence_score?: number;
  rationale?: string;
}

interface DecisionObjectCardProps {
  decision: DecisionObject;
}

function statusTone(status: string): string {
  const normalized = status.trim().toLowerCase();
  if (normalized === 'validated' || normalized === 'closed') {
    return 'bg-emerald-500/10 text-emerald-300 ring-1 ring-emerald-500/40';
  }
  if (normalized === 'executing' || normalized === 'approved') {
    return 'bg-sky-500/10 text-sky-300 ring-1 ring-sky-500/40';
  }
  return 'bg-amber-500/10 text-amber-300 ring-1 ring-amber-500/40';
}

function formatOwner(owner?: string): string {
  const normalized = String(owner || 'executive_team').replace(/_/g, ' ').trim();
  return titleCase(normalized);
}

function asNumber(value: unknown, fallback = 0): number {
  if (typeof value === 'number') {
    return Number.isFinite(value) ? value : fallback;
  }
  if (typeof value === 'string') {
    const parsed = Number(value);
    return Number.isFinite(parsed) ? parsed : fallback;
  }
  return fallback;
}

export function DecisionObjectCard({ decision }: DecisionObjectCardProps) {
  const confidenceBand = String(decision.confidence_band || 'moderate');
  const lifecycleStatus = String(decision.lifecycle_status || 'proposed');
  const impactLow = asNumber(decision.financial_impact_range?.low, 0);
  const impactHigh = asNumber(decision.financial_impact_range?.high, 0);
  const impactUnit = String(decision.financial_impact_range?.unit || 'revenue_delta_percent');
  const deltaMetric = String(decision.expected_metric_delta?.metric || 'rdi_score');
  const deltaValue = asNumber(decision.expected_metric_delta?.delta, 0);

  return (
    <article className="rounded-xl border border-slate-700 bg-slate-950/60 p-4">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <p className="text-sm font-semibold text-slate-100">{decision.recommended_lever || 'Strategic Lever'}</p>
        <span className={`inline-flex rounded-full px-2.5 py-1 text-[11px] font-semibold uppercase tracking-wide ${statusTone(lifecycleStatus)}`}>
          {titleCase(lifecycleStatus)}
        </span>
      </div>

      <p className="mt-2 text-sm text-slate-300">{decision.risk_statement}</p>

      <div className="mt-3 grid gap-3 sm:grid-cols-2 xl:grid-cols-4">
        <div className="rounded-lg border border-slate-700 bg-slate-900/60 p-3">
          <p className="text-[11px] uppercase tracking-wide text-slate-400">Financial Impact</p>
          <p className="mt-1 text-sm font-semibold text-slate-100">
            {impactLow.toFixed(2)} to {impactHigh.toFixed(2)}
          </p>
          <p className="mt-1 text-[11px] text-slate-400">{titleCase(impactUnit.replace(/_/g, ' '))}</p>
        </div>
        <div className="rounded-lg border border-slate-700 bg-slate-900/60 p-3">
          <p className="text-[11px] uppercase tracking-wide text-slate-400">Confidence Band</p>
          <p className="mt-1 text-sm font-semibold text-slate-100">{titleCase(confidenceBand)}</p>
          <p className="mt-1 text-[11px] text-slate-400">
            Score {formatPercent(asNumber(decision.confidence_score, 0) * 100, 1)}
          </p>
        </div>
        <div className="rounded-lg border border-slate-700 bg-slate-900/60 p-3">
          <p className="text-[11px] uppercase tracking-wide text-slate-400">Expected Metric Delta</p>
          <p className="mt-1 text-sm font-semibold text-slate-100">{deltaValue.toFixed(2)}</p>
          <p className="mt-1 text-[11px] text-slate-400">{titleCase(deltaMetric.replace(/_/g, ' '))}</p>
        </div>
        <div className="rounded-lg border border-slate-700 bg-slate-900/60 p-3">
          <p className="text-[11px] uppercase tracking-wide text-slate-400">Owner + Due Window</p>
          <p className="mt-1 text-sm font-semibold text-slate-100">{formatOwner(decision.owner)}</p>
          <p className="mt-1 text-[11px] text-slate-400">{decision.due_window || 'Unscheduled'}</p>
        </div>
      </div>

      {(decision.rationale || decision.downside_probability !== undefined) && (
        <div className="mt-3 rounded-lg border border-slate-800 bg-slate-900/50 p-3 text-xs text-slate-300">
          {decision.rationale && <p>{decision.rationale}</p>}
          {decision.downside_probability !== undefined && (
            <p className="mt-1 text-slate-400">
              Downside probability: {formatPercent(asNumber(decision.downside_probability, 0) * 100, 1)}
            </p>
          )}
        </div>
      )}
    </article>
  );
}
