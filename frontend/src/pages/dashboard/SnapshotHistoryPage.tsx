import { useEffect, useMemo, useState } from 'react';
import { useQuery } from '@tanstack/react-query';
import { Line, LineChart, CartesianGrid, ResponsiveContainer, Tooltip, XAxis, YAxis } from 'recharts';

import { buildDashboardScopeKey, useDashboardScopeParams } from '../../app/dashboardScope';
import { useIntelligenceContext } from '../../app/IntelligenceContext';
import { GuidedEmptyStatePanel } from '../../components/decisionos/GuidedEmptyStatePanel';
import { Panel } from '../../components/common/Panel';
import { StateBlock } from '../../components/common/StateBlock';
import { resolveEmptyStateSpec } from '../../features/decisionos/emptyStates';
import { getDashboardSection } from '../../lib/api';
import { formatPercent } from '../../lib/format';
import { DataUploadPage } from './DataUploadPage';
import { DatasetVersionsPage } from './DatasetVersionsPage';

interface RdiHistoryPoint {
  snapshot_date?: string;
  rdi_score?: number;
  model_version?: string;
}

interface ExecutivePayload {
  rdi_history?: RdiHistoryPoint[];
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

function shortDate(value?: string): string {
  if (!value) {
    return '-';
  }
  const parsed = new Date(value);
  if (Number.isNaN(parsed.valueOf())) {
    return value;
  }
  return parsed.toLocaleDateString('en-US', { month: 'short', day: 'numeric' });
}

export function SnapshotHistoryPage() {
  const [tab, setTab] = useState<'timeline' | 'versions' | 'ingestion'>('timeline');
  const { setMetadata } = useIntelligenceContext();
  const scopeParams = useDashboardScopeParams();
  const scopeKey = buildDashboardScopeKey(scopeParams);

  const executiveQuery = useQuery({
    queryKey: ['dashboard', 'executive', scopeKey],
    queryFn: () => getDashboardSection<ExecutivePayload>('executive', scopeParams),
  });

  const timelineData = useMemo(() => {
    return (executiveQuery.data?.rdi_history ?? []).map((point) => ({
      label: shortDate(point.snapshot_date),
      score: asNumber(point.rdi_score, 0),
      model: String(point.model_version || '-'),
      rawDate: point.snapshot_date || '',
    }));
  }, [executiveQuery.data?.rdi_history]);

  const first = timelineData[0];
  const last = timelineData[timelineData.length - 1];
  const trendDelta = last ? last.score - asNumber(first?.score, last.score) : 0;

  useEffect(() => {
    setMetadata({
      modelVersion: String(last?.model || 'FORECAST_v1'),
      lastRecalculated: last?.rawDate ? new Date(last.rawDate).toLocaleString() : 'Awaiting refresh',
      dataCoverageWindow: timelineData.length ? `${timelineData.length} historical snapshots` : 'No snapshots available',
    });
  }, [last?.model, last?.rawDate, setMetadata, timelineData.length]);

  if (executiveQuery.isLoading) {
    return <StateBlock title="Loading snapshot intelligence" description="Fetching historical structural snapshots." />;
  }

  if (executiveQuery.isError) {
    return (
      <StateBlock
        title="Snapshot history unavailable"
        description="Failed to load historical RDI snapshots."
        tone="danger"
      />
    );
  }

  return (
    <div className="space-y-6">
      <Panel
        title="Snapshot History"
        subtitle="Historical RDI trend, model lineage, and dataset version timeline"
      >
        <div className="grid gap-3 lg:grid-cols-4">
          <article className="metric-tile">
            <p>Snapshots</p>
            <strong>{timelineData.length}</strong>
            <span>Recorded structural checkpoints</span>
          </article>
          <article className="metric-tile">
            <p>Latest RDI</p>
            <strong>{asNumber(last?.score, 0).toFixed(2)}</strong>
            <span>Most recent durability verdict</span>
          </article>
          <article className="metric-tile">
            <p>Trend delta</p>
            <strong>{formatPercent(trendDelta, 2)}</strong>
            <span>First snapshot vs latest snapshot</span>
          </article>
          <article className="metric-tile">
            <p>Model version</p>
            <strong>{String(last?.model || 'N/A')}</strong>
            <span>Applied on latest snapshot</span>
          </article>
        </div>
      </Panel>

      <section className="flex flex-wrap gap-2">
        <button
          type="button"
          onClick={() => setTab('timeline')}
          className={`rounded-lg border px-3 py-2 text-xs font-semibold transition ${
            tab === 'timeline'
              ? 'border-teal-400/70 bg-teal-500/10 text-teal-200'
              : 'border-slate-700 text-slate-300 hover:border-slate-500'
          }`}
        >
          Historical RDI Trend
        </button>
        <button
          type="button"
          onClick={() => setTab('versions')}
          className={`rounded-lg border px-3 py-2 text-xs font-semibold transition ${
            tab === 'versions'
              ? 'border-teal-400/70 bg-teal-500/10 text-teal-200'
              : 'border-slate-700 text-slate-300 hover:border-slate-500'
          }`}
        >
          Dataset Version Ledger
        </button>
        <button
          type="button"
          onClick={() => setTab('ingestion')}
          className={`rounded-lg border px-3 py-2 text-xs font-semibold transition ${
            tab === 'ingestion'
              ? 'border-teal-400/70 bg-teal-500/10 text-teal-200'
              : 'border-slate-700 text-slate-300 hover:border-slate-500'
          }`}
        >
          Ingestion + Daily Aggregation
        </button>
      </section>

      {tab === 'timeline' && (
        <Panel
          title="Historical RDI Trend Comparison"
          subtitle="Timeline slider and compare mode reflect in top context bar"
        >
          {timelineData.length ? (
            <div className="h-[360px] w-full">
              <ResponsiveContainer width="100%" height="100%">
                <LineChart data={timelineData} margin={{ top: 8, right: 12, left: 4, bottom: 4 }}>
                  <CartesianGrid strokeDasharray="3 3" stroke="#233041" />
                  <XAxis
                    dataKey="label"
                    tickLine={false}
                    axisLine={false}
                    stroke="#94a3b8"
                    tick={{ fontSize: 11 }}
                    minTickGap={14}
                    interval="preserveStartEnd"
                  />
                  <YAxis
                    tickLine={false}
                    axisLine={false}
                    stroke="#94a3b8"
                    tick={{ fontSize: 11 }}
                    width={52}
                    domain={[0, 100]}
                  />
                  <Tooltip
                    formatter={(value: number | string | undefined, name: string | undefined) => [
                      asNumber(value, 0).toFixed(2),
                      name || 'RDI',
                    ]}
                    contentStyle={{ backgroundColor: '#0b111d', borderColor: '#334155', borderRadius: '10px' }}
                    labelStyle={{ color: '#cbd5e1' }}
                  />
                  <Line type="monotone" dataKey="score" stroke="#2dd4bf" strokeWidth={2.6} dot={false} />
                </LineChart>
              </ResponsiveContainer>
            </div>
          ) : (
            <GuidedEmptyStatePanel {...resolveEmptyStateSpec('snapshot-history', 'no_history')} />
          )}
        </Panel>
      )}

      {tab === 'versions' && <DatasetVersionsPage />}

      {tab === 'ingestion' && <DataUploadPage />}
    </div>
  );
}
