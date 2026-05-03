import { useMemo, useState } from 'react';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { Loader2 } from 'lucide-react';

import { buildDashboardScopeKey, useDashboardScopeParams } from '../../app/dashboardScope';
import { buildAccessPolicy } from '../../auth/access';
import { useAuth } from '../../auth/AuthContext';
import { GuidedEmptyStatePanel } from '../../components/decisionos/GuidedEmptyStatePanel';
import { DecisionObjectCard, type DecisionObject } from '../../components/common/DecisionObjectCard';
import { Panel } from '../../components/common/Panel';
import { StateBlock } from '../../components/common/StateBlock';
import { resolveEmptyStateSpec } from '../../features/decisionos/emptyStates';
import { getDashboardSection, isApiError, request } from '../../lib/api';
import { formatPercent } from '../../lib/format';

interface ImpactTracking {
  evaluated_decision_count?: number;
  pending_decision_count?: number;
  mean_absolute_prediction_error?: number;
  direction_accuracy_percent?: number;
  avg_predicted_revenue_delta_percent?: number;
  avg_actual_revenue_delta_percent?: number;
}

interface ScenarioComparisonRow {
  decision?: string;
  confidence?: number;
  downside_probability?: number;
  strategy_score?: number;
  is_safe_policy?: boolean;
}

interface GovernanceStatusEntry {
  status?: string;
  note?: string | null;
  changed_at?: string | null;
  changed_by?: string | null;
  from_status?: string | null;
}

interface CollaborationNote {
  note?: string | null;
  status?: string | null;
  added_at?: string | null;
  added_by?: string | null;
}

