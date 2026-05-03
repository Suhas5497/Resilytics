import { useMemo, useState } from 'react';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { Loader2, RefreshCw, Trash2 } from 'lucide-react';

import { Panel } from '../../components/common/Panel';
import { StateBlock } from '../../components/common/StateBlock';
import { formatNumber, formatPercent } from '../../lib/format';
import { downloadBlob } from '../../lib/export';
import { getAccessToken, getApiBaseUrl, isApiError, request } from '../../lib/api';

interface DatasetVersionItem {
  id: number;
  version_label?: string;
  source_name?: string | null;
  source_format?: string | null;
  dataset_mode?: string | null;
  rows_received?: number;
  rows_parsed?: number;
  rows_canonical?: number;
  rows_modeled?: number;
  rows_rejected?: number;
  rows_inserted?: number;
  rows_skipped?: number;
  rejection_rate?: number;
  quality_score?: number;
  source_quality_score?: number;
  modeling_coverage_score?: number;
  trust_status?: string | null;
  decision_ready?: boolean;
  top_rejection_reason?: string | null;
  active?: boolean;
  created_at?: string | null;
  activated_at?: string | null;
}

interface DatasetVersionsResponse {
  items?: DatasetVersionItem[];
}

interface DatasetVersionMutationResponse {
  message?: string;
  deleted_version_id?: number;
  deleted_version_ids?: number[];
  skipped_count?: number;
}

interface CompareResponse {
  comparison?: {
    comparison?: ComparisonRow[];
  };
}

interface ComparisonRow {
  metric?: string;
  previous_value?: number;
  current_value?: number;
  delta?: number;
  delta_percent?: number | null;
}

interface QualityReportResponse {
  dataset_version_id?: number;
  version_label?: string;
  quality_score?: number;
  source_quality_score?: number;
  modeling_coverage_score?: number;
  trust_status?: string;
  decision_ready?: boolean;
  rows_received?: number;
  rows_parsed?: number;
  rows_canonical?: number;
  rows_modeled?: number;
  rows_rejected?: number;
  rejection_rate?: number;
  top_rejection_reason?: string | null;
  quality_report?: Record<string, unknown>;
  rejection_report_download_url?: string;
  issues?: Array<{
    severity?: string;
    issue_type?: string;
    message?: string;
    affected_rows?: number | null;
  }>;
}

interface RejectionCategory {
  stage?: string;
  reason?: string;
  count?: number;
}

interface RejectionSample {
  source_row_ref?: number | null;
  rejection_stage?: string;
  rejection_reason?: string;
  message?: string;
  raw_values?: Record<string, unknown>;
}

interface ComparisonSummary {
  coverageDelta: number;
  rejectionDelta: number;
  sourceQualityDelta: number;
}

function metricLabel(metric?: string): string {
  if (!metric) {
    return '-';
  }
  return metric.replace(/_/g, ' ').replace(/\b\w/g, (char) => char.toUpperCase());
}

function humanize(value?: string | null): string {
  return value ? value.replace(/_/g, ' ').replace(/\b\w/g, (char) => char.toUpperCase()) : '-';
}

function coveragePercent(
  item: Pick<DatasetVersionItem, 'modeling_coverage_score' | 'rows_modeled' | 'rows_inserted' | 'rows_received'>,
): number {
  if (typeof item.modeling_coverage_score === 'number' && Number.isFinite(item.modeling_coverage_score)) {
    return item.modeling_coverage_score;
  }

  const received = item.rows_received || 0;
  const modeled = item.rows_modeled ?? item.rows_inserted ?? 0;
  if (!received) {
    return 0;
  }
  return (modeled / received) * 100;
}

function trustBadgeClass(status?: string | null): string {
  switch ((status || '').toLowerCase()) {
    case 'critical':
      return 'border-rose-500/50 bg-rose-500/10 text-rose-200';
    case 'warning':
      return 'border-amber-500/50 bg-amber-500/10 text-amber-200';
    default:
      return 'border-emerald-500/50 bg-emerald-500/10 text-emerald-200';
  }
}

