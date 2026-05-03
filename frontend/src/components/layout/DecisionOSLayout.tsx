import type { ReactNode } from 'react';

import { useIntelligenceContext } from '../../app/IntelligenceContext';
import { useDataFreshness } from '../../features/onboarding/hooks';
import type { ProvenanceMetadata } from '../../features/decisionos/types';
import { NextStepPanel } from '../decisionos/NextStepPanel';
import { SampleModeCallout } from '../decisionos/SampleModeCallout';
import { TrustMetadataStrip } from '../decisionos/TrustMetadataStrip';

interface NarrativeAction {
  label: string;
  path?: string;
  description?: string;
  tone?: 'primary' | 'secondary';
}

interface DecisionOSLayoutProps {
  eyebrow?: string;
  title: string;
  subtitle: string;
  actions?: ReactNode;
  executiveQuestion?: string;
  keyVerdict?: string;
  whyItMatters?: string;
  recommendedAction?: string;
  workflowActions?: NarrativeAction[];
  provenance?: ProvenanceMetadata | null;
  sampleModeModule?: 'business-health' | 'risk-drivers' | 'shock-simulator' | 'decision-scenarios' | 'ask-resilytics';
  showSampleMode?: boolean;
  children: ReactNode;
  className?: string;
}

export function DecisionOSLayout({
  eyebrow = 'Decision OS',
  title,
  subtitle,
  actions,
  executiveQuestion,
  keyVerdict,
  whyItMatters,
  recommendedAction,
  workflowActions = [],
  provenance,
  sampleModeModule,
  showSampleMode = false,
  children,
  className = '',
}: DecisionOSLayoutProps) {
  const { company, selectedTimeRange, activeScenario } = useIntelligenceContext();
  const dataFreshnessQuery = useDataFreshness(Boolean(provenance || showSampleMode));
  const nextStep = workflowActions[0];
  const routedNextStep = nextStep?.path ? nextStep : null;
  const followOnLabels = workflowActions.slice(1).map((action) => action.label);

  return (
    <div className={`space-y-8 ${className}`.trim()}>
      <section className="institutional-card p-6 lg:p-8">
        <div className="flex flex-col gap-6">
          <div className="flex flex-col gap-6 lg:flex-row lg:items-end lg:justify-between">
            <div className="space-y-3">
              <p className="text-[11px] font-semibold uppercase tracking-[0.14em] text-slate-500">{eyebrow}</p>
              <div className="space-y-2">
                <h2 className="text-3xl font-semibold tracking-tight text-slate-50 sm:text-[2.55rem]">{title}</h2>
                <p className="max-w-3xl text-sm leading-7 text-slate-300">{subtitle}</p>
              </div>
              <div className="flex flex-wrap gap-2 text-xs text-slate-300">
                <span className="rounded-full border border-slate-700 bg-slate-900/50 px-3 py-1 font-medium">Company {company}</span>
                <span className="rounded-full border border-slate-700 bg-slate-900/50 px-3 py-1 font-medium">
                  Time Range {selectedTimeRange}
                </span>
                <span className="rounded-full border border-slate-700 bg-slate-900/50 px-3 py-1 font-medium">
                  Scenario {activeScenario}
                </span>
              </div>
            </div>
            {actions ? <div className="flex shrink-0 flex-wrap gap-2">{actions}</div> : null}
          </div>

          {executiveQuestion || keyVerdict || whyItMatters || recommendedAction ? (
            <div className="grid gap-4 xl:grid-cols-[1.3fr_0.7fr]">
              <article className="rounded-[26px] border border-slate-800 bg-gradient-to-b from-slate-950/94 to-slate-950/72 p-6 shadow-[0_20px_42px_rgba(2,10,26,0.32)]">
                <div className="flex flex-wrap items-start gap-3">
                  {executiveQuestion ? (
                    <span className="rounded-full border border-slate-700 bg-slate-900/70 px-3 py-1 text-[11px] font-semibold uppercase tracking-[0.12em] text-slate-400">
                      {executiveQuestion}
                    </span>
                  ) : null}
                  {recommendedAction ? (
                    <span className="rounded-full border border-teal-500/25 bg-teal-500/10 px-3 py-1 text-[11px] font-semibold uppercase tracking-[0.12em] text-teal-200">
                      Decision first
                    </span>
                  ) : null}
                </div>

                <div className="mt-5 grid gap-5 lg:grid-cols-[1.15fr_0.85fr]">
                  <div>
                    <p className="text-[11px] font-semibold uppercase tracking-[0.14em] text-slate-500">What is happening</p>
                    <p className="mt-3 max-w-[24ch] text-2xl font-semibold leading-tight tracking-tight text-slate-50 sm:text-[2rem]">
                      {keyVerdict || 'No decision verdict available yet.'}
                    </p>
                  </div>
                  <div className="rounded-2xl border border-slate-800 bg-slate-950/55 p-4">
                    <p className="text-[11px] font-semibold uppercase tracking-[0.14em] text-slate-500">Why it matters</p>
                    <p className="mt-3 text-sm leading-7 text-slate-300">
                      {whyItMatters || 'Supporting explanation will appear here once the module has enough context.'}
                    </p>
                  </div>
                </div>
              </article>

              {routedNextStep ? (
                <NextStepPanel
                  title="What To Do Next"
                  label={routedNextStep.label}
                  path={routedNextStep.path!}
                  recommendation={recommendedAction}
                  description={routedNextStep.description}
                  followOnLabels={followOnLabels}
                />
              ) : (
                <aside className="rounded-[24px] border border-teal-500/18 bg-gradient-to-b from-teal-500/10 to-slate-950/70 p-5 shadow-[0_18px_44px_rgba(2,10,26,0.26)]">
                  <p className="text-[11px] uppercase tracking-[0.12em] text-teal-300/90">What To Do Next</p>
                  <div className="mt-4 rounded-2xl border border-teal-500/18 bg-slate-950/55 p-4">
                    <p className="text-[11px] uppercase tracking-[0.1em] text-slate-500">Recommended move</p>
                    <p className="mt-2 text-sm font-medium leading-6 text-slate-100">
                      {recommendedAction || 'Follow the next workflow step to turn the current evidence into a decision.'}
                    </p>
                  </div>
                </aside>
              )}
            </div>
          ) : null}

          <TrustMetadataStrip provenance={provenance} dataFreshness={dataFreshnessQuery.data} />
          {showSampleMode && sampleModeModule ? <SampleModeCallout module={sampleModeModule} /> : null}
        </div>
      </section>
      {children}
    </div>
  );
}
