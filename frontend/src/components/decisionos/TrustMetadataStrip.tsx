import { memo } from 'react';
import { Link } from 'react-router-dom';

import type { DataFreshnessResponse } from '../../features/onboarding/hooks';
import type { ProvenanceMetadata } from '../../features/decisionos/types';

interface TrustMetadataStripProps {
  provenance?: ProvenanceMetadata | null;
  dataFreshness?: DataFreshnessResponse | null;
}

function labelTone(value: string): string {
  const normalized = value.trim().toLowerCase();
  if (
    normalized === 'high'
    || normalized === 'high_confidence'
    || normalized === 'healthy'
    || normalized === 'live'
    || normalized === 'live_data'
    || normalized === 'supported'
    || normalized === 'decision_ready'
  ) {
    return 'border-emerald-500/30 bg-emerald-500/10 text-emerald-200';
  }
  if (
    normalized === 'medium'
    || normalized === 'calibrated'
    || normalized === 'warning'
    || normalized === 'review'
    || normalized === 'stale'
    || normalized === 'stale_data'
    || normalized === 'guarded'
  ) {
    return 'border-amber-500/30 bg-amber-500/10 text-amber-200';
  }
  if (
    normalized === 'sample_only'
    || normalized === 'sample'
    || normalized === 'sample_data'
  ) {
    return 'border-sky-500/30 bg-sky-500/10 text-sky-200';
  }
  if (
    normalized === 'critical'
    || normalized === 'blocked'
    || normalized === 'failed'
    || normalized === 'error'
    || normalized === 'low'
    || normalized === 'no_data'
    || normalized === 'insufficient_data'
  ) {
    return 'border-rose-500/30 bg-rose-500/10 text-rose-200';
  }
  return 'border-slate-700 bg-slate-900/60 text-slate-200';
}

function formatDate(value?: string | null): string | null {
  if (!value) {
    return null;
  }
  const parsed = new Date(value);
  if (Number.isNaN(parsed.valueOf())) {
    return value;
  }
  return parsed.toLocaleString();
}

function formatCoverageWindow(start?: string | null, end?: string | null): string | null {
  if (!start && !end) {
    return null;
  }
  if (start && end) {
    return `${start} to ${end}`;
  }
  return start || end || null;
}

function formatScore(value?: number | null): string | null {
  if (value === null || value === undefined || !Number.isFinite(value)) {
    return null;
  }
  return value.toFixed(2);
}

function formatPercent(value?: number | null): string | null {
  if (value === null || value === undefined || !Number.isFinite(value)) {
    return null;
  }
  return `${value.toFixed(1)}%`;
}

function formatCount(value?: number | null): string | null {
  if (value === null || value === undefined || !Number.isFinite(value)) {
    return null;
  }
  return value.toLocaleString();
}

function humanize(value?: string | null): string | null {
  const text = String(value || '').trim();
  if (!text) {
    return null;
  }
  return text
    .replace(/_/g, ' ')
    .replace(/\b\w/g, (character) => character.toUpperCase());
}

function datasetDecisionState(decisionReady?: boolean | null): string | null {
  if (decisionReady === null || decisionReady === undefined) {
    return null;
  }
  return decisionReady ? 'Decision Ready' : 'Review Required';
}