function trustSummary(
  item: Pick<DatasetVersionItem, 'trust_status' | 'rejection_rate' | 'decision_ready' | 'top_rejection_reason'>,
): string {
  const rate = formatPercent(item.rejection_rate || 0, 1);
  const reason = item.top_rejection_reason ? humanize(item.top_rejection_reason) : null;
  if ((item.trust_status || '').toLowerCase() === 'critical') {
    return `Critical - ${rate} rows rejected${reason ? `, led by ${reason}` : ''}`;
  }
  if ((item.trust_status || '').toLowerCase() === 'warning') {
    return `Warning - ${rate} rows rejected${reason ? `, led by ${reason}` : ''}`;
  }
  return item.decision_ready ? `Healthy - decision-ready with ${rate} rejected` : 'Healthy - review before decision use';
}

function summarizeRawValues(rawValues?: Record<string, unknown>): string {
  if (!rawValues || Object.keys(rawValues).length === 0) {
    return 'No sampled field values';
  }

  return Object.entries(rawValues)
    .slice(0, 3)
    .map(([key, value]) => `${humanize(key)}: ${String(value)}`)
    .join(' - ');
}

export function DatasetVersionsPage() {
  const queryClient = useQueryClient();
  const [error, setError] = useState<string | null>(null);
  const [notice, setNotice] = useState<string | null>(null);
  const [baseVersionId, setBaseVersionId] = useState<number | null>(null);
  const [targetVersionId, setTargetVersionId] = useState<number | null>(null);
  const [compareRows, setCompareRows] = useState<ComparisonRow[]>([]);
  const [qualityReport, setQualityReport] = useState<QualityReportResponse | null>(null);
  const [qualityReportVersionId, setQualityReportVersionId] = useState<number | null>(null);
  const [downloadingVersionId, setDownloadingVersionId] = useState<number | null>(null);
  const [pendingDeleteVersionId, setPendingDeleteVersionId] = useState<number | null>(null);

  const versionsQuery = useQuery({
    queryKey: ['dataset-versions'],
    queryFn: () => request<DatasetVersionsResponse>('/api/v1/kpi/warehouse/dataset-versions?limit=100'),
  });

  const items = useMemo(() => versionsQuery.data?.items ?? [], [versionsQuery.data?.items]);
  const archivedItems = useMemo(() => items.filter((item) => !item.active), [items]);
  const versionsById = useMemo(() => new Map(items.map((item) => [item.id, item])), [items]);

  const clearDeletedVersionState = (versionIds: number[]) => {
    if (versionIds.length === 0) {
      return;
    }
    setBaseVersionId((current) => (current !== null && versionIds.includes(current) ? null : current));
    setTargetVersionId((current) => (current !== null && versionIds.includes(current) ? null : current));
    setQualityReportVersionId((current) => (current !== null && versionIds.includes(current) ? null : current));
    setQualityReport((current) =>
      current?.dataset_version_id !== undefined && versionIds.includes(current.dataset_version_id) ? null : current,
    );
    setCompareRows([]);
  };

  const comparisonSummary = useMemo<ComparisonSummary | null>(() => {
    if (!baseVersionId || !targetVersionId) {
      return null;
    }
    const base = versionsById.get(baseVersionId);
    const target = versionsById.get(targetVersionId);
    if (!base || !target) {
      return null;
    }
    return {
      coverageDelta: coveragePercent(target) - coveragePercent(base),
      rejectionDelta: (target.rejection_rate || 0) - (base.rejection_rate || 0),
      sourceQualityDelta:
        (target.source_quality_score ?? target.quality_score ?? 0) -
        (base.source_quality_score ?? base.quality_score ?? 0),
    };
  }, [baseVersionId, targetVersionId, versionsById]);

  const activateMutation = useMutation({
    mutationFn: (versionId: number) =>
      request(`/api/v1/kpi/warehouse/dataset-versions/${versionId}/activate?refresh_warehouse=true`, {
        method: 'POST',
      }),
    onSuccess: async () => {
      setError(null);
      await Promise.all([
        queryClient.invalidateQueries({ queryKey: ['dataset-versions'] }),
        queryClient.invalidateQueries({ queryKey: ['dashboard'] }),
      ]);
    },
    onError: (mutationError) => {
      setError(isApiError(mutationError) ? mutationError.message : 'Dataset activation failed.');
    },
  });

  const deleteMutation = useMutation({
    mutationFn: (versionId: number) =>
      request<DatasetVersionMutationResponse>(`/api/v1/kpi/warehouse/dataset-versions/${versionId}`, {
        method: 'DELETE',
      }),
    onMutate: (versionId) => {
      setPendingDeleteVersionId(versionId);
      setError(null);
      setNotice(null);
    },
    onSuccess: async (response) => {
      const deletedVersionId = response.deleted_version_id;
      setError(null);
      setNotice(response.message || 'Dataset version deleted.');
      if (deletedVersionId) {
        clearDeletedVersionState([deletedVersionId]);
      }
      await queryClient.invalidateQueries({ queryKey: ['dataset-versions'] });
    },
    onError: (mutationError) => {
      setNotice(null);
      setError(isApiError(mutationError) ? mutationError.message : 'Failed to delete dataset version.');
    },
    onSettled: () => {
      setPendingDeleteVersionId(null);
    },
  });

  const clearArchivedMutation = useMutation({
    mutationFn: () =>
      request<DatasetVersionMutationResponse>('/api/v1/kpi/warehouse/dataset-versions/archived', {
        method: 'DELETE',
      }),
    onMutate: () => {
      setError(null);
      setNotice(null);
    },
    onSuccess: async (response) => {
      const deletedVersionIds = response.deleted_version_ids ?? [];
      setError(null);
      setNotice(
        response.skipped_count
          ? `${response.message || 'Archived dataset versions cleared.'} ${response.skipped_count} version(s) were kept because live sales rows still reference them.`
          : (response.message || 'Archived dataset versions cleared.'),
      );
      clearDeletedVersionState(deletedVersionIds);
      await queryClient.invalidateQueries({ queryKey: ['dataset-versions'] });
    },
    onError: (mutationError) => {
      setNotice(null);
      setError(isApiError(mutationError) ? mutationError.message : 'Failed to clear archived dataset versions.');
    },
  });

  const compareMutation = useMutation({
    mutationFn: async () => {
      if (!baseVersionId || !targetVersionId) {
        throw new Error('Select base and target versions first.');
      }
      return request<CompareResponse>(
        `/api/v1/kpi/warehouse/compare-versions?base_version_id=${baseVersionId}&target_version_id=${targetVersionId}`,
        { method: 'POST' },
      );
    },
    onSuccess: (response) => {
      setError(null);
      setCompareRows(response.comparison?.comparison ?? []);
    },
    onError: (mutationError) => {
      setError(isApiError(mutationError) ? mutationError.message : 'Version comparison failed.');
    },
  });

  const qualityMutation = useMutation({
    mutationFn: (versionId: number) =>
      request<QualityReportResponse>(`/api/v1/kpi/warehouse/dataset-versions/${versionId}/quality-report`),
    onSuccess: (response) => {
      setError(null);
      setQualityReport(response);
    },
    onError: (mutationError) => {
      setError(isApiError(mutationError) ? mutationError.message : 'Failed to load quality report.');
    },
  });

  if (versionsQuery.isLoading) {
    return <StateBlock title="Loading dataset versions" description="Fetching dataset version ledger." />;
  }

  if (versionsQuery.isError) {
    return <StateBlock title="Failed to load dataset versions" description="Backend request failed." tone="danger" />;
  }

  const rejectionCategories = ((qualityReport?.quality_report?.rejection_summary as Record<string, unknown> | undefined)?.categories ??
    []) as RejectionCategory[];
  const rejectionSamples = ((qualityReport?.quality_report?.rejection_summary as Record<string, unknown> | undefined)?.sampled_rows ??
    []) as RejectionSample[];

  const downloadRejectionReport = async (versionId: number) => {
    setDownloadingVersionId(versionId);
    setError(null);
    try {
      const token = getAccessToken();
      if (!token) {
        throw new Error('Session expired. Please login again.');
      }
      const baseUrl = getApiBaseUrl();
      const response = await fetch(`${baseUrl}/api/v1/kpi/warehouse/dataset-versions/${versionId}/rejection-report`, {
        method: 'GET',
        headers: {
          Authorization: `Bearer ${token}`,
        },
      });
      if (!response.ok) {
        const responseText = await response.text();
        throw new Error(responseText || `Rejection report download failed (${response.status}).`);
      }
      const blob = await response.blob();
      downloadBlob(blob, `dataset-version-${versionId}-rejection-report.csv`);
    } catch (downloadError) {
      setError(downloadError instanceof Error ? downloadError.message : 'Failed to download rejection report.');
    } finally {
      setDownloadingVersionId(null);
    }
  };

  return (
    <div className="space-y-6">
      {error && <StateBlock title="Request failed" description={error} tone="danger" />}
      {notice && <StateBlock title="Update complete" description={notice} tone="success" />}

      <Panel
        title="Dataset Version Manager"
        subtitle="Version history, modeling coverage, and rejection diagnostics"
        density="compact"
        action={
          <button
            type="button"
            onClick={() => {
              setError(null);
              setNotice(null);
              if (archivedItems.length === 0) {
                return;
              }
              if (!window.confirm(`Delete ${archivedItems.length} archived dataset version(s)? This cannot be undone.`)) {
                return;
              }
              clearArchivedMutation.mutate();
            }}
            disabled={archivedItems.length === 0 || clearArchivedMutation.isPending || deleteMutation.isPending}
            className="inline-flex items-center gap-2 rounded-lg border border-rose-500/40 bg-rose-500/10 px-4 py-2 text-sm font-semibold text-rose-100 disabled:opacity-60"
          >
            {clearArchivedMutation.isPending ? <Loader2 size={14} className="animate-spin" /> : <Trash2 size={14} />}
            Clear Archived
          </button>
        }
      >
        {items.length === 0 ? (
          <StateBlock title="No dataset versions" description="Upload data first to create version history." />
        ) : (
          <div className="overflow-x-auto rounded-xl border border-slate-700">
            <table className="min-w-full divide-y divide-slate-700 text-sm">
              <thead className="bg-slate-950/70 text-xs uppercase tracking-wide text-slate-400">
                <tr>
                  <th className="px-3 py-2 text-left font-medium">Version</th>
                  <th className="px-3 py-2 text-left font-medium">Source</th>
                  <th className="px-3 py-2 text-left font-medium">Modeling Coverage</th>
                  <th className="px-3 py-2 text-left font-medium">Rejected</th>
                  <th className="px-3 py-2 text-left font-medium">Trust</th>
                  <th className="px-3 py-2 text-left font-medium">State</th>
                  <th className="px-3 py-2 text-left font-medium">Actions</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-slate-800 bg-slate-900/50 text-slate-200">
                {items.map((item) => (
                  <tr key={item.id}>
                    <td className="whitespace-nowrap px-3 py-3 align-top">
                      <div className="space-y-1">
                        <p className="font-semibold text-slate-100">{item.version_label || `v-${item.id}`}</p>
                        <p className="text-xs text-slate-400">{item.created_at ? new Date(item.created_at).toLocaleString() : 'No timestamp'}</p>
                      </div>
                    </td>
                    <td className="px-3 py-3 align-top">
                      <div className="space-y-1">
                        <p className="font-medium text-slate-100">{item.source_name || '-'}</p>
                        <p className="text-xs text-slate-400">
                          {humanize(item.source_format)}
                          {item.dataset_mode ? ` - ${humanize(item.dataset_mode)}` : ''}
                        </p>
                      </div>
                    </td>
                    <td className="px-3 py-3 align-top">
                      <div className="min-w-[220px] space-y-2">
                        <div className="flex items-end justify-between gap-3">
                          <p className="text-sm font-semibold text-slate-100">
                            {formatNumber(item.rows_modeled ?? item.rows_inserted ?? 0)} / {formatNumber(item.rows_received || 0)}
                          </p>
                          <p className="text-xs text-slate-400">{formatPercent(coveragePercent(item), 1)} coverage</p>
                        </div>
                        <div className="h-2 overflow-hidden rounded-full bg-slate-800">
                          <div
                            className="h-full rounded-full bg-teal-500"
                            style={{ width: `${Math.max(0, Math.min(100, coveragePercent(item)))}%` }}
                          />
                        </div>
                        <div className="grid grid-cols-3 gap-2 text-xs text-slate-400">
                          <span>Parsed {formatNumber(item.rows_parsed || 0)}</span>
                          <span>Canonical {formatNumber(item.rows_canonical || 0)}</span>
                          <span>Modeled {formatNumber(item.rows_modeled ?? item.rows_inserted ?? 0)}</span>
                        </div>
                      </div>
                    </td>
                    <td className="px-3 py-3 align-top">
                      <div className="min-w-[150px] space-y-1">
                        <p className="font-semibold text-slate-100">{formatNumber(item.rows_rejected ?? item.rows_skipped ?? 0)}</p>
                        <p className="text-xs text-slate-400">{formatPercent(item.rejection_rate || 0, 2)} rejection rate</p>
                        <p className="text-xs text-slate-500">Top: {humanize(item.top_rejection_reason)}</p>
                      </div>
                    </td>
                    <td className="px-3 py-3 align-top">
                      <div className="min-w-[220px] space-y-2">
                        <span className={`inline-flex rounded-full border px-2 py-1 text-xs ${trustBadgeClass(item.trust_status)}`}>
                          {humanize(item.trust_status)}
                        </span>
                        <p className="text-xs leading-5 text-slate-400">{trustSummary(item)}</p>
                      </div>
                    </td>
                    <td className="whitespace-nowrap px-3 py-3 align-top">
                      {item.active ? (
                        <span className="rounded-full border border-emerald-500/50 bg-emerald-500/10 px-2 py-1 text-xs text-emerald-300">
                          Active
                        </span>
                      ) : (
                        <span className="rounded-full border border-slate-600 px-2 py-1 text-xs text-slate-300">
                          Archived
                        </span>
                      )}
                    </td>
                    <td className="px-3 py-3 align-top">
                      <div className="flex flex-wrap gap-2">
                        <button
                          type="button"
                          onClick={() => setBaseVersionId(item.id)}
                          className={`rounded-md border px-2 py-1 text-xs ${
                            baseVersionId === item.id ? 'border-teal-400 text-teal-200' : 'border-slate-600 text-slate-300'
                          }`}
                        >
                          Base
                        </button>
                        <button
                          type="button"
                          onClick={() => setTargetVersionId(item.id)}
                          className={`rounded-md border px-2 py-1 text-xs ${
                            targetVersionId === item.id ? 'border-teal-400 text-teal-200' : 'border-slate-600 text-slate-300'
                          }`}
                        >
                          Target
                        </button>
                        <button
                          type="button"
                          onClick={() => {
                            setQualityReportVersionId(item.id);
                            qualityMutation.mutate(item.id);
                          }}
                          className="rounded-md border border-slate-600 px-2 py-1 text-xs text-slate-300"
                        >
                          Quality
                        </button>
                        <button
                          type="button"
                          onClick={() => downloadRejectionReport(item.id)}
                          disabled={downloadingVersionId === item.id}
                          className="rounded-md border border-slate-600 px-2 py-1 text-xs text-slate-300 disabled:opacity-70"
                        >
                          {downloadingVersionId === item.id ? 'Downloading...' : 'Rejected Row Report'}
                        </button>
                        <button
                          type="button"
                          onClick={() => activateMutation.mutate(item.id)}
                          disabled={activateMutation.isPending || deleteMutation.isPending || clearArchivedMutation.isPending}
                          className="inline-flex items-center gap-1 rounded-md border border-slate-600 px-2 py-1 text-xs text-slate-200 disabled:opacity-70"
                        >
                          {activateMutation.isPending ? <Loader2 size={12} className="animate-spin" /> : <RefreshCw size={12} />}
                          Activate
                        </button>
                        {!item.active && (
                          <button
                            type="button"
                            onClick={() => {
                              setError(null);
                              setNotice(null);
                              const label = item.version_label || `v-${item.id}`;
                              if (!window.confirm(`Delete archived dataset version ${label}? This cannot be undone.`)) {
                                return;
                              }
                              deleteMutation.mutate(item.id);
                            }}
                            disabled={deleteMutation.isPending || clearArchivedMutation.isPending}
                            className="inline-flex items-center gap-1 rounded-md border border-rose-500/40 px-2 py-1 text-xs text-rose-200 disabled:opacity-60"
                          >
                            {deleteMutation.isPending && pendingDeleteVersionId === item.id ? (
                              <Loader2 size={12} className="animate-spin" />
                            ) : (
                              <Trash2 size={12} />
                            )}
                            Delete
                          </button>
                        )}
                      </div>
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}

        <div className="mt-4">
          <button
            type="button"
            onClick={() => compareMutation.mutate()}
            disabled={!baseVersionId || !targetVersionId || compareMutation.isPending}
            className="inline-flex items-center gap-2 rounded-lg bg-teal-600 px-4 py-2 text-sm font-semibold text-white disabled:opacity-70"
          >
            {compareMutation.isPending && <Loader2 size={14} className="animate-spin" />}
            Compare Selected Versions
          </button>
        </div>
      </Panel>

      {compareRows && compareRows.length > 0 && (
        <Panel title="Version Comparison" subtitle="Coverage, trust, and metric deltas across selected versions" density="compact">
          {comparisonSummary && (
            <div className="mb-4 grid gap-3 md:grid-cols-3">
              <article className="rounded-xl border border-slate-700 bg-slate-950/50 p-4">
                <p className="text-xs uppercase tracking-wide text-slate-400">Modeling Coverage Change</p>
                <p className={`mt-2 text-xl font-semibold ${comparisonSummary.coverageDelta >= 0 ? 'text-emerald-200' : 'text-rose-200'}`}>
                  {comparisonSummary.coverageDelta >= 0 ? '+' : ''}
                  {formatPercent(comparisonSummary.coverageDelta, 1)}
                </p>
              </article>
              <article className="rounded-xl border border-slate-700 bg-slate-950/50 p-4">
                <p className="text-xs uppercase tracking-wide text-slate-400">Rejection Rate Change</p>
                <p className={`mt-2 text-xl font-semibold ${comparisonSummary.rejectionDelta <= 0 ? 'text-emerald-200' : 'text-amber-200'}`}>
                  {comparisonSummary.rejectionDelta >= 0 ? '+' : ''}
                  {formatPercent(comparisonSummary.rejectionDelta, 1)}
                </p>
              </article>
              <article className="rounded-xl border border-slate-700 bg-slate-950/50 p-4">
                <p className="text-xs uppercase tracking-wide text-slate-400">Source Quality Change</p>
                <p className={`mt-2 text-xl font-semibold ${comparisonSummary.sourceQualityDelta >= 0 ? 'text-emerald-200' : 'text-rose-200'}`}>
                  {comparisonSummary.sourceQualityDelta >= 0 ? '+' : ''}
                  {formatPercent(comparisonSummary.sourceQualityDelta, 1)}
                </p>
              </article>
            </div>
          )}
          <div className="overflow-x-auto rounded-xl border border-slate-700">
            <table className="min-w-full divide-y divide-slate-700 text-sm">
              <thead className="bg-slate-950/70 text-xs uppercase tracking-wide text-slate-400">
                <tr>
                  <th className="px-3 py-2 text-left font-medium">Metric</th>
                  <th className="px-3 py-2 text-left font-medium">Base</th>
                  <th className="px-3 py-2 text-left font-medium">Target</th>
                  <th className="px-3 py-2 text-left font-medium">Delta</th>
                  <th className="px-3 py-2 text-left font-medium">Delta %</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-slate-800 bg-slate-900/50 text-slate-200">
                {compareRows.map((row, index) => (
                  <tr key={`${row.metric || 'metric'}-${index}`}>
                    <td className="px-3 py-2">{metricLabel(row.metric)}</td>
                    <td className="whitespace-nowrap px-3 py-2">{formatNumber(row.previous_value || 0)}</td>
                    <td className="whitespace-nowrap px-3 py-2">{formatNumber(row.current_value || 0)}</td>
                    <td className="whitespace-nowrap px-3 py-2">{formatNumber(row.delta || 0)}</td>
                    <td className="whitespace-nowrap px-3 py-2">
                      {row.delta_percent === null || row.delta_percent === undefined ? 'N/A' : formatPercent(row.delta_percent, 2)}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </Panel>
      )}

      {qualityReport && (
        <Panel title="Quality Report" subtitle="Selected dataset version diagnostics" density="compact">
          <div className="mb-4 rounded-xl border border-slate-700 bg-slate-950/50 p-4">
            <div className="flex flex-col gap-3 lg:flex-row lg:items-center lg:justify-between">
              <div>
                <p className="text-sm font-semibold text-slate-100">{humanize(qualityReport.trust_status)} dataset trust</p>
                <p className="mt-1 text-sm text-slate-400">
                  {trustSummary({
                    trust_status: qualityReport.trust_status,
                    rejection_rate: qualityReport.rejection_rate,
                    decision_ready: qualityReport.decision_ready,
                    top_rejection_reason: qualityReport.top_rejection_reason,
                  })}
                </p>
              </div>
              <div className="min-w-[220px]">
                <div className="flex items-end justify-between gap-2 text-xs text-slate-400">
                  <span>Modeled coverage</span>
                  <span>{formatPercent(qualityReport.modeling_coverage_score || 0, 1)}</span>
                </div>
                <div className="mt-2 h-2 overflow-hidden rounded-full bg-slate-800">
                  <div
                    className={`h-full rounded-full ${
                      (qualityReport.trust_status || '').toLowerCase() === 'critical'
                        ? 'bg-rose-500'
                        : (qualityReport.trust_status || '').toLowerCase() === 'warning'
                          ? 'bg-amber-500'
                          : 'bg-emerald-500'
                    }`}
                    style={{ width: `${Math.max(0, Math.min(100, qualityReport.modeling_coverage_score || 0))}%` }}
                  />
                </div>
              </div>
            </div>
          </div>

          <div className="grid gap-3 sm:grid-cols-2 xl:grid-cols-5">
            <article className="rounded-xl border border-slate-700 bg-slate-950/60 p-3">
              <p className="text-xs uppercase tracking-wide text-slate-400">Source Quality</p>
              <p className="mt-2 text-xl font-semibold text-slate-100">
                {formatPercent(qualityReport.source_quality_score ?? qualityReport.quality_score ?? 0, 2)}
              </p>
            </article>
            <article className="rounded-xl border border-slate-700 bg-slate-950/60 p-3">
              <p className="text-xs uppercase tracking-wide text-slate-400">Modeling Coverage</p>
              <p className="mt-2 text-xl font-semibold text-slate-100">
                {formatPercent(qualityReport.modeling_coverage_score || 0, 2)}
              </p>
            </article>
            <article className="rounded-xl border border-slate-700 bg-slate-950/60 p-3">
              <p className="text-xs uppercase tracking-wide text-slate-400">Trust Status</p>
              <div className="mt-2">
                <span className={`rounded-full border px-2 py-1 text-xs ${trustBadgeClass(qualityReport.trust_status)}`}>
                  {humanize(qualityReport.trust_status)}
                </span>
              </div>
            </article>
            <article className="rounded-xl border border-slate-700 bg-slate-950/60 p-3">
              <p className="text-xs uppercase tracking-wide text-slate-400">Rows Rejected</p>
              <p className="mt-2 text-xl font-semibold text-slate-100">{formatNumber(qualityReport.rows_rejected || 0)}</p>
              <p className="mt-1 text-xs text-slate-400">{formatPercent(qualityReport.rejection_rate || 0, 2)} rejection rate</p>
            </article>
            <article className="rounded-xl border border-slate-700 bg-slate-950/60 p-3">
              <p className="text-xs uppercase tracking-wide text-slate-400">Decision Ready</p>
              <p className="mt-2 text-xl font-semibold text-slate-100">{qualityReport.decision_ready ? 'Yes' : 'No'}</p>
              <p className="mt-1 text-xs text-slate-400">Top reason: {humanize(qualityReport.top_rejection_reason)}</p>
            </article>
          </div>

          <div className="mt-4 grid gap-3 md:grid-cols-5">
            <article className="rounded-xl border border-slate-700 bg-slate-950/40 p-3">
              <p className="text-xs uppercase tracking-wide text-slate-400">Received</p>
              <p className="mt-2 text-lg font-semibold text-slate-100">{formatNumber(qualityReport.rows_received || 0)}</p>
            </article>
            <article className="rounded-xl border border-slate-700 bg-slate-950/40 p-3">
              <p className="text-xs uppercase tracking-wide text-slate-400">Parsed</p>
              <p className="mt-2 text-lg font-semibold text-slate-100">{formatNumber(qualityReport.rows_parsed || 0)}</p>
            </article>
            <article className="rounded-xl border border-slate-700 bg-slate-950/40 p-3">
              <p className="text-xs uppercase tracking-wide text-slate-400">Canonical</p>
              <p className="mt-2 text-lg font-semibold text-slate-100">{formatNumber(qualityReport.rows_canonical || 0)}</p>
            </article>
            <article className="rounded-xl border border-slate-700 bg-slate-950/40 p-3">
              <p className="text-xs uppercase tracking-wide text-slate-400">Modeled</p>
              <p className="mt-2 text-lg font-semibold text-slate-100">{formatNumber(qualityReport.rows_modeled || 0)}</p>
            </article>
            <article className="rounded-xl border border-slate-700 bg-slate-950/40 p-3">
              <p className="text-xs uppercase tracking-wide text-slate-400">Rejected</p>
              <p className="mt-2 text-lg font-semibold text-slate-100">{formatNumber(qualityReport.rows_rejected || 0)}</p>
            </article>
          </div>

          {rejectionCategories.length > 0 && (
            <div className="mt-4 rounded-xl border border-slate-700 bg-slate-950/40 p-4">
              <div className="flex items-center justify-between gap-3">
                <div>
                  <p className="text-sm font-semibold text-slate-100">Top rejection categories</p>
                  <p className="text-xs text-slate-400">Grouped by pipeline stage and primary rejection reason.</p>
                </div>
                {qualityReport.rejection_report_download_url && (
                  <button
                    type="button"
                    onClick={() => qualityReportVersionId && downloadRejectionReport(qualityReportVersionId)}
                    disabled={!qualityReportVersionId || downloadingVersionId === qualityReportVersionId}
                    className="rounded-md border border-slate-600 px-3 py-1.5 text-xs text-slate-200 disabled:opacity-70"
                  >
                    Download Sampled Rejected Row Report
                  </button>
                )}
              </div>
              <div className="mt-3 grid gap-2 xl:grid-cols-2">
                {rejectionCategories.slice(0, 8).map((item, index) => (
                  <div
                    key={`${item.stage || 'stage'}-${item.reason || 'reason'}-${index}`}
                    className="rounded-lg border border-slate-700 bg-slate-950/60 px-3 py-3 text-sm"
                  >
                    <div className="flex items-start justify-between gap-3">
                      <div>
                        <p className="font-medium text-slate-100">{humanize(item.reason)}</p>
                        <p className="text-xs text-slate-400">Stage: {humanize(item.stage)}</p>
                      </div>
                      <div className="text-sm font-semibold text-slate-200">{formatNumber(item.count || 0)}</div>
                    </div>
                  </div>
                ))}
              </div>
            </div>
          )}

          {rejectionSamples.length > 0 && (
            <div className="mt-4 rounded-xl border border-slate-700 bg-slate-950/40 p-4">
              <p className="text-sm font-semibold text-slate-100">Sampled rejected rows</p>
              <p className="text-xs text-slate-400">A capped sample is shown for diagnosis. It is not guaranteed to include every rejected row.</p>
              <div className="mt-3 overflow-x-auto rounded-xl border border-slate-700">
                <table className="min-w-full divide-y divide-slate-700 text-sm">
                  <thead className="bg-slate-950/70 text-xs uppercase tracking-wide text-slate-400">
                    <tr>
                      <th className="px-3 py-2 text-left font-medium">Row Ref</th>
                      <th className="px-3 py-2 text-left font-medium">Stage</th>
                      <th className="px-3 py-2 text-left font-medium">Reason</th>
                      <th className="px-3 py-2 text-left font-medium">Message</th>
                      <th className="px-3 py-2 text-left font-medium">Sample Values</th>
                    </tr>
                  </thead>
                  <tbody className="divide-y divide-slate-800 bg-slate-900/50 text-slate-200">
                    {rejectionSamples.slice(0, 10).map((item, index) => (
                      <tr key={`${item.rejection_reason || 'sample'}-${index}`}>
                        <td className="whitespace-nowrap px-3 py-3 align-top">{item.source_row_ref ?? '-'}</td>
                        <td className="whitespace-nowrap px-3 py-3 align-top">{humanize(item.rejection_stage)}</td>
                        <td className="whitespace-nowrap px-3 py-3 align-top">{humanize(item.rejection_reason)}</td>
                        <td className="px-3 py-3 align-top text-sm text-slate-100">{item.message || 'Rejected during ingestion.'}</td>
                        <td className="px-3 py-3 align-top text-xs leading-5 text-slate-400">{summarizeRawValues(item.raw_values)}</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            </div>
          )}

          <div className="mt-4 space-y-2">
            <div>
              <p className="text-sm font-semibold text-slate-100">Validation and quality issues</p>
              <p className="text-xs text-slate-400">
                These issues are distinct from ingestion-stage rejections and help explain raw dataset cleanliness risk.
              </p>
            </div>
            {(qualityReport.issues || []).slice(0, 12).map((issue, index) => (
              <article key={`${issue.issue_type || 'issue'}-${index}`} className="rounded-lg border border-slate-700 bg-slate-950/60 p-3">
                <p className="text-xs uppercase tracking-wide text-slate-400">{issue.severity || 'warning'}</p>
                <p className="mt-1 text-sm text-slate-100">{issue.message || issue.issue_type}</p>
                {typeof issue.affected_rows === 'number' && (
                  <p className="mt-1 text-xs text-slate-400">Affected rows: {formatNumber(issue.affected_rows)}</p>
                )}
              </article>
            ))}
          </div>
        </Panel>
      )}
    </div>
  );
}