interface DecisionsPayload {
  policy_preview?: {
    regime?: string;
    model_version?: string;
  };
  decision_objects?: DecisionObject[];
  scenario_comparison?: ScenarioComparisonRow[];
  impact_tracking?: ImpactTracking;
  recent_decisions?: Array<{
    id: number;
    decision_type?: string;
    decision_status?: string;
    created_at?: string;
    governance?: {
      last_status_change_at?: string | null;
      last_status_change_by?: string | null;
    } | null;
  }>;
  approval_queue?: Array<{
    id: number;
    decision_type?: string;
    decision_status?: string;
    simulation_confidence?: number;
    predicted_revenue_delta?: number;
    owner?: string;
    approval_note?: string | null;
    last_status_change_at?: string | null;
    last_status_change_by?: string | null;
    last_note_at?: string | null;
    last_note_by?: string | null;
    status_history?: GovernanceStatusEntry[];
    collaboration_notes?: CollaborationNote[];
    created_at?: string;
  }>;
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

function shortDateTime(value?: string): string {
  if (!value) {
    return '-';
  }
  const parsed = new Date(value);
  if (Number.isNaN(parsed.valueOf())) {
    return value;
  }
  return parsed.toLocaleString();
}

export function DecisionsPage() {
  const queryClient = useQueryClient();
  const { user } = useAuth();
  const accessPolicy = buildAccessPolicy(user?.role);
  const scopeParams = useDashboardScopeParams();
  const scopeKey = buildDashboardScopeKey(scopeParams);
  const [actionError, setActionError] = useState<string | null>(null);
  const [noteDrafts, setNoteDrafts] = useState<Record<number, string>>({});

  const decisionsQuery = useQuery({
    queryKey: ['dashboard', 'decisions', scopeKey],
    queryFn: () => getDashboardSection<DecisionsPayload>('decisions', scopeParams),
  });

  const statusMutation = useMutation({
    mutationFn: ({ id, status, note }: { id: number; status: string; note?: string | null }) =>
      request(`/api/v1/dashboard/decisions/${id}/status`, {
        method: 'PATCH',
        data: { status, note: note?.trim() ? note.trim() : null },
      }),
    onSuccess: async (_data, variables) => {
      setActionError(null);
      setNoteDrafts((previous) => {
        const next = { ...previous };
        delete next[variables.id];
        return next;
      });
      await queryClient.invalidateQueries({ queryKey: ['dashboard', 'decisions'] });
    },
    onError: (mutationError) => {
      setActionError(isApiError(mutationError) ? mutationError.message : 'Failed to update decision status.');
    },
  });

  const decisionObjects = useMemo(
    () => decisionsQuery.data?.decision_objects ?? [],
    [decisionsQuery.data?.decision_objects],
  );
  const impact = decisionsQuery.data?.impact_tracking ?? {};
  const scenarios = decisionsQuery.data?.scenario_comparison ?? [];
  const recent = decisionsQuery.data?.recent_decisions ?? [];
  const approvalQueue = decisionsQuery.data?.approval_queue ?? [];

  if (decisionsQuery.isLoading) {
    return <StateBlock title="Loading decisions" description="Assembling decision objects and efficacy telemetry." />;
  }

  if (decisionsQuery.isError || !decisionsQuery.data) {
    return <StateBlock title="Decisions unavailable" description="Unable to load decision intelligence." tone="danger" />;
  }

  return (
    <div className="space-y-6">
      {actionError ? <StateBlock title="Decision action failed" description={actionError} tone="danger" /> : null}

      <Panel title="Decision Command Center" subtitle="Institutional decision objects with lifecycle-ready fields">
        <div className="grid gap-3 lg:grid-cols-4">
          <article className="metric-tile">
            <p>Decision Objects</p>
            <strong>{decisionObjects.length}</strong>
            <span>Current proposed objects</span>
          </article>
          <article className="metric-tile">
            <p>Evaluated Decisions</p>
            <strong>{asNumber(impact.evaluated_decision_count, 0)}</strong>
            <span>Outcomes with feedback</span>
          </article>
          <article className="metric-tile">
            <p>Direction Accuracy</p>
            <strong>{formatPercent(asNumber(impact.direction_accuracy_percent, 0), 1)}</strong>
            <span>Prediction direction hit rate</span>
          </article>
          <article className="metric-tile">
            <p>MAE</p>
            <strong>{asNumber(impact.mean_absolute_prediction_error, 0).toFixed(2)}</strong>
            <span>Average prediction error magnitude</span>
          </article>
        </div>
      </Panel>

      <Panel
        title="First-Class Decision Objects"
        subtitle="Risk statement, financial impact range, confidence, ownership, and due window"
      >
        {decisionObjects.length ? (
          <div className="space-y-3">
            {decisionObjects.map((decision) => (
              <DecisionObjectCard key={decision.id} decision={decision} />
            ))}
          </div>
        ) : (
          <GuidedEmptyStatePanel {...resolveEmptyStateSpec('decision-ledger', 'no_decisions')} />
        )}
      </Panel>

      <section className="grid gap-6 xl:grid-cols-2">
        <Panel title="Scenario Ranking Snapshot" subtitle="Confidence and downside posture by scenario">
          {scenarios.length ? (
            <div className="overflow-x-auto rounded-xl border border-slate-700">
              <table className="min-w-full divide-y divide-slate-700 text-sm">
                <thead className="bg-slate-950/70 text-xs uppercase tracking-wide text-slate-400">
                  <tr>
                    <th className="px-3 py-2 text-left font-medium">Decision</th>
                    <th className="px-3 py-2 text-left font-medium">Confidence</th>
                    <th className="px-3 py-2 text-left font-medium">Downside</th>
                    <th className="px-3 py-2 text-left font-medium">Score</th>
                    <th className="px-3 py-2 text-left font-medium">Safe</th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-slate-800 bg-slate-900/50 text-slate-200">
                  {scenarios.map((row, index) => (
                    <tr key={`${row.decision || 'scenario'}-${index}`}>
                      <td className="px-3 py-2">{row.decision || '-'}</td>
                      <td className="whitespace-nowrap px-3 py-2">
                        {formatPercent(asNumber(row.confidence, 0) * 100, 1)}
                      </td>
                      <td className="whitespace-nowrap px-3 py-2">
                        {formatPercent(asNumber(row.downside_probability, 0) * 100, 1)}
                      </td>
                      <td className="whitespace-nowrap px-3 py-2">{asNumber(row.strategy_score, 0).toFixed(2)}</td>
                      <td className="whitespace-nowrap px-3 py-2">{row.is_safe_policy ? 'Yes' : 'No'}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          ) : (
            <GuidedEmptyStatePanel {...resolveEmptyStateSpec('decision-ledger', 'no_decisions')} />
          )}
        </Panel>

        <Panel title="Decision Ledger Activity" subtitle="Recent decisions and execution progression">
          {recent.length ? (
            <div className="overflow-x-auto rounded-xl border border-slate-700">
              <table className="min-w-full divide-y divide-slate-700 text-sm">
                <thead className="bg-slate-950/70 text-xs uppercase tracking-wide text-slate-400">
                  <tr>
                    <th className="px-3 py-2 text-left font-medium">Type</th>
                    <th className="px-3 py-2 text-left font-medium">Status</th>
                    <th className="px-3 py-2 text-left font-medium">Created</th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-slate-800 bg-slate-900/50 text-slate-200">
                  {recent.slice(0, 12).map((row) => (
                    <tr key={row.id}>
                      <td className="px-3 py-2">{row.decision_type || '-'}</td>
                      <td className="px-3 py-2">{row.decision_status || '-'}</td>
                      <td className="whitespace-nowrap px-3 py-2">{shortDateTime(row.created_at)}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          ) : (
            <GuidedEmptyStatePanel {...resolveEmptyStateSpec('decision-ledger', 'no_decisions')} />
          )}
        </Panel>
      </section>

      <Panel title="Approval Queue" subtitle="Lightweight governance actions for high-impact recommendations">
        {approvalQueue.length ? (
          <div className="space-y-3">
            {approvalQueue.map((item) => (
              <article key={item.id} className="rounded-xl border border-slate-700 bg-slate-950/60 p-4">
                <div className="flex flex-wrap items-start justify-between gap-3">
                  <div>
                    <p className="text-xs uppercase tracking-wide text-slate-500">{item.decision_status || 'recommended'}</p>
                    <p className="mt-1 text-sm font-semibold text-slate-100">{item.decision_type || 'Decision'}</p>
                    <p className="mt-1 text-xs text-slate-400">
                      Owner {item.owner || 'executive_team'} | Confidence {formatPercent(asNumber(item.simulation_confidence, 0) * 100, 1)}
                    </p>
                    <p className="mt-1 text-xs text-slate-500">
                      Revenue delta {formatPercent(asNumber(item.predicted_revenue_delta, 0), 2)} | Created {shortDateTime(item.created_at)}
                    </p>
                    {item.last_status_change_at ? (
                      <p className="mt-1 text-xs text-slate-500">
                        Last review {shortDateTime(item.last_status_change_at)}
                        {item.last_status_change_by ? ` by ${item.last_status_change_by}` : ''}
                      </p>
                    ) : null}
                    {item.approval_note ? <p className="mt-2 text-xs text-slate-400">{item.approval_note}</p> : null}
                  </div>
                  {accessPolicy.canAccessAdministration ? (
                    <div className="flex flex-wrap gap-2">
                      <button
                        type="button"
                        onClick={() =>
                          statusMutation.mutate({
                            id: item.id,
                            status: item.decision_status || 'in_review',
                            note: noteDrafts[item.id],
                          })
                        }
                        disabled={statusMutation.isPending || !String(noteDrafts[item.id] || '').trim()}
                        className="rounded-md border border-slate-600 px-3 py-1 text-xs text-slate-200 disabled:opacity-70"
                      >
                        Save Note
                      </button>
                      <button
                        type="button"
                        onClick={() =>
                          statusMutation.mutate({ id: item.id, status: 'in_review', note: noteDrafts[item.id] })
                        }
                        disabled={statusMutation.isPending}
                        className="rounded-md border border-slate-600 px-3 py-1 text-xs text-slate-200 disabled:opacity-70"
                      >
                        {statusMutation.isPending ? <Loader2 size={12} className="animate-spin" /> : 'Mark In Review'}
                      </button>
                      <button
                        type="button"
                        onClick={() =>
                          statusMutation.mutate({ id: item.id, status: 'approved', note: noteDrafts[item.id] })
                        }
                        disabled={statusMutation.isPending}
                        className="rounded-md border border-emerald-500/40 bg-emerald-500/10 px-3 py-1 text-xs text-emerald-200 disabled:opacity-70"
                      >
                        Approve
                      </button>
                      <button
                        type="button"
                        onClick={() =>
                          statusMutation.mutate({ id: item.id, status: 'rejected', note: noteDrafts[item.id] })
                        }
                        disabled={statusMutation.isPending}
                        className="rounded-md border border-rose-500/40 bg-rose-500/10 px-3 py-1 text-xs text-rose-200 disabled:opacity-70"
                      >
                        Reject
                      </button>
                    </div>
                  ) : null}
                </div>
                <div className="mt-4 space-y-3">
                  {accessPolicy.canAccessAdministration ? (
                    <label className="block">
                      <span className="text-xs uppercase tracking-wide text-slate-500">Review note</span>
                      <textarea
                        value={noteDrafts[item.id] ?? ''}
                        onChange={(event) =>
                          setNoteDrafts((previous) => ({ ...previous, [item.id]: event.target.value }))
                        }
                        rows={3}
                        placeholder="Add approval rationale, rollout condition, or reviewer context."
                        className="mt-2 block w-full rounded-lg border border-slate-700 bg-slate-950/70 px-3 py-2 text-sm text-slate-200"
                      />
                    </label>
                  ) : null}

                  {item.status_history?.length ? (
                    <details className="rounded-xl border border-slate-700 bg-slate-950/40 p-3">
                      <summary className="cursor-pointer text-xs font-semibold uppercase tracking-wide text-slate-400">
                        Status History
                      </summary>
                      <div className="mt-3 space-y-2">
                        {item.status_history.map((entry, index) => (
                          <div
                            key={`${entry.changed_at || 'history'}-${entry.status || 'status'}-${index}`}
                            className="rounded-lg border border-slate-800 bg-slate-950/60 p-3 text-xs text-slate-300"
                          >
                            <p className="font-semibold text-slate-100">
                              {entry.from_status ? `${entry.from_status} -> ${entry.status || '-'}` : entry.status || '-'}
                            </p>
                            <p className="mt-1 text-slate-400">
                              {shortDateTime(entry.changed_at || undefined)}
                              {entry.changed_by ? ` by ${entry.changed_by}` : ''}
                            </p>
                            {entry.note ? <p className="mt-2 text-slate-300">{entry.note}</p> : null}
                          </div>
                        ))}
                      </div>
                    </details>
                  ) : null}

                  {item.collaboration_notes?.length ? (
                    <details className="rounded-xl border border-slate-700 bg-slate-950/40 p-3">
                      <summary className="cursor-pointer text-xs font-semibold uppercase tracking-wide text-slate-400">
                        Collaboration Notes
                      </summary>
                      <div className="mt-3 space-y-2">
                        {item.collaboration_notes.map((entry, index) => (
                          <div
                            key={`${entry.added_at || 'note'}-${entry.added_by || 'author'}-${index}`}
                            className="rounded-lg border border-slate-800 bg-slate-950/60 p-3 text-xs text-slate-300"
                          >
                            <p className="font-semibold text-slate-100">{entry.status || item.decision_status || 'note'}</p>
                            <p className="mt-1 text-slate-400">
                              {shortDateTime(entry.added_at || undefined)}
                              {entry.added_by ? ` by ${entry.added_by}` : ''}
                            </p>
                            {entry.note ? <p className="mt-2 text-slate-300">{entry.note}</p> : null}
                          </div>
                        ))}
                      </div>
                    </details>
                  ) : null}
                </div>
              </article>
            ))}
          </div>
        ) : (
          <StateBlock title="No approvals queued" description="No recommendation currently needs governance action." />
        )}
      </Panel>
    </div>
  );
}