export const TrustMetadataStrip = memo(function TrustMetadataStrip({
  provenance,
  dataFreshness,
}: TrustMetadataStripProps) {
  const freshness = dataFreshness?.freshness || null;
  const activeDataset = dataFreshness?.active_dataset || null;
  const governance = dataFreshness?.governance || null;
  const connectors = dataFreshness?.connectors || null;

  if (!provenance && !freshness && !activeDataset) {
    return null;
  }

  const confidence = provenance?.confidence_level || 'unknown';
  const origin = provenance?.data_origin || 'unknown';
  const staleness = provenance?.staleness_label || 'unknown';
  const summary = provenance?.provenance_summary;
  const coverageWindow = formatCoverageWindow(provenance?.data_window_start, provenance?.data_window_end);
  const lastCalculated = formatDate(provenance?.last_calculated_at);
  const reliability = formatScore(provenance?.reliability_score);
  const datasetTrust = humanize(activeDataset?.trust_status);
  const datasetDecisionReady = datasetDecisionState(activeDataset?.decision_ready);
  const semanticFamily = humanize(activeDataset?.quality_report?.dataset_semantics?.detected_family);
  const rejectionRate = formatPercent(activeDataset?.quality_report?.rejection_rate);
  const modelingCoverage = formatPercent(activeDataset?.quality_report?.modeling_coverage_score);
  const sourceQuality = formatPercent(activeDataset?.quality_report?.source_quality_score);
  const workspaceState = humanize(freshness?.data_state);
  const latestLiveSignal = formatDate(freshness?.latest_live_signal_at);
  const latestDatasetActivated = formatDate(freshness?.latest_dataset_activated_at);
  const connectorAttentionCount = formatCount(connectors?.attention_required);
  const connectorHealthyCount = formatCount(connectors?.healthy);
  const connectorTotalCount = formatCount(connectors?.total);
  const datasetSummary = activeDataset
    ? [
        activeDataset.source_name || activeDataset.version_label || 'Active dataset available',
        datasetTrust ? `${datasetTrust} trust` : null,
        semanticFamily ? `${semanticFamily} semantics` : null,
        rejectionRate ? `${rejectionRate} rejection rate` : null,
      ]
        .filter((value): value is string => Boolean(value))
        .join(' | ')
    : null;

  return (
    <section className="rounded-[22px] border border-slate-800 bg-gradient-to-b from-slate-950/85 to-slate-950/65 p-4 shadow-[0_10px_28px_rgba(2,6,23,0.16)]">
      <div className="flex flex-col gap-3 lg:flex-row lg:items-start lg:justify-between">
        <div className="space-y-2">
          <p className="text-[11px] font-semibold uppercase tracking-[0.14em] text-slate-500">Trust And Provenance</p>
          <p className="text-sm leading-6 text-slate-300">
            {summary || 'This output includes backend-owned provenance and reliability metadata.'}
          </p>
          {datasetSummary ? <p className="text-sm leading-6 text-slate-400">{datasetSummary}</p> : null}
        </div>
        <div className="flex flex-wrap gap-2">
          <span className={`rounded-full border px-3 py-1 text-xs font-semibold ${labelTone(confidence)}`}>
            Confidence {String(confidence).replace(/_/g, ' ')}
          </span>
          <span className={`rounded-full border px-3 py-1 text-xs font-semibold ${labelTone(origin)}`}>
            {String(origin).replace(/_/g, ' ')}
          </span>
          <span className={`rounded-full border px-3 py-1 text-xs font-semibold ${labelTone(staleness)}`}>
            {String(staleness).replace(/_/g, ' ')}
          </span>
          {datasetTrust ? (
            <span className={`rounded-full border px-3 py-1 text-xs font-semibold ${labelTone(datasetTrust)}`}>
              Dataset {datasetTrust}
            </span>
          ) : null}
          {datasetDecisionReady ? (
            <span
              className={`rounded-full border px-3 py-1 text-xs font-semibold ${labelTone(activeDataset?.decision_ready ? 'decision_ready' : 'warning')}`}
            >
              {datasetDecisionReady}
            </span>
          ) : null}
          {semanticFamily ? (
            <span className={`rounded-full border px-3 py-1 text-xs font-semibold ${labelTone(semanticFamily.toLowerCase())}`}>
              {semanticFamily}
            </span>
          ) : null}
          {workspaceState ? (
            <span
              className={`rounded-full border px-3 py-1 text-xs font-semibold ${labelTone(String(freshness?.data_state || workspaceState).toLowerCase())}`}
            >
              Workspace {workspaceState}
            </span>
          ) : null}
        </div>
      </div>

      <details className="mt-4 rounded-2xl border border-slate-800 bg-slate-950/80 p-4">
        <summary className="cursor-pointer list-none text-sm font-semibold text-slate-100">
          View trust details
        </summary>
        <div className="mt-4 grid gap-3 md:grid-cols-2 xl:grid-cols-3">
          <article className="rounded-2xl border border-slate-800 bg-slate-950/60 p-3">
            <p className="text-[11px] font-semibold uppercase tracking-[0.1em] text-slate-500">Last Recalculated</p>
            <p className="mt-2 text-sm text-slate-200">{lastCalculated || 'Unavailable'}</p>
          </article>
          <article className="rounded-2xl border border-slate-800 bg-slate-950/60 p-3">
            <p className="text-[11px] font-semibold uppercase tracking-[0.1em] text-slate-500">Data Window</p>
            <p className="mt-2 text-sm text-slate-200">{coverageWindow || 'Unavailable'}</p>
          </article>
          <article className="rounded-2xl border border-slate-800 bg-slate-950/60 p-3">
            <p className="text-[11px] font-semibold uppercase tracking-[0.1em] text-slate-500">Coverage</p>
            <p className="mt-2 text-sm text-slate-200">
              {provenance?.data_coverage_days ? `${provenance.data_coverage_days} days` : 'Unavailable'}
            </p>
          </article>
          <article className="rounded-2xl border border-slate-800 bg-slate-950/60 p-3">
            <p className="text-[11px] font-semibold uppercase tracking-[0.1em] text-slate-500">Model Version</p>
            <p className="mt-2 text-sm text-slate-200">{provenance?.model_version || 'Unavailable'}</p>
          </article>
          <article className="rounded-2xl border border-slate-800 bg-slate-950/60 p-3">
            <p className="text-[11px] font-semibold uppercase tracking-[0.1em] text-slate-500">Reliability Score</p>
            <p className="mt-2 text-sm text-slate-200">{reliability || 'Unavailable'}</p>
          </article>
          <article className="rounded-2xl border border-slate-800 bg-slate-950/60 p-3">
            <p className="text-[11px] font-semibold uppercase tracking-[0.1em] text-slate-500">Calculation Basis</p>
            <p className="mt-2 text-sm text-slate-200">{provenance?.calculation_basis || 'Unavailable'}</p>
          </article>
          {activeDataset ? (
            <article className="rounded-2xl border border-slate-800 bg-slate-950/60 p-3">
              <p className="text-[11px] font-semibold uppercase tracking-[0.1em] text-slate-500">Active Dataset</p>
              <p className="mt-2 text-sm text-slate-200">
                {activeDataset.version_label || activeDataset.source_name || 'Unavailable'}
              </p>
            </article>
          ) : null}
          {activeDataset?.source_name ? (
            <article className="rounded-2xl border border-slate-800 bg-slate-950/60 p-3">
              <p className="text-[11px] font-semibold uppercase tracking-[0.1em] text-slate-500">Dataset Source</p>
              <p className="mt-2 text-sm text-slate-200">{activeDataset.source_name}</p>
            </article>
          ) : null}
          {datasetTrust ? (
            <article className="rounded-2xl border border-slate-800 bg-slate-950/60 p-3">
              <p className="text-[11px] font-semibold uppercase tracking-[0.1em] text-slate-500">Dataset Trust</p>
              <p className="mt-2 text-sm text-slate-200">{datasetTrust}</p>
            </article>
          ) : null}
          {semanticFamily ? (
            <article className="rounded-2xl border border-slate-800 bg-slate-950/60 p-3">
              <p className="text-[11px] font-semibold uppercase tracking-[0.1em] text-slate-500">Dataset Semantics</p>
              <p className="mt-2 text-sm text-slate-200">{semanticFamily}</p>
            </article>
          ) : null}
          {modelingCoverage ? (
            <article className="rounded-2xl border border-slate-800 bg-slate-950/60 p-3">
              <p className="text-[11px] font-semibold uppercase tracking-[0.1em] text-slate-500">Modeling Coverage</p>
              <p className="mt-2 text-sm text-slate-200">{modelingCoverage}</p>
            </article>
          ) : null}
          {rejectionRate ? (
            <article className="rounded-2xl border border-slate-800 bg-slate-950/60 p-3">
              <p className="text-[11px] font-semibold uppercase tracking-[0.1em] text-slate-500">Rejection Rate</p>
              <p className="mt-2 text-sm text-slate-200">{rejectionRate}</p>
            </article>
          ) : null}
          {sourceQuality ? (
            <article className="rounded-2xl border border-slate-800 bg-slate-950/60 p-3">
              <p className="text-[11px] font-semibold uppercase tracking-[0.1em] text-slate-500">Source Quality</p>
              <p className="mt-2 text-sm text-slate-200">{sourceQuality}</p>
            </article>
          ) : null}
          {workspaceState ? (
            <article className="rounded-2xl border border-slate-800 bg-slate-950/60 p-3">
              <p className="text-[11px] font-semibold uppercase tracking-[0.1em] text-slate-500">Workspace State</p>
              <p className="mt-2 text-sm text-slate-200">{workspaceState}</p>
            </article>
          ) : null}
          {latestDatasetActivated ? (
            <article className="rounded-2xl border border-slate-800 bg-slate-950/60 p-3">
              <p className="text-[11px] font-semibold uppercase tracking-[0.1em] text-slate-500">Dataset Activated</p>
              <p className="mt-2 text-sm text-slate-200">{latestDatasetActivated}</p>
            </article>
          ) : null}
          {latestLiveSignal ? (
            <article className="rounded-2xl border border-slate-800 bg-slate-950/60 p-3">
              <p className="text-[11px] font-semibold uppercase tracking-[0.1em] text-slate-500">Latest Live Signal</p>
              <p className="mt-2 text-sm text-slate-200">{latestLiveSignal}</p>
            </article>
          ) : null}
          {governance ? (
            <article className="rounded-2xl border border-slate-800 bg-slate-950/60 p-3">
              <p className="text-[11px] font-semibold uppercase tracking-[0.1em] text-slate-500">Governance Queue</p>
              <p className="mt-2 text-sm text-slate-200">
                {formatCount(governance.pending_approvals) || '0'} pending approvals | {formatCount(governance.open_alerts) || '0'} open alerts
              </p>
            </article>
          ) : null}
          {connectors ? (
            <article className="rounded-2xl border border-slate-800 bg-slate-950/60 p-3">
              <p className="text-[11px] font-semibold uppercase tracking-[0.1em] text-slate-500">Connector Health</p>
              <p className="mt-2 text-sm text-slate-200">
                {connectorHealthyCount || '0'} healthy / {connectorTotalCount || '0'} total
              </p>
              <p className="mt-1 text-xs text-slate-400">
                {connectorAttentionCount || '0'} requiring attention
              </p>
            </article>
          ) : null}
          {provenance?.sample_size ? (
            <article className="rounded-2xl border border-slate-800 bg-slate-950/60 p-3">
              <p className="text-[11px] font-semibold uppercase tracking-[0.1em] text-slate-500">Sample Size</p>
              <p className="mt-2 text-sm text-slate-200">{provenance.sample_size}</p>
            </article>
          ) : null}
          {provenance?.coverage_90 !== null && provenance?.coverage_90 !== undefined ? (
            <article className="rounded-2xl border border-slate-800 bg-slate-950/60 p-3">
              <p className="text-[11px] font-semibold uppercase tracking-[0.1em] text-slate-500">Coverage 90</p>
              <p className="mt-2 text-sm text-slate-200">{provenance.coverage_90.toFixed(2)}</p>
            </article>
          ) : null}
          {provenance?.coverage_95 !== null && provenance?.coverage_95 !== undefined ? (
            <article className="rounded-2xl border border-slate-800 bg-slate-950/60 p-3">
              <p className="text-[11px] font-semibold uppercase tracking-[0.1em] text-slate-500">Coverage 95</p>
              <p className="mt-2 text-sm text-slate-200">{provenance.coverage_95.toFixed(2)}</p>
            </article>
          ) : null}
        </div>
        {provenance?.calibration_warning ? (
          <div className="mt-4 rounded-xl border border-amber-500/30 bg-amber-500/10 p-3 text-sm text-amber-100">
            {provenance.calibration_warning}
          </div>
        ) : null}
        {freshness?.data_state_reason ? (
          <div className="mt-3 rounded-xl border border-slate-700 bg-slate-900/60 p-3 text-sm text-slate-200">
            Workspace note: {freshness.data_state_reason}
          </div>
        ) : null}
        {provenance?.recommended_next_action ? (
          <div className="mt-3 rounded-xl border border-teal-500/25 bg-teal-500/8 p-3 text-sm text-teal-100">
            Next action: {provenance.recommended_next_action}
          </div>
        ) : null}
        <div className="mt-4 flex flex-wrap gap-2">
          <Link
            to="/dashboard/dataset-versions"
            className="rounded-full border border-slate-700 bg-slate-900/70 px-3 py-2 text-xs font-semibold text-slate-200 transition hover:border-teal-500/60 hover:text-white"
          >
            Review Dataset Ledger
          </Link>
          <Link
            to="/dashboard/model-governance"
            className="rounded-full border border-slate-700 bg-slate-900/70 px-3 py-2 text-xs font-semibold text-slate-200 transition hover:border-teal-500/60 hover:text-white"
          >
            Open Governance
          </Link>
        </div>
      </details>
    </section>
  );
});
