import { useEffect, useMemo, useState } from 'react';
import { useQuery } from '@tanstack/react-query';
import { Download } from 'lucide-react';

import { buildDashboardScopeKey, useDashboardScopeParams } from '../../app/dashboardScope';
import { useIntelligenceContext } from '../../app/IntelligenceContext';
import { Panel } from '../../components/common/Panel';
import { StateBlock } from '../../components/common/StateBlock';
import { DocumentContextStrip } from '../../components/reporting/DocumentContextStrip';
import type { DashboardDataStateMeta } from '../../features/decisionos/types';
import { getDashboardSection } from '../../lib/api';
import { exportExecutiveSummaryPdf } from '../../lib/export';
import { titleCase } from '../../lib/format';
import {
  resolveForecastDownsideDisplay,
  resolveMetadataCoverageWindow,
  resolveMetadataLastRecalculated,
  resolveMetadataModelVersion,
} from './decisionos/utils';

interface RiskPayload {
  growth_fragility_index?: number;
  concentration_risk_index?: number;
}

interface ExplainPayload {
  rdi_score?: number;
  dominant_contributor?: string;
}

interface NarrativePayload {
  primary_risk_driver?: string;
  stability_outlook?: string;
}

interface DriftPayload {
  drift_score?: number;
  message?: string;
}

interface ForecastPayload {
  downside_probability_3m?: number;
}

interface ExecutivePayload extends DashboardDataStateMeta {
  risk?: RiskPayload;
  explain?: ExplainPayload;
  narrative?: NarrativePayload;
  drift?: DriftPayload;
  forecast?: ForecastPayload;
}

interface PolicyRecommendation {
  decision?: string;
  rationale?: string;
}

interface PolicyPreviewPayload {
  recommendations?: PolicyRecommendation[];
}

