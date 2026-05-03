import { useState } from 'react';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { Loader2 } from 'lucide-react';

import { buildDashboardScopeKey, useDashboardScopeParams } from '../../app/dashboardScope';
import { Panel } from '../../components/common/Panel';
import { StateBlock } from '../../components/common/StateBlock';
import { formatNumber } from '../../lib/format';
import { isApiError, request } from '../../lib/api';

interface AlertRule {
  id: number;
  name: string;
  metric_key: string;
  operator: string;
  threshold_value: number;
  severity: string;
  enabled: boolean;
}

interface AlertEvent {
  id: number;
  rule_id?: number | null;
  status?: string;
  severity?: string;
  metric_key?: string;
  metric_value?: number | null;
  threshold_value?: number | null;
  message?: string;
  signal_state?: string | null;
  signal_bucket?: string | null;
  created_at?: string | null;
}

interface AlertEvaluationResponse {
  events_created_count?: number;
  events_suppressed_open_duplicate_count?: number;
  events_suppressed_cooldown_count?: number;
  fingerprint_window_hours?: number;
  cooldown_minutes?: number;
}

function signalStateLabel(value?: string | null): string {
  const normalized = String(value || 'new').replace(/-/g, ' ').trim();
  return normalized.slice(0, 1).toUpperCase() + normalized.slice(1);
}

