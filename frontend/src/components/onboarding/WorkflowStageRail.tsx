import { AlertTriangle, CheckCircle2, Loader2 } from 'lucide-react';

interface WorkflowStage {
  label: string;
  status: 'pending' | 'active' | 'done' | 'failed';
  description?: string;
}

interface WorkflowStageRailProps {
  title?: string;
  subtitle?: string;
  steps: WorkflowStage[];
  compact?: boolean;
}

export function WorkflowStageRail({
  title,
  subtitle,
  steps,
  compact = false,
}: WorkflowStageRailProps) {
  return (
    <div className={compact ? 'space-y-3' : 'space-y-4'}>
      {title || subtitle ? (
        <div>
          {title ? <p className="text-sm font-semibold text-slate-100">{title}</p> : null}
          {subtitle ? <p className="mt-1 text-sm text-slate-400">{subtitle}</p> : null}
        </div>
      ) : null}
      <div className="grid gap-3">
        {steps.map((step) => (
          <div
            key={step.label}
            className={`animate-stage-enter rounded-xl border px-4 py-3 text-sm ${
              step.status === 'done'
                ? 'border-emerald-500/40 bg-emerald-500/10 text-emerald-100'
                : step.status === 'failed'
                  ? 'border-rose-500/40 bg-rose-500/10 text-rose-100'
                : step.status === 'active'
                  ? 'animate-soft-pulse border-teal-400/40 bg-teal-500/10 text-teal-100'
                  : 'border-slate-700 bg-slate-950/40 text-slate-400'
            }`}
          >
            <div className="flex items-start gap-3">
              <div className="mt-0.5 shrink-0">
                {step.status === 'active' ? (
                  <Loader2 size={16} className="animate-spin" />
                ) : step.status === 'failed' ? (
                  <AlertTriangle size={16} />
                ) : step.status === 'done' ? (
                  <CheckCircle2 size={16} />
                ) : (
                  <span className="inline-block h-4 w-4 rounded-full border border-current/30" />
                )}
              </div>
              <div className="min-w-0">
                <p className="font-medium">{step.label}</p>
                {step.description ? (
                  <p className={`mt-1 leading-6 ${step.status === 'pending' ? 'text-slate-500' : 'text-current/85'}`}>
                    {step.description}
                  </p>
                ) : null}
              </div>
            </div>
          </div>
        ))}
      </div>
    </div>
  );
}
