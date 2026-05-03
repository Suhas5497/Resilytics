import { useMemo, useState } from 'react';
import { CheckCircle2, Loader2, PlugZap, ShieldCheck } from 'lucide-react';
import { useSearchParams } from 'react-router-dom';

import { useAuth } from '../../auth/AuthContext';
import { Panel } from '../../components/common/Panel';
import { StateBlock } from '../../components/common/StateBlock';
import { UploadWorkflowWizard } from '../../features/onboarding/UploadWorkflowWizard';
import {
  useConnectorCatalog,
  useDataFreshness,
  useWorkspaceStatus,
} from '../../features/onboarding/hooks';
import { formatNumber, formatPercent } from '../../lib/format';
import { isApiError, request } from '../../lib/api';

interface ComparisonMetricRow {
  metric?: string;
  previous_value?: number;
  current_value?: number;
  delta?: number;
  delta_percent?: number | null;
}

interface ComparisonResultPayload {
  baseline_generated_at?: string | null;
  current_generated_at?: string | null;
  metrics_compared?: number;
  comparison?: ComparisonMetricRow[];
}

interface BaselineCompareResponse {
  message?: string;
  comparison?: ComparisonResultPayload | null;
}

function prettyConnectorLabel(value?: string | null): string {
  if (!value) {
    return 'Connector';
  }
  return value.replace(/_/g, ' ').replace(/\b\w/g, (char) => char.toUpperCase());
}