export function AlertsPage() {
  const queryClient = useQueryClient();
  const [error, setError] = useState<string | null>(null);
  const [evaluationSummary, setEvaluationSummary] = useState<AlertEvaluationResponse | null>(null);
  const scopeParams = useDashboardScopeParams();
  const scopeKey = buildDashboardScopeKey(scopeParams);
  const [form, setForm] = useState({
    name: 'RDI critical threshold',
    metric_key: 'rdi_score',
    operator: '<',
    threshold_value: '45',
    severity: 'critical',
    enabled: true,
  });

  const rulesQuery = useQuery({
    queryKey: ['alerts-rules', scopeKey],
    queryFn: () => request<{ items?: AlertRule[] }>('/api/v1/dashboard/alerts/rules', { params: scopeParams }),
  });

  const eventsQuery = useQuery({
    queryKey: ['alerts-events', scopeKey],
    queryFn: () =>
      request<{ items?: AlertEvent[] }>('/api/v1/dashboard/alerts/events', {
        params: {
          ...scopeParams,
          status: 'open',
          limit: 200,
        },
      }),
  });

  const upsertRuleMutation = useMutation({
    mutationFn: () =>
      request('/api/v1/dashboard/alerts/rules', {
        method: 'POST',
        data: {
          name: form.name.trim(),
          metric_key: form.metric_key.trim(),
          operator: form.operator,
          threshold_value: Number(form.threshold_value),
          severity: form.severity,
          enabled: form.enabled,
        },
      }),
    onSuccess: async () => {
      setError(null);
      await queryClient.invalidateQueries({ queryKey: ['alerts-rules'] });
    },
    onError: (mutationError) => {
      setError(isApiError(mutationError) ? mutationError.message : 'Failed to save alert rule.');
    },
  });

  const evaluateMutation = useMutation({
    mutationFn: () => request<AlertEvaluationResponse>('/api/v1/dashboard/alerts/evaluate', { method: 'POST' }),
    onSuccess: async (response) => {
      setError(null);
      setEvaluationSummary(response);
      await Promise.all([
        queryClient.invalidateQueries({ queryKey: ['alerts-events'] }),
        queryClient.invalidateQueries({ queryKey: ['alerts-rules'] }),
      ]);
    },
    onError: (mutationError) => {
      setError(isApiError(mutationError) ? mutationError.message : 'Alert evaluation failed.');
    },
  });

  const acknowledgeMutation = useMutation({
    mutationFn: (eventId: number) =>
      request(`/api/v1/dashboard/alerts/events/${eventId}`, {
        method: 'PATCH',
        data: { status: 'acknowledged' },
      }),
    onSuccess: async () => {
      setError(null);
      await queryClient.invalidateQueries({ queryKey: ['alerts-events'] });
    },
    onError: (mutationError) => {
      setError(isApiError(mutationError) ? mutationError.message : 'Failed to acknowledge alert.');
    },
  });

  if (rulesQuery.isLoading || eventsQuery.isLoading) {
    return <StateBlock title="Loading alerts" description="Fetching alert rules and open events." />;
  }

  if (rulesQuery.isError || eventsQuery.isError) {
    return <StateBlock title="Failed to load alerts" description="Backend request failed." tone="danger" />;
  }

  const rules = rulesQuery.data?.items ?? [];
  const events = eventsQuery.data?.items ?? [];

  return (
    <div className="space-y-6">
      {error && <StateBlock title="Alert action failed" description={error} tone="danger" />}

      <Panel
        title="Alert Rules"
        subtitle="Create threshold rules for strategic risk monitoring"
        action={
          <button
            type="button"
            onClick={() => evaluateMutation.mutate()}
            disabled={evaluateMutation.isPending}
            className="inline-flex items-center gap-2 rounded-lg border border-slate-600 px-3 py-2 text-xs font-semibold text-slate-100 disabled:opacity-70"
          >
            {evaluateMutation.isPending && <Loader2 size={12} className="animate-spin" />}
            Evaluate Now
          </button>
        }
      >
        {evaluationSummary && (
          <div className="mb-4 rounded-lg border border-slate-700 bg-slate-950/60 p-3 text-xs text-slate-300">
            <p className="font-semibold text-slate-100">Last evaluation summary</p>
            <p className="mt-1">
              Created {evaluationSummary.events_created_count || 0} | Suppressed duplicates{' '}
              {evaluationSummary.events_suppressed_open_duplicate_count || 0} | Suppressed by cooldown{' '}
              {evaluationSummary.events_suppressed_cooldown_count || 0}
            </p>
            <p className="mt-1 text-slate-400">
              Fingerprint window {evaluationSummary.fingerprint_window_hours || 0}h | Cooldown{' '}
              {evaluationSummary.cooldown_minutes || 0}m
            </p>
          </div>
        )}

        <div className="grid gap-3 lg:grid-cols-6">
          <input
            value={form.name}
            onChange={(event) => setForm((prev) => ({ ...prev, name: event.target.value }))}
            className="rounded-lg border border-slate-700 bg-slate-950/70 px-3 py-2 text-sm text-slate-100 lg:col-span-2"
            placeholder="Rule name"
          />
          <input
            value={form.metric_key}
            onChange={(event) => setForm((prev) => ({ ...prev, metric_key: event.target.value }))}
            className="rounded-lg border border-slate-700 bg-slate-950/70 px-3 py-2 text-sm text-slate-100"
            placeholder="Metric key"
          />
          <select
            value={form.operator}
            onChange={(event) => setForm((prev) => ({ ...prev, operator: event.target.value }))}
            className="rounded-lg border border-slate-700 bg-slate-950/70 px-3 py-2 text-sm text-slate-100"
          >
            <option value="<">{'<'}</option>
            <option value="<=">{'<='}</option>
            <option value=">">{'>'}</option>
            <option value=">=">{'>='}</option>
            <option value="==">{'=='}</option>
            <option value="!=">{'!='}</option>
          </select>
          <input
            value={form.threshold_value}
            onChange={(event) => setForm((prev) => ({ ...prev, threshold_value: event.target.value }))}
            className="rounded-lg border border-slate-700 bg-slate-950/70 px-3 py-2 text-sm text-slate-100"
            placeholder="Threshold"
          />
          <select
            value={form.severity}
            onChange={(event) => setForm((prev) => ({ ...prev, severity: event.target.value }))}
            className="rounded-lg border border-slate-700 bg-slate-950/70 px-3 py-2 text-sm text-slate-100"
          >
            <option value="info">info</option>
            <option value="warning">warning</option>
            <option value="critical">critical</option>
          </select>
        </div>

        <button
          type="button"
          onClick={() => upsertRuleMutation.mutate()}
          disabled={upsertRuleMutation.isPending}
          className="mt-3 inline-flex items-center gap-2 rounded-lg bg-teal-600 px-4 py-2 text-sm font-semibold text-white disabled:opacity-70"
        >
          {upsertRuleMutation.isPending && <Loader2 size={14} className="animate-spin" />}
          Save Rule
        </button>

        <div className="mt-4 overflow-x-auto rounded-xl border border-slate-700">
          <table className="min-w-full divide-y divide-slate-700 text-sm">
            <thead className="bg-slate-950/70 text-xs uppercase tracking-wide text-slate-400">
              <tr>
                <th className="px-3 py-2 text-left font-medium">Rule</th>
                <th className="px-3 py-2 text-left font-medium">Metric</th>
                <th className="px-3 py-2 text-left font-medium">Condition</th>
                <th className="px-3 py-2 text-left font-medium">Severity</th>
                <th className="px-3 py-2 text-left font-medium">Enabled</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-slate-800 bg-slate-900/50 text-slate-200">
              {rules.map((rule) => (
                <tr key={rule.id}>
                  <td className="px-3 py-2">{rule.name}</td>
                  <td className="px-3 py-2">{rule.metric_key}</td>
                  <td className="px-3 py-2">
                    {rule.operator} {formatNumber(rule.threshold_value)}
                  </td>
                  <td className="px-3 py-2">{rule.severity}</td>
                  <td className="px-3 py-2">{rule.enabled ? 'Yes' : 'No'}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </Panel>

      <Panel title="Open Alerts" subtitle="Triggered events awaiting acknowledgement">
        {events.length === 0 ? (
          <StateBlock title="No open alerts" description="All conditions are currently within thresholds." />
        ) : (
          <div className="space-y-3">
            {events.map((event) => (
              <article key={event.id} className="rounded-xl border border-slate-700 bg-slate-950/60 p-4">
                <div className="flex flex-wrap items-center justify-between gap-3">
                  <div>
                    <p className="text-xs uppercase tracking-wide text-slate-400">{event.severity || 'warning'}</p>
                    <p className="mt-1 text-sm font-medium text-slate-100">{event.message || event.metric_key}</p>
                    <p className="mt-1 text-xs text-slate-400">
                      Metric {event.metric_key}: {formatNumber(event.metric_value || 0)} vs threshold{' '}
                      {formatNumber(event.threshold_value || 0)}
                    </p>
                    <p className="mt-1 text-xs text-slate-500">
                      Signal {signalStateLabel(event.signal_state)} | Bucket {event.signal_bucket || 'legacy'}
                    </p>
                  </div>
                  <button
                    type="button"
                    onClick={() => acknowledgeMutation.mutate(event.id)}
                    disabled={acknowledgeMutation.isPending}
                    className="rounded-md border border-slate-600 px-3 py-1 text-xs text-slate-200 disabled:opacity-70"
                  >
                    Acknowledge
                  </button>
                </div>
              </article>
            ))}
          </div>
        )}
      </Panel>
    </div>
  );
}
