import { Sparkles, UploadCloud } from 'lucide-react';
import { useNavigate } from 'react-router-dom';

type SampleModeModule =
  | 'business-health'
  | 'risk-drivers'
  | 'shock-simulator'
  | 'decision-scenarios'
  | 'reports'
  | 'ask-resilytics';

interface SampleModeSpec {
  title: string;
  description: string;
  learns: string[];
}

const SAMPLE_MODE_SPECS: Record<SampleModeModule, SampleModeSpec> = {
  'business-health': {
    title: 'Sample dataset: executive health walkthrough',
    description:
      'You are exploring a sample commerce business so you can see how Resilytics translates uploaded transactions into business health, downside risk, and the next strategic action.',
    learns: [
      'How Business Health summarizes durability and downside pressure.',
      'How trust metadata and coverage context change the confidence of the result.',
      'How the Decision OS frames an executive verdict before you upload live company data.',
    ],
  },
  'risk-drivers': {
    title: 'Sample dataset: structural risk explanation',
    description:
      'This sample shows how Resilytics decomposes risk into structural, concentration, growth, operational, and drift signals using a modeled example tenant.',
    learns: [
      'Which drivers move the risk posture most.',
      'How historical change is converted into a driver narrative.',
      'What evidence the platform uses before suggesting mitigation steps.',
    ],
  },
  'shock-simulator': {
    title: 'Sample dataset: downside scenario testing',
    description:
      'This sample lets you explore how a modeled business responds to revenue shocks, churn events, pricing moves, and cost pressure before using live company data.',
    learns: [
      'How downside probability changes under different shock assumptions.',
      'How mitigation strategies are ranked after a shock run.',
      'What scenario outputs will look like once your own data is connected.',
    ],
  },
  'decision-scenarios': {
    title: 'Sample dataset: strategic scenario comparison',
    description:
      'You are comparing strategy paths on a sample business so you can see how Resilytics evaluates tradeoffs before you replace the sample with live company data.',
    learns: [
      'How strategy options are ranked by impact, risk, and confidence.',
      'How forecast envelopes support a strategic decision, not just reporting.',
      'What the decision workflow will unlock once your company model is live.',
    ],
  },
  reports: {
    title: 'Sample dataset: executive reporting walkthrough',
    description:
      'This report uses the sample business to demonstrate how Resilytics packages metrics, decisions, and evidence into a board-ready executive artifact.',
    learns: [
      'How recommendations are turned into a report structure.',
      'How provenance and confidence are surfaced in executive reporting.',
      'What a live company report will look like after onboarding.',
    ],
  },
  'ask-resilytics': {
    title: 'Sample dataset: guided strategic assistant',
    description:
      'Ask Resilytics is using sample business context so you can see how the assistant explains decisions, routes you through the workflow, and references trust metadata.',
    learns: [
      'How the assistant interprets current business posture.',
      'How questions lead into simulation and decision workflows.',
      'How live company guidance will differ once you upload your own data.',
    ],
  },
};

interface SampleModeCalloutProps {
  module: SampleModeModule;
}

export function SampleModeCallout({ module }: SampleModeCalloutProps) {
  const navigate = useNavigate();
  const spec = SAMPLE_MODE_SPECS[module];

  return (
    <section className="rounded-2xl border border-sky-500/30 bg-sky-500/10 p-5">
      <div className="flex flex-col gap-4 lg:flex-row lg:items-start lg:justify-between">
        <div className="space-y-3">
          <div className="flex items-center gap-2">
            <span className="inline-flex h-9 w-9 items-center justify-center rounded-xl border border-sky-500/30 bg-slate-950/40 text-sky-200">
              <Sparkles size={16} />
            </span>
            <div>
              <p className="text-[11px] uppercase tracking-[0.12em] text-sky-200/80">Sample Dataset</p>
              <h3 className="text-base font-semibold text-slate-50">{spec.title}</h3>
            </div>
          </div>
          <p className="max-w-3xl text-sm leading-7 text-slate-200">{spec.description}</p>
          <div className="grid gap-2 md:grid-cols-3">
            {spec.learns.map((item) => (
              <article key={item} className="rounded-xl border border-sky-500/20 bg-slate-950/35 p-3 text-sm text-slate-200">
                {item}
              </article>
            ))}
          </div>
        </div>

        <div className="flex shrink-0 flex-col gap-2">
          <button
            type="button"
            onClick={() => navigate('/dashboard/onboarding?replace=live')}
            className="inline-flex items-center justify-center gap-2 rounded-xl bg-sky-600 px-4 py-2.5 text-sm font-semibold text-white transition hover:bg-sky-500"
          >
            <UploadCloud size={15} />
            Replace with company data
          </button>
          <button
            type="button"
            onClick={() => navigate('/dashboard/onboarding?replace=live')}
            className="rounded-xl border border-sky-500/25 bg-slate-950/30 px-4 py-2.5 text-sm font-semibold text-sky-100 transition hover:bg-sky-500/10"
          >
            Start data onboarding
          </button>
        </div>
      </div>
    </section>
  );
}