function shortDateTime(value?: string | null): string {
  if (!value) {
    return 'Not available';
  }
  const parsed = new Date(value);
  return Number.isNaN(parsed.valueOf()) ? value : parsed.toLocaleString();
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

function metricLabel(metric?: string): string {
  if (!metric) {
    return '-';
  }
  return metric.replace(/_/g, ' ').replace(/\b\w/g, (char) => char.toUpperCase());
}

export function DataUploadPage() {
  const [searchParams] = useSearchParams();
  const { user } = useAuth();
  const connectorCatalogQuery = useConnectorCatalog();
  const workspaceStatusQuery = useWorkspaceStatus();
  const dataFreshnessQuery = useDataFreshness();

  const [baselineFile, setBaselineFile] = useState<File | null>(null);
  const [comparingBaseline, setComparingBaseline] = useState(false);
  const [baselineComparison, setBaselineComparison] = useState<ComparisonResultPayload | null>(null);
  const [error, setError] = useState<string | null>(null);

  const connectorMode = searchParams.get('mode') === 'connector';
  const selectedConnector = searchParams.get('connector');
  const workspaceStatus = workspaceStatusQuery.data;
  const isAdmin = useMemo(() => {
    const role = String(user?.role || '').toLowerCase();
    return role === 'admin' || role === 'owner';
  }, [user?.role]);

  const selectedConnectorTemplate = selectedConnector
    ? connectorCatalogQuery.data?.templates?.[selectedConnector]
    : null;
  const selectedConnectorItem = connectorCatalogQuery.data?.connectors?.find(
    (item) => item.key === selectedConnector,
  );
  const connectorMappingPreview = Object.keys(selectedConnectorTemplate?.mapping || {}).slice(0, 6);

  const activeDataset =
    dataFreshnessQuery.data?.active_dataset || {
      version_label: workspaceStatus?.active_dataset_version_label,
      trust_status: workspaceStatus?.active_dataset_trust_status,
      decision_ready: workspaceStatus?.active_dataset_decision_ready,
    };
  const dataStateReason =
    dataFreshnessQuery.data?.freshness?.data_state_reason ||
    workspaceStatus?.data_state_reason ||
    'No dataset is active yet.';
  const trustStatus = (activeDataset?.trust_status || 'unknown').replace(/_/g, ' ');
  const hasActiveDataset = Boolean(activeDataset?.version_label);
  const baselineComparisonRows = baselineComparison?.comparison ?? [];

  const handleBaselineCompare = async () => {
    if (!baselineFile || comparingBaseline) {
      return;
    }
    if (!baselineFile.name.toLowerCase().endsWith('.json')) {
      setError('Baseline comparison requires a .json comparison package file.');
      return;
    }

    setComparingBaseline(true);
    setError(null);
    try {
      const formData = new FormData();
      formData.append('baseline_file', baselineFile);

      const response = await request<BaselineCompareResponse>(
        '/api/v1/kpi/warehouse/compare-current-with-baseline',
        {
          method: 'POST',
          data: formData,
          timeout: 30_000,
        },
      );
      setBaselineComparison(response.comparison ?? null);
    } catch (compareError) {
      setError(isApiError(compareError) ? compareError.message : 'Baseline comparison failed.');
    } finally {
      setComparingBaseline(false);
    }
  };

  return (
    <div className="space-y-6">
      {connectorMode && selectedConnector ? (
        <Panel
          title={`${prettyConnectorLabel(selectedConnectorItem?.label || selectedConnector)} Connector Workspace`}
          subtitle="This connector needs a deeper setup review before it becomes part of the recurring Decision OS refresh path."
          action={
            <span className="inline-flex items-center gap-1 rounded-full border border-teal-400/30 bg-teal-500/10 px-3 py-1 text-xs font-semibold text-teal-200">
              <PlugZap size={12} />
              Connector path
            </span>
          }
        >
          <div className="grid gap-4 lg:grid-cols-[1.05fr_0.95fr]">
            <div className="space-y-3 rounded-xl border border-slate-700 bg-slate-950/50 p-4 text-sm text-slate-300">
              <p>
                Use this workspace when the connector needs credentials, custom SQL, or non-standard setup beyond the
                guided onboarding flow.
              </p>
              <div className="grid gap-3 md:grid-cols-3">
                <div className="rounded-xl border border-slate-700 bg-slate-950/50 p-3">
                  <p className="text-xs uppercase tracking-wide text-slate-400">Connector</p>
                  <p className="mt-2 text-sm font-semibold text-slate-100">
                    {prettyConnectorLabel(selectedConnectorItem?.label || selectedConnector)}
                  </p>
                </div>
                <div className="rounded-xl border border-slate-700 bg-slate-950/50 p-3">
                  <p className="text-xs uppercase tracking-wide text-slate-400">Source object</p>
                  <p className="mt-2 text-sm font-semibold text-slate-100">
                    {selectedConnectorTemplate?.source_object || 'Configured during setup'}
                  </p>
                </div>
                <div className="rounded-xl border border-slate-700 bg-slate-950/50 p-3">
                  <p className="text-xs uppercase tracking-wide text-slate-400">Sync mode</p>
                  <p className="mt-2 text-sm font-semibold text-slate-100">Recurring refresh</p>
                </div>
              </div>
            </div>

            <div className="space-y-3 rounded-xl border border-slate-700 bg-slate-950/50 p-4">
              <p className="text-xs uppercase tracking-wide text-slate-400">Expected mapping profile</p>
              <div className="flex flex-wrap gap-2">
                {connectorMappingPreview.length ? (
                  connectorMappingPreview.map((field) => (
                    <span
                      key={field}
                      className="rounded-full border border-slate-700 bg-slate-950/70 px-3 py-1 text-xs text-slate-300"
                    >
                      {field.replace(/_/g, ' ')}
                    </span>
                  ))
                ) : (
                  <span className="text-sm text-slate-400">
                    Mapping profile is defined during connector configuration.
                  </span>
                )}
              </div>
              <div className="rounded-xl border border-slate-700 bg-slate-950/60 p-3 text-sm text-slate-300">
                Next step: complete connector setup, verify source access, then run the first sync. The guided dataset
                replacement flow below remains available if you need to bootstrap with CSV or Excel first.
              </div>
            </div>
          </div>
        </Panel>
      ) : null}

      <Panel
        title="Current Live Workspace"
        subtitle="Know exactly what is active before replacing the dataset that powers Business Health, Risk Drivers, simulations, and reports."
      >
        {dataFreshnessQuery.isLoading ? (
          <StateBlock title="Loading workspace state" description="Collecting freshness and trust signals." />
        ) : dataFreshnessQuery.isError ? (
          <StateBlock
            title="Workspace state unavailable"
            description="The live-data health summary could not be loaded."
            tone="danger"
          />
        ) : (
          <div className="space-y-4">
            <div className="grid gap-3 md:grid-cols-2 xl:grid-cols-4">
              <article className="rounded-2xl border border-slate-800 bg-slate-950/60 p-4">
                <p className="text-xs uppercase tracking-[0.16em] text-slate-500">Workspace state</p>
                <p className="mt-2 text-lg font-semibold text-slate-100">
                  {dataFreshnessQuery.data?.freshness?.data_state?.replace(/_/g, ' ') || 'Unknown'}
                </p>
                <p className="mt-2 text-sm leading-6 text-slate-400">{dataStateReason}</p>
              </article>
              <article className="rounded-2xl border border-slate-800 bg-slate-950/60 p-4">
                <p className="text-xs uppercase tracking-[0.16em] text-slate-500">Active dataset</p>
                <p className="mt-2 text-lg font-semibold text-slate-100">
                  {activeDataset?.version_label || 'No active dataset'}
                </p>
                <p className="mt-2 text-sm leading-6 text-slate-400">
                  Trust {trustStatus} | Decision ready {activeDataset?.decision_ready ? 'Yes' : 'No'}
                </p>
              </article>
              <article className="rounded-2xl border border-slate-800 bg-slate-950/60 p-4">
                <p className="text-xs uppercase tracking-[0.16em] text-slate-500">Connectors</p>
                <p className="mt-2 text-lg font-semibold text-slate-100">
                  {formatNumber(dataFreshnessQuery.data?.connectors?.total || 0)}
                </p>
                <p className="mt-2 text-sm leading-6 text-slate-400">
                  Healthy {formatNumber(dataFreshnessQuery.data?.connectors?.healthy || 0)} | Degraded{' '}
                  {formatNumber(dataFreshnessQuery.data?.connectors?.degraded || 0)} | Failed{' '}
                  {formatNumber(dataFreshnessQuery.data?.connectors?.failed || 0)}
                </p>
              </article>
              <article className="rounded-2xl border border-slate-800 bg-slate-950/60 p-4">
                <p className="text-xs uppercase tracking-[0.16em] text-slate-500">Governance</p>
                <p className="mt-2 text-lg font-semibold text-slate-100">
                  {formatNumber(dataFreshnessQuery.data?.governance?.pending_approvals || 0)} approvals
                </p>
                <p className="mt-2 text-sm leading-6 text-slate-400">
                  {formatNumber(dataFreshnessQuery.data?.governance?.open_alerts || 0)} open alerts
                </p>
              </article>
            </div>

            {(dataFreshnessQuery.data?.connectors?.items?.length || 0) > 0 ? (
              <div className="rounded-2xl border border-slate-800 bg-slate-950/55 p-4">
                <p className="text-xs uppercase tracking-[0.16em] text-slate-500">Recent connector health</p>
                <div className="mt-3 grid gap-3 lg:grid-cols-3">
                  {(dataFreshnessQuery.data?.connectors?.items || []).slice(0, 3).map((item) => (
                    <article
                      key={`${item.id || item.display_name}-${item.connector_type}`}
                      className="rounded-xl border border-slate-800 bg-slate-950/75 p-3"
                    >
                      <p className="text-sm font-semibold text-slate-100">
                        {item.display_name || prettyConnectorLabel(item.connector_type)}
                      </p>
                      <p className="mt-1 text-xs uppercase tracking-wide text-slate-500">
                        {item.health?.status || item.status || 'unknown'}
                      </p>
                      <p className="mt-2 text-sm text-slate-400">
                        Last success {shortDateTime(item.health?.last_success_at)}
                      </p>
                      <p className="mt-1 text-sm text-slate-500">
                        Rows 24h {formatNumber(item.health?.rows_processed_24h || 0)} | Lag{' '}
                        {formatNumber(item.health?.sync_lag_minutes || 0)}m
                      </p>
                      <p className="mt-1 text-sm text-slate-500">
                        Error rate {formatPercent(asNumber(item.health?.error_rate_24h, 0), 2)} | Recovery actions{' '}
                        {formatNumber(item.health?.recovery_action_count || 0)}
                      </p>
                      {item.health?.last_failure_reason || item.health?.last_error_message ? (
                        <div className="mt-3 rounded-lg border border-amber-500/20 bg-amber-500/10 p-2 text-xs text-amber-100">
                          <p className="font-semibold">
                            {item.health?.last_failure_reason || 'Connector attention required'}
                          </p>
                          {item.health?.last_error_message ? (
                            <p className="mt-1 text-amber-100/80">{item.health.last_error_message}</p>
                          ) : null}
                        </div>
                      ) : null}
                    </article>
                  ))}
                </div>
              </div>
            ) : null}
          </div>
        )}
      </Panel>

      <Panel
        title="Replace Dataset Safely"
        subtitle="The next step is guided, explicit, and reversible until validation passes."
        action={
          <span className="inline-flex items-center gap-1 rounded-full border border-teal-400/30 bg-teal-500/10 px-3 py-1 text-xs font-semibold text-teal-200">
            <ShieldCheck size={12} />
            Guided trust flow
          </span>
        }
      >
        <div className="grid gap-3 lg:grid-cols-3">
          <article className="rounded-2xl border border-slate-800 bg-slate-950/55 p-4">
            <p className="text-xs uppercase tracking-[0.16em] text-slate-500">What happens</p>
            <p className="mt-2 text-sm font-semibold text-slate-100">
              Upload, preview, confirm mappings, validate, then run analysis.
            </p>
            <p className="mt-2 text-sm leading-6 text-slate-400">
              Resilytics will not replace the active workspace until the schema and mapping review are complete.
            </p>
          </article>
          <article className="rounded-2xl border border-slate-800 bg-slate-950/55 p-4">
            <p className="text-xs uppercase tracking-[0.16em] text-slate-500">Why it matters</p>
            <p className="mt-2 text-sm font-semibold text-slate-100">
              Wrong mappings create false confidence and break trust downstream.
            </p>
            <p className="mt-2 text-sm leading-6 text-slate-400">
              The guided flow makes unmapped fields, confidence levels, and sample rows visible before any commit.
            </p>
          </article>
          <article className="rounded-2xl border border-slate-800 bg-slate-950/55 p-4">
            <p className="text-xs uppercase tracking-[0.16em] text-slate-500">What to do next</p>
            <p className="mt-2 text-sm font-semibold text-slate-100">
              Run the guided replacement flow below and only commit when trust looks right.
            </p>
            <p className="mt-2 text-sm leading-6 text-slate-400">
              {hasActiveDataset
                ? `${activeDataset?.version_label || 'The current dataset'} remains active until the new file passes validation.`
                : 'Your first production dataset will follow the same trust checks before the Decision OS opens.'}
            </p>
          </article>
        </div>
      </Panel>

      {workspaceStatusQuery.isLoading ? (
        <StateBlock
          title="Preparing guided replacement"
          description="Checking the current workspace before starting the trust-safe upload flow."
          tone="loading"
        />
      ) : workspaceStatusQuery.isError || !workspaceStatus ? (
        <StateBlock
          title="Guided replacement unavailable"
          description="The workspace status check failed. Reload the page or verify backend connectivity."
          tone="danger"
        />
      ) : (
        <UploadWorkflowWizard
          status={workspaceStatus}
          connectorCatalog={connectorCatalogQuery.data || null}
          isAdmin={isAdmin}
          replaceLiveMode
          allowSampleChoice={!workspaceStatus.has_data}
        />
      )}

      <Panel
        title="Baseline Comparison Utility"
        subtitle="Compare the current active workspace against a previously exported comparison package."
      >
        {!hasActiveDataset ? (
          <StateBlock
            title="No active dataset to compare"
            description="Complete a guided upload first, then compare the active workspace against a prior exported baseline."
          />
        ) : (
          <div className="space-y-4">
            <div className="rounded-2xl border border-slate-800 bg-slate-950/55 p-4">
              <div className="flex flex-wrap items-start justify-between gap-3">
                <div>
                  <p className="text-xs uppercase tracking-[0.16em] text-slate-500">Current comparison target</p>
                  <p className="mt-2 text-sm font-semibold text-slate-100">
                    {activeDataset?.version_label || 'Current active dataset'}
                  </p>
                  <p className="mt-2 text-sm leading-6 text-slate-400">
                    Compare a previously exported package to quantify what changed in the current live workspace.
                  </p>
                </div>
                <span className="inline-flex items-center gap-1 rounded-full border border-emerald-500/30 bg-emerald-500/10 px-3 py-1 text-xs font-semibold text-emerald-100">
                  <CheckCircle2 size={12} />
                  Ready to compare
                </span>
              </div>
            </div>

            <div className="grid gap-4 lg:grid-cols-[1fr_auto]">
              <label className="space-y-2">
                <span className="text-sm font-medium text-slate-200">Baseline comparison package</span>
                <input
                  type="file"
                  accept=".json,application/json"
                  onChange={(event) => setBaselineFile(event.target.files?.[0] ?? null)}
                  className="block w-full rounded-lg border border-slate-700 bg-slate-950/70 px-3 py-2 text-sm text-slate-200 file:mr-3 file:rounded-md file:border-0 file:bg-slate-700 file:px-3 file:py-1.5 file:text-sm file:font-semibold file:text-slate-100 hover:file:bg-slate-600"
                />
                {baselineFile ? (
                  <p className="text-xs text-slate-400">
                    Selected baseline: {baselineFile.name} ({formatNumber(baselineFile.size)} bytes)
                  </p>
                ) : (
                  <p className="text-xs text-slate-500">
                    Upload a JSON package exported from a prior dataset version.
                  </p>
                )}
              </label>

              <button
                type="button"
                onClick={handleBaselineCompare}
                disabled={!baselineFile || comparingBaseline}
                className="inline-flex h-fit items-center justify-center gap-2 rounded-lg border border-slate-600 px-4 py-2 text-sm font-semibold text-slate-100 transition hover:border-slate-400 disabled:cursor-not-allowed disabled:opacity-70"
              >
                {comparingBaseline ? <Loader2 size={16} className="animate-spin" /> : <CheckCircle2 size={16} />}
                {comparingBaseline ? 'Comparing...' : 'Compare baseline'}
              </button>
            </div>

            {error ? <StateBlock title="Comparison failed" description={error} tone="danger" /> : null}

            {baselineComparisonRows.length ? (
              <div className="overflow-x-auto rounded-2xl border border-slate-700">
                <table className="min-w-full divide-y divide-slate-700 text-sm">
                  <thead className="bg-slate-950/70 text-xs uppercase tracking-wide text-slate-400">
                    <tr>
                      <th className="px-3 py-2 text-left font-medium">Metric</th>
                      <th className="px-3 py-2 text-left font-medium">Baseline</th>
                      <th className="px-3 py-2 text-left font-medium">Current</th>
                      <th className="px-3 py-2 text-left font-medium">Delta</th>
                      <th className="px-3 py-2 text-left font-medium">Delta %</th>
                    </tr>
                  </thead>
                  <tbody className="divide-y divide-slate-800 bg-slate-900/50 text-slate-200">
                    {baselineComparisonRows.map((row, index) => (
                      <tr
                        key={`${row.metric || 'baseline-metric'}-${index}`}
                        className={index === 0 ? 'bg-teal-500/5' : undefined}
                      >
                        <td className="px-3 py-2">{metricLabel(row.metric)}</td>
                        <td className="whitespace-nowrap px-3 py-2">
                          {asNumber(row.previous_value, 0).toFixed(4)}
                        </td>
                        <td className="whitespace-nowrap px-3 py-2">
                          {asNumber(row.current_value, 0).toFixed(4)}
                        </td>
                        <td className="whitespace-nowrap px-3 py-2">{asNumber(row.delta, 0).toFixed(4)}</td>
                        <td className="whitespace-nowrap px-3 py-2">
                          {row.delta_percent === null || row.delta_percent === undefined
                            ? 'N/A'
                            : formatPercent(asNumber(row.delta_percent, 0), 2)}
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            ) : (
              <StateBlock
                title="No baseline comparison yet"
                description="Upload a previously exported comparison package to see what changed in the active workspace."
              />
            )}
          </div>
        )}
      </Panel>
    </div>
  );
}
