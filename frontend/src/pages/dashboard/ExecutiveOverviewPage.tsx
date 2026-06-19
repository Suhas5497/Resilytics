import { useEffect, useMemo, useState } from 'react';
import { useNavigate } from 'react-router-dom';
import { useQuery } from '@tanstack/react-query';
import { ArrowRight, ShieldAlert } from 'lucide-react';

import { buildDashboardScopeKey, useDashboardScopeParams } from '../../app/dashboardScope';
import { useIntelligenceContext } from '../../app/IntelligenceContext';
import { DecisionObjectCard, type DecisionObject } from '../../components/common/DecisionObjectCard';
import { StateBlock } from '../../components/common/StateBlock';
import type { DashboardDataStateMeta } from '../../features/decisionos/types';
import { getDashboardSection } from '../../lib/api';
import { formatPercent, titleCase } from '../../lib/format';
import {
  resolveForecastDownsideDisplay,
  resolveMetadataCoverageWindow,
  resolveMetadataLastRecalculated,
  resolveMetadataModelVersion,
} from './decisionos/utils';
import { ExecutiveReportsPage } from './ExecutiveReportsPage';
import { ExecutiveSummaryPage } from './ExecutiveSummaryPage';

interface RiskPayload {
  structural_risk_index?: number;
  operational_risk_index?: number;
  concentration_risk_index?: number;
  growth_fragility_index?: number;
}

interface ExplainPayload {
  rdi_score?: number;
}

interface NarrativePayload {
  primary_risk_driver?: string;
}

interface DriftPayload {
  alert_flag?: string;
  drift_score?: number;
}

interface ForecastPayload {
  downside_probability_3m?: number;
}

interface HistoryPoint {
  snapshot_date?: string;
  model_version?: string;
  rdi_score?: number;
}

interface ExecutivePayload extends DashboardDataStateMeta {
  risk?: RiskPayload;
  explain?: ExplainPayload;
  narrative?: NarrativePayload;
  drift?: DriftPayload;
  forecast?: ForecastPayload;
  rdi_history?: HistoryPoint[];
}

interface PolicyRecommendation {
  decision?: string;
  rationale?: string;
  deterministic_result?: {
    confidence?: number;
  };
}

