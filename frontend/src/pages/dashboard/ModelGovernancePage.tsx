import { useEffect, useMemo, useState } from 'react';
import { useQuery } from '@tanstack/react-query';
import { Download } from 'lucide-react';

import { buildDashboardScopeKey, useDashboardScopeParams } from '../../app/dashboardScope';
import { useIntelligenceContext } from '../../app/IntelligenceContext';
import { Panel } from '../../components/common/Panel';
import { StateBlock } from '../../components/common/StateBlock';
import { request } from '../../lib/api';
import { formatPercent } from '../../lib/format';
import { ExecutiveSummaryPage } from './ExecutiveSummaryPage';

interface ExecutiveHistoryPoint {
  snapshot_date?: string;
  rdi_score?: number;
  model_version?: string;
}

interface ExecutivePayload {
  rdi_history?: ExecutiveHistoryPoint[];
}

interface DatasetVersionRow {
  id: number;
  version_label?: string;
  source_name?: string;
  quality_score?: number;
  active?: boolean;
  created_at?: string;
}

interface DatasetVersionsResponse {
  items?: DatasetVersionRow[];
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

export function ModelGovernancePage() {
  const [tab, setTab] = useState<'governance' | 'executive-summary' | 'version-table'>('governance');
  const { setMetadata } = useIntelligenceContext();
  const scopeParams = useDashboardScopeParams();
  const scopeKey = buildDashboardScopeKey(scopeParams);

  const executiveQuery = useQuery({
    queryKey: ['dashboard', 'executive', scopeKey],
    queryFn: () => request<ExecutivePayload>('/api/v1/dashboard/executive', { params: scopeParams }),
  });

  const versionsQuery = useQuery({
    queryKey: ['dataset-versions-governance'],
    queryFn: () => request<DatasetVersionsResponse>('/api/v1/kpi/warehouse/dataset-versions?limit=30'),
  });

  const latestHistory = executiveQuery.data?.rdi_history?.[executiveQuery.data.rdi_history.length - 1];
  const previousHistory =
    executiveQuery.data?.rdi_history?.[Math.max((executiveQuery.data.rdi_history.length || 1) - 2, 0)];
  const driftBetweenSnapshots =
    asNumber(latestHistory?.rdi_score, 0) - asNumber(previousHistory?.rdi_score, asNumber(latestHistory?.rdi_score, 0));

  const activeVersion = useMemo(
    () => (versionsQuery.data?.items ?? []).find((item) => item.active),
    [versionsQuery.data?.items],
  );

  useEffect(() => {
    setMetadata({
      modelVersion: String(latestHistory?.model_version || activeVersion?.version_label || 'FORECAST_v1'),
      lastRecalculated: latestHistory?.snapshot_date
        ? new Date(latestHistory.snapshot_date).toLocaleString()
        : 'Awaiting refresh',
      dataCoverageWindow:
        (versionsQuery.data?.items ?? []).length > 0
          ? `${(versionsQuery.data?.items ?? []).length} governed dataset versions`
          : 'Last 90 days',
    });
  }, [
    activeVersion?.version_label,
    latestHistory?.model_version,
    latestHistory?.snapshot_date,
    setMetadata,
    versionsQuery.data?.items,
  ]);

  if (executiveQuery.isLoading || versionsQuery.isLoading) {
    return (
      <StateBlock
        title="Loading model governance"
        description="Compiling model version lineage and snapshot governance records."
      />
    );
  }

  if (executiveQuery.isError || versionsQuery.isError) {
    return (
      <StateBlock
        title="Model governance unavailable"
        description="Unable to load governance telemetry from backend."
        tone="danger"
      />
    );
  }

  return (
    <div className="space-y-6">
      <Panel
        title="Model Governance"
        subtitle="Version lineage, confidence notes, and board-ready governance controls"
        action={
          <button
            type="button"
            onClick={() => setTab('executive-summary')}
            className="inline-flex items-center gap-2 rounded-lg border border-slate-700 px-3 py-2 text-xs font-semibold text-slate-200 transition hover:border-slate-500"
          >
            <Download size={13} />
            Export to Board PDF
          </button>
        }
      >
        <div className="grid gap-3 lg:grid-cols-4">
          <article className="metric-tile">
            <p>Model Version</p>
            <strong>{String(latestHistory?.model_version || activeVersion?.version_label || 'N/A')}</strong>
            <span>Current production lineage tag</span>
          </article>
          <article className="metric-tile">
            <p>Last recalculated</p>
            <strong>
              {latestHistory?.snapshot_date ? new Date(latestHistory.snapshot_date).toLocaleDateString() : 'N/A'}
            </strong>
            <span>Most recent scoring snapshot</span>
          </article>
          <article className="metric-tile">
            <p>Snapshot drift delta</p>
            <strong>{formatPercent(driftBetweenSnapshots, 2)}</strong>
            <span>Sequential RDI movement</span>
          </article>
          <article className="metric-tile">
            <p>Active dataset version</p>
            <strong>{String(activeVersion?.version_label || 'N/A')}</strong>
            <span>Ledger state used by live models</span>
          </article>
        </div>

        <div className="mt-4 rounded-lg border border-slate-800 bg-slate-950/60 p-3 text-xs text-slate-400">
          Confidence calculation note: scenario confidence combines deterministic ranking consistency and historical
          volatility envelope fit.
        </div>
      </Panel>

      <section className="flex flex-wrap gap-2">
        <button
          type="button"
          onClick={() => setTab('governance')}
          className={`rounded-lg border px-3 py-2 text-xs font-semibold transition ${
            tab === 'governance'
              ? 'border-teal-400/70 bg-teal-500/10 text-teal-200'
              : 'border-slate-700 text-slate-300 hover:border-slate-500'
          }`}
        >
          Governance Notes
        </button>
        <button
          type="button"
          onClick={() => setTab('executive-summary')}
          className={`rounded-lg border px-3 py-2 text-xs font-semibold transition ${
            tab === 'executive-summary'
              ? 'border-teal-400/70 bg-teal-500/10 text-teal-200'
              : 'border-slate-700 text-slate-300 hover:border-slate-500'
          }`}
        >
          Executive Summary Frame
        </button>
        <button
          type="button"
          onClick={() => setTab('version-table')}
          className={`rounded-lg border px-3 py-2 text-xs font-semibold transition ${
            tab === 'version-table'
              ? 'border-teal-400/70 bg-teal-500/10 text-teal-200'
              : 'border-slate-700 text-slate-300 hover:border-slate-500'
          }`}
        >
          Version Registry
        </button>
      </section>

      {tab === 'governance' && (
        <Panel
          title="Governance Interpretation"
          subtitle="Institutional controls that increase confidence and pricing power"
        >
          <div className="grid gap-4 lg:grid-cols-3">
            <article className="rounded-lg border border-slate-800 bg-slate-950/60 p-4">
              <p className="text-xs uppercase tracking-[0.1em] text-slate-400">Version tracking</p>
              <p className="mt-2 text-sm text-slate-200">
                Every structural verdict references a model version and dataset version lineage for auditability.
              </p>
            </article>
            <article className="rounded-lg border border-slate-800 bg-slate-950/60 p-4">
              <p className="text-xs uppercase tracking-[0.1em] text-slate-400">Data coverage window</p>
              <p className="mt-2 text-sm text-slate-200">
                Coverage metadata communicates temporal reliability for board-level interpretation.
              </p>
            </article>
            <article className="rounded-lg border border-slate-800 bg-slate-950/60 p-4">
              <p className="text-xs uppercase tracking-[0.1em] text-slate-400">Snapshot comparability</p>
              <p className="mt-2 text-sm text-slate-200">
                Compare mode and multi-quarter overlay preserve institutional continuity in strategic reviews.
              </p>
            </article>
          </div>
        </Panel>
      )}

      {tab === 'executive-summary' && <ExecutiveSummaryPage />}

      {tab === 'version-table' && (
        <Panel title="Dataset Version Registry" subtitle="Model input lineage and quality checkpoints">
          {(versionsQuery.data?.items ?? []).length ? (
            <div className="overflow-x-auto rounded-xl border border-slate-700">
              <table className="min-w-full divide-y divide-slate-700 text-sm">
                <thead className="bg-slate-950/70 text-xs uppercase tracking-wide text-slate-400">
                  <tr>
                    <th className="px-3 py-2 text-left font-medium">Version</th>
                    <th className="px-3 py-2 text-left font-medium">Source</th>
                    <th className="px-3 py-2 text-left font-medium">Quality</th>
                    <th className="px-3 py-2 text-left font-medium">State</th>
                    <th className="px-3 py-2 text-left font-medium">Created</th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-slate-800 bg-slate-900/50 text-slate-200">
                  {(versionsQuery.data?.items ?? []).map((row) => (
                    <tr key={row.id}>
                      <td className="whitespace-nowrap px-3 py-2">{row.version_label || `v-${row.id}`}</td>
                      <td className="px-3 py-2">{row.source_name || '-'}</td>
                      <td className="whitespace-nowrap px-3 py-2">{formatPercent(asNumber(row.quality_score, 0), 2)}</td>
                      <td className="whitespace-nowrap px-3 py-2">{row.active ? 'Active' : 'Archived'}</td>
                      <td className="whitespace-nowrap px-3 py-2">
                        {row.created_at ? new Date(row.created_at).toLocaleString() : '-'}
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          ) : (
            <StateBlock title="No model versions" description="Upload data to generate governed model versions." />
          )}
        </Panel>
      )}
    </div>
  );
}