interface DecisionsPayload {
  policy_preview?: PolicyPreviewPayload;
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
function structuralHealthClassification(rdiScore: number): string {
  if (rdiScore >= 75) return 'Strong';
  if (rdiScore >= 60) return 'Stable';
  if (rdiScore >= 45) return 'Guarded';
  if (rdiScore >= 30) return 'Fragile';
  return 'Critical';
}

function downsideBand(probability: number): string {
  if (probability >= 0.5) return 'Severe';
  if (probability >= 0.3) return 'Elevated';
  if (probability >= 0.15) return 'Moderate';
  return 'Low';
}

function growthStabilityRating(growthFragilityIndex: number): string {
  if (growthFragilityIndex >= 75) return 'Unstable';
  if (growthFragilityIndex >= 55) return 'Volatile';
  if (growthFragilityIndex >= 35) return 'Adequate';
  return 'Strong';
}

function concentrationExposureLevel(concentrationIndex: number): string {
  if (concentrationIndex >= 75) return 'Critical';
  if (concentrationIndex >= 55) return 'High';
  if (concentrationIndex >= 35) return 'Moderate';
  return 'Low';
}

function driftStabilityScore(driftScore: number, message?: string): string {
  if (message && driftScore <= 0) {
    return 'Insufficient Data';
  }
  if (driftScore >= 65) return 'Regime Shift';
  if (driftScore >= 40) return 'Material Drift';
  if (driftScore >= 20) return 'Emerging Drift';
  return 'Stable';
}

export function ExecutiveSummaryPage() {
  const [isExporting, setIsExporting] = useState(false);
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

  const isLoading = executiveQuery.isLoading || decisionsQuery.isLoading;

  const executiveData = executiveQuery.data;
  const rdiScore = asNumber(executiveData?.explain?.rdi_score, 0);
  const healthClass = structuralHealthClassification(rdiScore);
  const primaryRiskDriver = titleCase(
    String(
      executiveData?.narrative?.primary_risk_driver ||
        executiveData?.explain?.dominant_contributor ||
        'mixed',
    ),
  );
  const downsideDisplay = resolveForecastDownsideDisplay(executiveData?.forecast, 1);
  const downsideRisk =
    downsideDisplay.probability === null
      ? 'Pending'
      : downsideDisplay.isDirectionalOnly
        ? 'Directional'
        : downsideBand(downsideDisplay.probability);
  const downsideNote =
    downsideDisplay.probability === null
      ? 'Forecast downside is not available yet.'
      : downsideDisplay.isDirectionalOnly
        ? `${downsideDisplay.formattedProbability} directional downside signal while calibration remains provisional.`
        : `${downsideDisplay.formattedProbability} modeled downside probability for near-term horizon.`;
  const growthFragilityIndex = asNumber(executiveData?.risk?.growth_fragility_index, 0);
  const growthRating = growthStabilityRating(growthFragilityIndex);
  const concentrationIndex = asNumber(executiveData?.risk?.concentration_risk_index, 0);
  const concentrationLevel = concentrationExposureLevel(concentrationIndex);
  const driftScore = asNumber(executiveData?.drift?.drift_score, 0);
  const driftStability = driftStabilityScore(driftScore, executiveData?.drift?.message);
  const rankedRecommendations = useMemo(
    () => (decisionsQuery.data?.policy_preview?.recommendations ?? []).slice(0, 3),
    [decisionsQuery.data?.policy_preview?.recommendations],
  );

  useEffect(() => {
    setMetadata({
      modelVersion: resolveMetadataModelVersion(executiveData, 'FORECAST_v1'),
      lastRecalculated: resolveMetadataLastRecalculated(executiveData),
      dataCoverageWindow: resolveMetadataCoverageWindow(executiveData, 'Last 90 days'),
    });
  }, [executiveData, setMetadata]);

  const exportSummary = async () => {
    if (isExporting) {
      return;
    }

    try {
      setIsExporting(true);
      await exportExecutiveSummaryPdf({
        title: 'Resilytics Executive Structural Summary',
        subtitle: `Generated ${new Date().toLocaleString()} | Structural Health: ${healthClass}`,
        sections: [
          {
            heading: 'Structural Health Classification',
            lines: [`${healthClass} (RDI ${rdiScore.toFixed(2)})`],
          },
          {
            heading: 'Primary Risk Driver',
            lines: [primaryRiskDriver],
          },
          {
            heading: 'Downside Probability (90 Days)',
            lines: [
              downsideDisplay.formattedProbability
                ? `${downsideRisk} (${downsideDisplay.formattedProbability})${
                    downsideDisplay.isDirectionalOnly ? ' - directional signal while calibration builds' : ''
                  }`
                : `${downsideRisk} (N/A)`,
            ],
          },
          {
            heading: 'Growth Stability Rating',
            lines: [growthRating],
          },
          {
            heading: 'Concentration Exposure Level',
            lines: [concentrationLevel],
          },
          {
            heading: 'Drift Stability Score',
            lines: [driftStability],
          },
          {
            heading: 'Ranked Strategic Recommendation',
            lines: rankedRecommendations.length
              ? rankedRecommendations.map(
                  (item, index) =>
                    `#${index + 1} ${item.decision || 'Action'}: ${item.rationale || 'No rationale provided.'}`,
                )
              : ['No policy recommendation available.'],
          },
        ],
      });
    } finally {
      setIsExporting(false);
    }
  };

  if (isLoading) {
    return (
      <StateBlock
        title="Loading Executive Summary"
        description="Generating board-ready decision intelligence summary."
      />
    );
  }

  if (executiveQuery.isError || !executiveData) {
    return (
      <StateBlock
        title="Executive Summary unavailable"
        description="Failed to load executive decision data from backend."
        tone="danger"
      />
    );
  }

  const summaryRows = [
    {
      label: 'Business Health Classification',
      value: healthClass,
      note: `Business health profile currently maps to ${healthClass.toLowerCase()} conditions.`,
    },
    {
      label: 'Primary Risk Driver',
      value: primaryRiskDriver,
      note: 'Highest downside pressure source requiring immediate operating attention.',
    },
    {
      label: 'Downside Probability (90 Days)',
      value: downsideRisk,
      note: downsideNote,
    },
    {
      label: 'Growth Stability Rating',
      value: growthRating,
      note: `Derived from growth fragility profile (${growthFragilityIndex.toFixed(2)}).`,
    },
    {
      label: 'Concentration Exposure Level',
      value: concentrationLevel,
      note: `Concentration risk index currently at ${concentrationIndex.toFixed(2)}.`,
    },
    {
      label: 'Drift Stability Score',
      value: driftStability,
      note:
        driftStability === 'Insufficient Data'
          ? executiveData?.drift?.message || 'Drift model requires additional daily history.'
          : `Current drift score is ${driftScore.toFixed(2)}.`,
    },
  ];

  return (
    <div className="briefing-document space-y-6">
      <DocumentContextStrip
        title="Executive Decision Summary"
        subtitle="A compact business-health and downside briefing designed for boardroom review and clean export."
        items={[
          { label: 'Recalculated', value: resolveMetadataLastRecalculated(executiveData) },
          { label: 'Health', value: healthClass },
          { label: 'Downside', value: downsideDisplay.displayValue },
          { label: 'Primary Driver', value: primaryRiskDriver },
        ]}
      />
      <Panel
        title="Executive Decision Intelligence Summary"
        subtitle="One-page executive briefing | readability under 60 seconds"
        action={
          <div className="export-omit">
            <button
              type="button"
              onClick={exportSummary}
              disabled={isExporting}
              className="inline-flex items-center gap-2 rounded-lg border border-slate-600 px-3 py-2 text-xs font-semibold text-slate-200 transition hover:border-slate-400 disabled:cursor-not-allowed disabled:opacity-70"
            >
              <Download size={14} />
              {isExporting ? 'Generating PDF...' : 'Export PDF'}
            </button>
          </div>
        }
      >
        <div className="grid gap-3 md:grid-cols-2">
          {summaryRows.map((row) => (
            <article key={row.label} className="rounded-xl border border-slate-700 bg-slate-950/60 p-4">
              <p className="text-xs uppercase tracking-wide text-slate-400">{row.label}</p>
              <p className="mt-2 text-2xl font-semibold text-slate-100">{row.value}</p>
              <p className="mt-2 text-sm text-slate-300">{row.note}</p>
            </article>
          ))}
        </div>

        <div className="mt-4 rounded-xl border border-slate-700 bg-slate-950/60 p-4">
          <p className="text-xs uppercase tracking-wide text-slate-400">Ranked Strategic Recommendation</p>
          {rankedRecommendations.length ? (
            <ol className="mt-2 list-decimal space-y-2 pl-5 text-sm text-slate-200">
              {rankedRecommendations.map((item, index) => (
                <li key={`${item.decision || 'strategy'}-${index}`}>
                  <span className="font-semibold">{item.decision || 'Strategic Action'}</span>
                  <p className="mt-1 text-slate-300">{item.rationale || 'No rationale provided.'}</p>
                </li>
              ))}
            </ol>
          ) : (
            <p className="mt-2 text-sm text-slate-300">No recommendation available from policy ranking engine.</p>
          )}
        </div>

        <div className="mt-4 rounded-xl border border-teal-500/30 bg-teal-500/10 p-4">
          <p className="text-xs uppercase tracking-wide text-teal-200">Executive Note</p>
          <p className="mt-2 text-sm text-teal-100">
            Prioritize concentration normalization and downside compression before aggressive expansion. This sequence
            improves business health while preserving capital efficiency.
          </p>
        </div>
      </Panel>
    </div>
  );
}