interface DecisionsPayload {
  policy_preview?: {
    recommendations?: PolicyRecommendation[];
  };
  decision_objects?: DecisionObject[];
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

// Mirrors the backend's rdi_label() in hierarchical_risk_service.py — higher
// RDI = more durable = better. Keep these thresholds in sync with that source.
function riskClass(score: number): string {
  if (score >= 75) return 'Strong';
  if (score >= 60) return 'Stable';
  if (score >= 45) return 'Guarded';
  if (score >= 30) return 'Fragile';
  return 'Critical';
}

function confidenceBand(value: number): string {
  if (value >= 0.8) return 'High';
  if (value >= 0.6) return 'Moderate';
  return 'Low';
}

export function ExecutiveOverviewPage() {
  const navigate = useNavigate();
  const [activeEvidenceTab, setActiveEvidenceTab] = useState<'interpretation' | 'evidence' | 'summary'>(
    'interpretation',
  );
  const { setMetadata } = useIntelligenceContext();
  const scopeParams = useDashboardScopeParams();
  const scopeKey = buildDashboardScopeKey(scopeParams);

  const executiveQuery = useQuery({
    queryKey: ['dashboard', 'executive', scopeKey],
    queryFn: () => getDashboardSection<ExecutivePayload>('executive', scopeParams),
  });

  const decisionsQuery = useQuery({
    queryKey: ['dashboard', 'decisions', scopeKey],
    queryFn: () => getDashboardSection<DecisionsPayload>('decisions', scopeParams),
  });

  const executive = executiveQuery.data;
  const decisions = decisionsQuery.data;

  const rdiScore = asNumber(executive?.explain?.rdi_score, 0);
  const driftScore = asNumber(executive?.drift?.drift_score, 0);
  const primaryRiskDriver = titleCase(String(executive?.narrative?.primary_risk_driver || 'mixed'));
  const latestHistory = executive?.rdi_history?.[executive.rdi_history.length - 1];
  const downsideDisplay = resolveForecastDownsideDisplay(executive?.forecast, 1);
  const downsideSentence =
    downsideDisplay.probability === null
      ? 'Forecast downside is not available yet.'
      : downsideDisplay.isDirectionalOnly
        ? `Directional downside signal is ${downsideDisplay.formattedProbability}, but calibration is still provisional.`
        : `Downside probability over 90 days is ${downsideDisplay.formattedProbability}.`;
  const downsideInterpretation =
    downsideDisplay.probability === null
      ? 'Forecast downside is not available yet.'
      : downsideDisplay.isDirectionalOnly
        ? `Forecast downside is a directional signal at ${downsideDisplay.formattedProbability} while calibration builds.`
        : `Forecast downside is ${downsideDisplay.formattedProbability} over the next 90 days.`;

  const topRecommendation = useMemo(
    () => decisions?.policy_preview?.recommendations?.[0],
    [decisions?.policy_preview?.recommendations],
  );
  const topDecisionObject = useMemo(() => decisions?.decision_objects?.[0] ?? null, [decisions?.decision_objects]);
  const recommendationConfidence = asNumber(topRecommendation?.deterministic_result?.confidence, 0);
  const metadataPayload = useMemo(() => {
    const coveragePoints = executive?.rdi_history?.length || 0;
    return {
      modelVersion: resolveMetadataModelVersion(executive, String(latestHistory?.model_version || 'FORECAST_v1')),
      lastRecalculated: resolveMetadataLastRecalculated(executive, latestHistory?.snapshot_date),
      dataCoverageWindow: resolveMetadataCoverageWindow(
        executive,
        coveragePoints > 0 ? `${coveragePoints} snapshots loaded` : 'Last 90 days',
      ),
    };
  }, [executive, latestHistory?.model_version, latestHistory?.snapshot_date]);

  useEffect(() => {
    setMetadata(metadataPayload);
  }, [metadataPayload, setMetadata]);

  if (executiveQuery.isLoading || decisionsQuery.isLoading) {
    return (
      <StateBlock
        title="Loading Executive Verdict"
        description="Composing institutional revenue intelligence hierarchy."
      />
    );
  }

  if (executiveQuery.isError || !executive) {
    return (
      <StateBlock
        title="Executive overview unavailable"
        description="Unable to load structural verdict payload."
        tone="danger"
      />
    );
  }

  const driverCards = [
    {
      label: 'Structural Risk',
      value: asNumber(executive.risk?.structural_risk_index, 0).toFixed(2),
      note: 'Measures downside fragility in durable revenue structure.',
    },
    {
      label: 'Growth Stability',
      value: asNumber(executive.risk?.growth_fragility_index, 0).toFixed(2),
      note: 'Captures growth consistency under stress and variance.',
    },
    {
      label: 'Concentration Risk',
      value: asNumber(executive.risk?.concentration_risk_index, 0).toFixed(2),
      note: 'Quantifies product concentration and dependency pressure.',
    },
    {
      label: 'Operational Volatility',
      value: asNumber(executive.risk?.operational_risk_index, 0).toFixed(2),
      note: 'Tracks intraday volatility and execution instability.',
    },
  ];

  return (
    <div className="space-y-8">
      <section className="institutional-card p-6 lg:p-8">
        <div className="grid gap-6 lg:grid-cols-12">
          <div className="space-y-3 lg:col-span-7">
            <p className="text-xs uppercase tracking-[0.12em] text-slate-400">Layer 1 - Executive Verdict</p>
            <h2 className="text-3xl font-semibold tracking-tight text-slate-50 sm:text-4xl">Revenue Durability Index</h2>
            <div className="flex items-end gap-4">
              <p className="executive-rdi-number">{rdiScore.toFixed(2)}</p>
              <div className="pb-4">
                <p className="text-xs uppercase tracking-[0.12em] text-slate-400">Risk Class</p>
                <p className="text-2xl font-semibold text-slate-100">{riskClass(rdiScore)}</p>
              </div>
            </div>
            <p className="max-w-3xl text-sm leading-7 text-slate-300">
              Primary risk driver is <strong className="text-slate-100">{primaryRiskDriver}</strong>. Current drift flag is{' '}
              <strong className="text-slate-100">{String(executive.drift?.alert_flag || 'N/A')}</strong>.{' '}
              <strong className="text-slate-100">{downsideSentence}</strong>
            </p>
          </div>

          <div className="grid gap-3 sm:grid-cols-2 lg:col-span-5">
            <article className="metric-tile">
              <p>Confidence Score</p>
              <strong>{confidenceBand(recommendationConfidence)}</strong>
              <span>{formatPercent(recommendationConfidence * 100, 1)} model confidence</span>
            </article>
            <article className="metric-tile">
              <p>Primary Risk Driver</p>
              <strong>{primaryRiskDriver}</strong>
              <span>Dominant structural pressure point</span>
            </article>
            <article className="metric-tile">
              <p>Drift Status</p>
              <strong>{String(executive.drift?.alert_flag || 'N/A')}</strong>
              <span>Score {driftScore.toFixed(2)}</span>
            </article>
            <article className="metric-tile">
              <p>Downside Probability</p>
              <strong>{downsideDisplay.displayValue}</strong>
              <span>
                {downsideDisplay.isDirectionalOnly
                  ? 'Directional signal only until forecast calibration clears'
                  : '3-month adverse outcome likelihood'}
              </span>
            </article>
          </div>
        </div>

        <div className="mt-6 flex flex-wrap items-center gap-2 border-t border-slate-800 pt-4">
          <button
            type="button"
            onClick={() => navigate('/dashboard/decision-scenarios')}
            className="inline-flex items-center gap-2 rounded-lg bg-teal-600 px-4 py-2 text-sm font-semibold text-white transition hover:bg-teal-500"
          >
            Open Scenario Lab
            <ArrowRight size={14} />
          </button>
          <button
            type="button"
            onClick={() => navigate('/dashboard/summary')}
            className="inline-flex items-center gap-2 rounded-lg border border-slate-700 px-4 py-2 text-sm font-semibold text-slate-200 transition hover:border-slate-500"
          >
            Open Board Summary
          </button>
          <p className="text-xs text-slate-400">
            Confidence note:{' '}
            {downsideDisplay.isDirectionalOnly
              ? 'forecast downside is a directional signal while calibration builds.'
              : 'values derive from deterministic and stochastic model blending.'}
          </p>
        </div>
      </section>

      <section className="space-y-3">
        <p className="text-xs uppercase tracking-[0.12em] text-slate-400">Layer 2 - Structural Driver Overview</p>
        <div className="grid gap-4 lg:grid-cols-4">
          {driverCards.map((card) => (
            <article key={card.label} className="institutional-card p-4">
              <p className="text-xs uppercase tracking-[0.12em] text-slate-400">{card.label}</p>
              <p className="mt-3 text-3xl font-semibold text-slate-100">{card.value}</p>
              <p className="mt-2 text-sm text-slate-300">{card.note}</p>
            </article>
          ))}
        </div>
      </section>

      <section className="grid gap-6 lg:grid-cols-[320px_1fr]">
        <aside className="institutional-card h-fit p-4">
          <p className="text-xs uppercase tracking-[0.12em] text-slate-400">Layer 3 - Interpretation Rail</p>
          <h3 className="mt-2 text-lg font-semibold text-slate-100">Executive Interpretation</h3>
          <p className="mt-3 text-sm leading-7 text-slate-300">
            Conclusions precede charts. Evidence clusters validate each claim through risk, drift, and scenario impact.
            Deep drill preserves full analytical depth and export capability.
          </p>
          <div className="mt-4 rounded-lg border border-slate-800 bg-slate-950/60 p-3 text-xs text-slate-400">
            <p className="font-semibold uppercase tracking-[0.1em] text-slate-300">Top strategy recommendation</p>
            <p className="mt-1 text-slate-200">{topRecommendation?.decision || 'No recommendation available'}</p>
            <p className="mt-1">{topRecommendation?.rationale || 'Run policy preview for ranked pathways.'}</p>
          </div>
          {topDecisionObject && (
            <div className="mt-4">
              <DecisionObjectCard decision={topDecisionObject} />
            </div>
          )}
        </aside>

        <div className="space-y-4">
          <div className="flex flex-wrap gap-2">
            <button
              type="button"
              onClick={() => setActiveEvidenceTab('interpretation')}
              className={`rounded-lg border px-3 py-2 text-xs font-semibold transition ${
                activeEvidenceTab === 'interpretation'
                  ? 'border-teal-400/70 bg-teal-500/10 text-teal-200'
                  : 'border-slate-700 text-slate-300 hover:border-slate-500'
              }`}
            >
              Verdict Narrative
            </button>
            <button
              type="button"
              onClick={() => setActiveEvidenceTab('evidence')}
              className={`rounded-lg border px-3 py-2 text-xs font-semibold transition ${
                activeEvidenceTab === 'evidence'
                  ? 'border-teal-400/70 bg-teal-500/10 text-teal-200'
                  : 'border-slate-700 text-slate-300 hover:border-slate-500'
              }`}
            >
              Analytical Evidence
            </button>
            <button
              type="button"
              onClick={() => setActiveEvidenceTab('summary')}
              className={`rounded-lg border px-3 py-2 text-xs font-semibold transition ${
                activeEvidenceTab === 'summary'
                  ? 'border-teal-400/70 bg-teal-500/10 text-teal-200'
                  : 'border-slate-700 text-slate-300 hover:border-slate-500'
              }`}
            >
              Printable Summary
            </button>
          </div>

          {activeEvidenceTab === 'interpretation' && (
            <section className="institutional-card p-5">
              <p className="text-xs uppercase tracking-[0.12em] text-slate-400">Contextual explanation</p>
              <p className="mt-3 text-sm leading-7 text-slate-300">
                Structural resilience is currently classified as <strong className="text-slate-100">{riskClass(rdiScore)}</strong>.
                The model identifies <strong className="text-slate-100">{primaryRiskDriver}</strong> as the primary downside
                pressure. Recommendation confidence is{' '}
                <strong className="text-slate-100">{formatPercent(recommendationConfidence * 100, 1)}</strong>.{' '}
                <strong className="text-slate-100">{downsideInterpretation}</strong>
              </p>
              <details className="mt-4 rounded-lg border border-slate-800 bg-slate-950/60 p-3">
                <summary className="cursor-pointer text-sm font-semibold text-slate-200">
                  Confidence calculation note
                </summary>
                <p className="mt-2 text-xs leading-6 text-slate-400">
                  Confidence score combines deterministic policy model signals with scenario envelope uncertainty. Values
                  update on each snapshot refresh. Forecast downside is withheld as a headline when the calibration gate
                  has not passed.
                </p>
              </details>
            </section>
          )}

          {activeEvidenceTab === 'evidence' && (
            <div className="space-y-4">
              <p className="text-sm text-slate-300">
                Micro-insight: charts below substantiate verdict quality, driver attribution, and action confidence.
              </p>
              <ExecutiveReportsPage />
            </div>
          )}

          {activeEvidenceTab === 'summary' && (
            <div className="space-y-4">
              <p className="text-sm text-slate-300">
                Board-ready frame: includes risk class, downside posture, strategy ranking, and action narrative.
              </p>
              <ExecutiveSummaryPage />
            </div>
          )}
        </div>
      </section>

      <section className="institutional-card p-5">
        <p className="text-xs uppercase tracking-[0.12em] text-slate-400">Layer 4 - Strategic Simulation & Forward Intelligence</p>
        <div className="mt-3 grid gap-4 lg:grid-cols-3">
          <article className="rounded-lg border border-slate-800 bg-slate-950/60 p-4">
            <p className="text-xs uppercase tracking-[0.1em] text-slate-400">Scenario simulation engine</p>
            <p className="mt-2 text-sm text-slate-200">
              Run risk-adjusted pathways with confidence bands and downside-frontier comparison.
            </p>
          </article>
          <article className="rounded-lg border border-slate-800 bg-slate-950/60 p-4">
            <p className="text-xs uppercase tracking-[0.1em] text-slate-400">Strategy ranking</p>
            <p className="mt-2 text-sm text-slate-200">
              Portfolio actions are ranked by expected gain, downside probability, and structural score deltas.
            </p>
          </article>
          <article className="rounded-lg border border-slate-800 bg-slate-950/60 p-4">
            <p className="text-xs uppercase tracking-[0.1em] text-slate-400">Forward confidence</p>
            <p className="mt-2 text-sm text-slate-200">
              Recommendations include confidence intervals and risk-adjusted net benefit prioritization.
            </p>
          </article>
        </div>
        <button
          type="button"
          onClick={() => navigate('/dashboard/decision-scenarios')}
          className="mt-4 inline-flex items-center gap-2 rounded-lg border border-teal-500/50 bg-teal-500/10 px-4 py-2 text-sm font-semibold text-teal-200 transition hover:border-teal-400"
        >
          <ShieldAlert size={14} />
          Enter Scenario Lab
        </button>
      </section>
    </div>
  );
}

