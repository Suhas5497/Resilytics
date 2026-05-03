import { useState, type FormEvent } from 'react';
import {
  CheckCircle2,
  Clock3,
  Flag,
  ShieldCheck,
  Sparkles,
  Users,
} from 'lucide-react';

import { Panel } from '../../components/common/Panel';
import { StatCard } from '../../components/common/StatCard';
import { StateBlock } from '../../components/common/StateBlock';
import {
  usePilotCheckins,
  usePilotReadiness,
  useRecordPilotCheckin,
  type PilotCheckin,
} from '../../features/pilot/hooks';
import { isApiError } from '../../lib/api';

type WouldPayValue = 'unknown' | 'yes' | 'no';

interface PilotFormState {
  participant_name: string;
  participant_id: string;
  session_label: string;
  stage_reached: string;
  core_flow_completed: boolean;
  time_to_value_minutes: string;
  required_intervention: boolean;
  intervention_reason: string;
  trust_verdict: string;
  took_real_decision: boolean;
  would_pay_today: WouldPayValue;
  blockers: string;
  notes: string;
}

const DEFAULT_FORM: PilotFormState = {
  participant_name: '',
  participant_id: '',
  session_label: '',
  stage_reached: 'activation',
  core_flow_completed: false,
  time_to_value_minutes: '',
  required_intervention: false,
  intervention_reason: '',
  trust_verdict: 'mixed',
  took_real_decision: false,
  would_pay_today: 'unknown',
  blockers: '',
  notes: '',
};

const FALLBACK_STAGE_OPTIONS = [
  { value: 'login', label: 'Login' },
  { value: 'upload', label: 'Upload or Connect' },
  { value: 'validation', label: 'Validation' },
  { value: 'activation', label: 'Activation' },
  { value: 'business_health', label: 'Business Health' },
  { value: 'risk_drivers', label: 'Risk Drivers' },
  { value: 'shock_simulator', label: 'Shock Simulator' },
  { value: 'decision_scenarios', label: 'Decision Scenarios' },
  { value: 'ask_resilytics', label: 'Ask Resilytics' },
  { value: 'action', label: 'Action Taken' },
];

function formatDateTime(value?: string | null): string {
  if (!value) {
    return 'Not recorded';
  }
  const parsed = new Date(value);
  if (Number.isNaN(parsed.getTime())) {
    return value;
  }
  return parsed.toLocaleString();
}

function formatBoolean(value?: boolean | null): string {
  if (value === true) {
    return 'Yes';
  }
  if (value === false) {
    return 'No';
  }
  return 'Unknown';
}

function formatMinutes(value?: number | null): string {
  if (typeof value !== 'number' || Number.isNaN(value)) {
    return 'Not logged';
  }
  return `${value.toFixed(1)} min`;
}

function parseBlockers(raw: string): string[] {
  return raw
    .split(',')
    .map((item) => item.trim())
    .filter(Boolean)
    .slice(0, 8);
}

function trustTone(value: string): string {
  const normalized = String(value || '').trim().toLowerCase();
  if (normalized === 'yes') {
    return 'text-emerald-300';
  }
  if (normalized === 'no') {
    return 'text-rose-300';
  }
  return 'text-amber-300';
}

function CheckinTable({ items }: { items: PilotCheckin[] }) {
  if (!items.length) {
    return (
      <StateBlock
        title="No pilot sessions logged"
        description="Record each design-partner session here so launch readiness is based on evidence, not memory."
      />
    );
  }

  return (
    <div className="overflow-x-auto rounded-xl border border-slate-800">
      <table className="min-w-full divide-y divide-slate-800 text-sm">
        <thead className="bg-slate-950/70 text-xs uppercase tracking-wide text-slate-400">
          <tr>
            <th className="px-3 py-2 text-left font-medium">Participant</th>
            <th className="px-3 py-2 text-left font-medium">Stage</th>
            <th className="px-3 py-2 text-left font-medium">Flow Complete</th>
            <th className="px-3 py-2 text-left font-medium">Real Decision</th>
            <th className="px-3 py-2 text-left font-medium">Trust</th>
            <th className="px-3 py-2 text-left font-medium">Time To Value</th>
            <th className="px-3 py-2 text-left font-medium">Logged</th>
          </tr>
        </thead>
        <tbody className="divide-y divide-slate-800 bg-slate-900/50 text-slate-200">
          {items.map((item) => (
            <tr key={item.id}>
              <td className="px-3 py-2 align-top">
                <div className="font-medium text-slate-100">{item.participant_name}</div>
                <div className="text-xs text-slate-400">{item.session_label || item.participant_identifier}</div>
              </td>
              <td className="whitespace-nowrap px-3 py-2 align-top">{item.stage_label}</td>
              <td className="whitespace-nowrap px-3 py-2 align-top">{formatBoolean(item.core_flow_completed)}</td>
              <td className="whitespace-nowrap px-3 py-2 align-top">{formatBoolean(item.took_real_decision)}</td>
              <td className={`whitespace-nowrap px-3 py-2 align-top font-medium ${trustTone(item.trust_verdict)}`}>
                {String(item.trust_verdict || 'mixed').toUpperCase()}
              </td>
              <td className="whitespace-nowrap px-3 py-2 align-top">{formatMinutes(item.time_to_value_minutes)}</td>
              <td className="whitespace-nowrap px-3 py-2 align-top text-slate-400">{formatDateTime(item.created_at)}</td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}

export function PilotReadinessPage() {
  const readinessQuery = usePilotReadiness();
  const checkinsQuery = usePilotCheckins(25);
  const recordMutation = useRecordPilotCheckin();
  const [form, setForm] = useState<PilotFormState>(DEFAULT_FORM);
  const [submitMessage, setSubmitMessage] = useState<string>('');

  const readiness = readinessQuery.data;
  const checkins = checkinsQuery.data?.items ?? readiness?.recent_checkins ?? [];
  const stageOptions = readiness?.program.stage_options ?? FALLBACK_STAGE_OPTIONS;
  const remainingPartners = readiness?.launch_gate.remaining_design_partners ?? 0;
  const remainingFlow = readiness?.launch_gate.remaining_core_flow_without_intervention ?? 0;
  const remainingDecisions = readiness?.launch_gate.remaining_real_decisions ?? 0;

  const updateForm = <K extends keyof PilotFormState>(key: K, value: PilotFormState[K]) => {
    setForm((current) => ({ ...current, [key]: value }));
  };

  const handleSubmit = (event: FormEvent<HTMLFormElement>) => {
    event.preventDefault();
    setSubmitMessage('');

    recordMutation.mutate(
      {
        participant_name: form.participant_name.trim(),
        participant_id: form.participant_id.trim() || undefined,
        session_label: form.session_label.trim() || undefined,
        stage_reached: form.stage_reached,
        core_flow_completed: form.core_flow_completed,
        time_to_value_minutes: form.time_to_value_minutes.trim()
          ? Number(form.time_to_value_minutes.trim())
          : undefined,
        required_intervention: form.required_intervention,
        intervention_reason: form.required_intervention ? form.intervention_reason.trim() || undefined : undefined,
        trust_verdict: form.trust_verdict,
        took_real_decision: form.took_real_decision,
        would_pay_today:
          form.would_pay_today === 'unknown' ? undefined : form.would_pay_today === 'yes',
        blockers: parseBlockers(form.blockers),
        notes: form.notes.trim() || undefined,
      },
      {
        onSuccess: (payload) => {
          setSubmitMessage(payload.message || 'Pilot check-in recorded.');
          setForm((current) => ({
            ...DEFAULT_FORM,
            stage_reached: current.stage_reached,
            trust_verdict: current.trust_verdict,
          }));
        },
      },
    );
  };

  if (readinessQuery.isLoading && !readiness) {
    return (
      <StateBlock
        title="Loading pilot readiness"
        description="Compiling design-partner evidence and launch thresholds."
        tone="loading"
      />
    );
  }

  if (readinessQuery.isError && !readiness) {
    return (
      <StateBlock
        title="Pilot readiness unavailable"
        description="The admin pilot-readiness summary could not be loaded."
        tone="danger"
      />
    );
  }

  return (
    <div className="space-y-6">
      <Panel
        title="Pilot Readiness"
        subtitle="Track whether design partners can reach value, trust the output, and take a real decision without founder rescue."
        action={
          <span
            className={`inline-flex items-center gap-2 rounded-full border px-3 py-1 text-xs font-semibold ${
              readiness?.launch_gate.passed
                ? 'border-emerald-400/40 bg-emerald-500/10 text-emerald-200'
                : 'border-amber-400/40 bg-amber-500/10 text-amber-200'
            }`}
          >
            {readiness?.launch_gate.passed ? <CheckCircle2 size={13} /> : <Flag size={13} />}
            {readiness?.launch_gate.passed ? 'Pilot Gate Passed' : 'Pilot Gate Open'}
          </span>
        }
      >
        {readiness?.launch_gate.passed ? (
          <StateBlock
            title="Pilot threshold reached"
            description={readiness.launch_gate.recommendation}
            tone="success"
          />
        ) : (
          <StateBlock
            title="Keep launch constrained"
            description={`Need ${remainingPartners} more design partners, ${remainingFlow} more no-intervention completions, and ${remainingDecisions} more real decisions before broadening the launch.`}
          />
        )}

        <div className="mt-4 grid gap-3 lg:grid-cols-4">
          <StatCard
            label="Design Partners"
            value={String(readiness?.metrics.distinct_participants ?? 0)}
            delta={`Target ${readiness?.launch_gate.target_design_partners ?? 5}`}
            trend={
              (readiness?.metrics.distinct_participants ?? 0) >=
              (readiness?.launch_gate.target_design_partners ?? 5)
                ? 'up'
                : 'neutral'
            }
            icon={Users}
          />
          <StatCard
            label="No-Intervention Flow"
            value={String(readiness?.launch_gate.current_core_flow_without_intervention ?? 0)}
            delta={`${readiness?.launch_gate.required_core_flow_without_intervention ?? 3} required`}
            trend={
              (readiness?.launch_gate.current_core_flow_without_intervention ?? 0) >=
              (readiness?.launch_gate.required_core_flow_without_intervention ?? 3)
                ? 'up'
                : 'neutral'
            }
            icon={ShieldCheck}
          />
          <StatCard
            label="Real Decisions"
            value={String(readiness?.launch_gate.current_real_decisions ?? 0)}
            delta={`${readiness?.launch_gate.required_real_decisions ?? 2} required`}
            trend={
              (readiness?.launch_gate.current_real_decisions ?? 0) >=
              (readiness?.launch_gate.required_real_decisions ?? 2)
                ? 'up'
                : 'neutral'
            }
            icon={Sparkles}
          />
          <StatCard
            label="Median Time To Value"
            value={formatMinutes(readiness?.metrics.median_time_to_value_minutes)}
            delta={`${readiness?.metrics.sessions_logged ?? 0} sessions logged`}
            trend="neutral"
            icon={Clock3}
          />
        </div>

        <div className="mt-4 grid gap-3 md:grid-cols-2 xl:grid-cols-4">
          <article className="rounded-2xl border border-slate-800 bg-slate-950/60 p-4">
            <p className="text-xs uppercase tracking-[0.18em] text-slate-400">Workspace State</p>
            <p className="mt-2 text-lg font-semibold text-slate-100">
              {String(readiness?.workspace.data_state || 'unknown').replace(/_/g, ' ')}
            </p>
            <p className="mt-2 text-sm text-slate-400">{readiness?.workspace.data_state_reason || 'No workspace summary yet.'}</p>
          </article>
          <article className="rounded-2xl border border-slate-800 bg-slate-950/60 p-4">
            <p className="text-xs uppercase tracking-[0.18em] text-slate-400">Active Dataset</p>
            <p className="mt-2 text-lg font-semibold text-slate-100">{readiness?.workspace.active_dataset_version_label || 'None'}</p>
            <p className="mt-2 text-sm text-slate-400">{readiness?.workspace.active_dataset_source_name || 'No active dataset source.'}</p>
          </article>
          <article className="rounded-2xl border border-slate-800 bg-slate-950/60 p-4">
            <p className="text-xs uppercase tracking-[0.18em] text-slate-400">Dataset Trust</p>
            <p className="mt-2 text-lg font-semibold text-slate-100">{readiness?.workspace.active_dataset_trust_status || 'Unknown'}</p>
            <p className="mt-2 text-sm text-slate-400">Decision ready: {formatBoolean(readiness?.workspace.active_dataset_decision_ready)}</p>
          </article>
          <article className="rounded-2xl border border-slate-800 bg-slate-950/60 p-4">
            <p className="text-xs uppercase tracking-[0.18em] text-slate-400">Launch Blockers Logged</p>
            <p className="mt-2 text-lg font-semibold text-slate-100">{String(readiness?.metrics.sessions_with_launch_blockers ?? 0)}</p>
            <p className="mt-2 text-sm text-slate-400">
              Sessions requiring intervention: {String(readiness?.metrics.sessions_requiring_intervention ?? 0)}
            </p>
          </article>
        </div>
      </Panel>

      <div className="grid gap-6 xl:grid-cols-[1.15fr_0.85fr]">
        <Panel
          title="Record Design-Partner Session"
          subtitle="Log what happened immediately after each pilot call so launch evidence stays honest."
        >
          <form className="space-y-4" onSubmit={handleSubmit}>
            <div className="grid gap-4 md:grid-cols-2">
              <label className="space-y-2 text-sm text-slate-300">
                <span>Participant name</span>
                <input
                  className="w-full rounded-xl border border-slate-700 bg-slate-950/80 px-3 py-2 text-slate-100 outline-none transition focus:border-teal-400"
                  value={form.participant_name}
                  onChange={(event) => updateForm('participant_name', event.target.value)}
                  placeholder="Jane Doe"
                  required
                />
              </label>
              <label className="space-y-2 text-sm text-slate-300">
                <span>Participant ID</span>
                <input
                  className="w-full rounded-xl border border-slate-700 bg-slate-950/80 px-3 py-2 text-slate-100 outline-none transition focus:border-teal-400"
                  value={form.participant_id}
                  onChange={(event) => updateForm('participant_id', event.target.value)}
                  placeholder="Optional CRM or internal ID"
                />
              </label>
            </div>

            <div className="grid gap-4 md:grid-cols-3">
              <label className="space-y-2 text-sm text-slate-300 md:col-span-2">
                <span>Session label</span>
                <input
                  className="w-full rounded-xl border border-slate-700 bg-slate-950/80 px-3 py-2 text-slate-100 outline-none transition focus:border-teal-400"
                  value={form.session_label}
                  onChange={(event) => updateForm('session_label', event.target.value)}
                  placeholder="Week 2 pilot review"
                />
              </label>
              <label className="space-y-2 text-sm text-slate-300">
                <span>Stage reached</span>
                <select
                  className="w-full rounded-xl border border-slate-700 bg-slate-950/80 px-3 py-2 text-slate-100 outline-none transition focus:border-teal-400"
                  value={form.stage_reached}
                  onChange={(event) => updateForm('stage_reached', event.target.value)}
                >
                  {stageOptions.map((option) => (
                    <option key={option.value} value={option.value}>
                      {option.label}
                    </option>
                  ))}
                </select>
              </label>
            </div>

            <div className="grid gap-4 md:grid-cols-3">
              <label className="space-y-2 text-sm text-slate-300">
                <span>Trust verdict</span>
                <select
                  className="w-full rounded-xl border border-slate-700 bg-slate-950/80 px-3 py-2 text-slate-100 outline-none transition focus:border-teal-400"
                  value={form.trust_verdict}
                  onChange={(event) => updateForm('trust_verdict', event.target.value)}
                >
                  <option value="yes">Yes</option>
                  <option value="mixed">Mixed</option>
                  <option value="no">No</option>
                </select>
              </label>
              <label className="space-y-2 text-sm text-slate-300">
                <span>Would pay today</span>
                <select
                  className="w-full rounded-xl border border-slate-700 bg-slate-950/80 px-3 py-2 text-slate-100 outline-none transition focus:border-teal-400"
                  value={form.would_pay_today}
                  onChange={(event) => updateForm('would_pay_today', event.target.value as WouldPayValue)}
                >
                  <option value="unknown">Not asked</option>
                  <option value="yes">Yes</option>
                  <option value="no">No</option>
                </select>
              </label>
              <label className="space-y-2 text-sm text-slate-300">
                <span>Time to value (minutes)</span>
                <input
                  className="w-full rounded-xl border border-slate-700 bg-slate-950/80 px-3 py-2 text-slate-100 outline-none transition focus:border-teal-400"
                  type="number"
                  min="0"
                  max="1440"
                  step="0.1"
                  value={form.time_to_value_minutes}
                  onChange={(event) => updateForm('time_to_value_minutes', event.target.value)}
                  placeholder="8.5"
                />
              </label>
            </div>

            <div className="grid gap-3 md:grid-cols-3">
              <label className="flex items-start gap-3 rounded-2xl border border-slate-800 bg-slate-950/60 p-4 text-sm text-slate-200">
                <input
                  className="mt-1"
                  type="checkbox"
                  checked={form.core_flow_completed}
                  onChange={(event) => updateForm('core_flow_completed', event.target.checked)}
                />
                <span>Core flow completed without skipping the launch-critical journey</span>
              </label>
              <label className="flex items-start gap-3 rounded-2xl border border-slate-800 bg-slate-950/60 p-4 text-sm text-slate-200">
                <input
                  className="mt-1"
                  type="checkbox"
                  checked={form.took_real_decision}
                  onChange={(event) => updateForm('took_real_decision', event.target.checked)}
                />
                <span>Participant took a real business decision from the product</span>
              </label>
              <label className="flex items-start gap-3 rounded-2xl border border-slate-800 bg-slate-950/60 p-4 text-sm text-slate-200">
                <input
                  className="mt-1"
                  type="checkbox"
                  checked={form.required_intervention}
                  onChange={(event) => updateForm('required_intervention', event.target.checked)}
                />
                <span>Required founder or operator intervention to continue</span>
              </label>
            </div>

            <div className="grid gap-4 md:grid-cols-2">
              <label className="space-y-2 text-sm text-slate-300">
                <span>Intervention reason</span>
                <input
                  className="w-full rounded-xl border border-slate-700 bg-slate-950/80 px-3 py-2 text-slate-100 outline-none transition focus:border-teal-400"
                  value={form.intervention_reason}
                  onChange={(event) => updateForm('intervention_reason', event.target.value)}
                  placeholder="Why did the team have to step in?"
                  disabled={!form.required_intervention}
                />
              </label>
              <label className="space-y-2 text-sm text-slate-300">
                <span>Blockers</span>
                <input
                  className="w-full rounded-xl border border-slate-700 bg-slate-950/80 px-3 py-2 text-slate-100 outline-none transition focus:border-teal-400"
                  value={form.blockers}
                  onChange={(event) => updateForm('blockers', event.target.value)}
                  placeholder="Comma-separated blockers"
                />
              </label>
            </div>

            <label className="space-y-2 text-sm text-slate-300">
              <span>Notes</span>
              <textarea
                className="min-h-[120px] w-full rounded-2xl border border-slate-700 bg-slate-950/80 px-3 py-3 text-slate-100 outline-none transition focus:border-teal-400"
                value={form.notes}
                onChange={(event) => updateForm('notes', event.target.value)}
                placeholder="What actually happened? What decision did they take or refuse to take?"
              />
            </label>

            {submitMessage && <StateBlock title="Check-in recorded" description={submitMessage} tone="success" />}
            {recordMutation.isError && (
              <StateBlock
                title="Check-in failed"
                description={isApiError(recordMutation.error) ? recordMutation.error.message : 'Unable to record pilot check-in.'}
                tone="danger"
              />
            )}

            <div className="flex flex-wrap items-center gap-3">
              <button
                type="submit"
                className="inline-flex items-center justify-center rounded-xl bg-teal-400 px-4 py-2 text-sm font-semibold text-slate-950 transition hover:bg-teal-300 disabled:cursor-not-allowed disabled:bg-slate-700 disabled:text-slate-300"
                disabled={recordMutation.isPending}
              >
                {recordMutation.isPending ? 'Recording...' : 'Record pilot check-in'}
              </button>
              <p className="text-sm text-slate-400">
                Each check-in writes to the audit ledger so launch claims stay traceable.
              </p>
            </div>
          </form>
        </Panel>

        <div className="space-y-6">
          <Panel title="Stage Funnel" subtitle="How far design partners actually get in the real workflow">
            <div className="space-y-3">
              {(readiness?.stage_funnel ?? []).map((stage) => {
                const total = Math.max(readiness?.metrics.distinct_participants ?? 0, 1);
                const width = Math.max(6, Math.round((stage.participants / total) * 100));
                return (
                  <div key={stage.stage} className="space-y-1">
                    <div className="flex items-center justify-between gap-3 text-sm">
                      <span className="font-medium text-slate-200">{stage.label}</span>
                      <span className="text-slate-400">{stage.participants} reached</span>
                    </div>
                    <div className="h-2 rounded-full bg-slate-800">
                      <div
                        className="h-2 rounded-full bg-gradient-to-r from-teal-400 to-cyan-300"
                        style={{ width: `${width}%` }}
                      />
                    </div>
                  </div>
                );
              })}
            </div>
          </Panel>

          <Panel title="Recent Launch Blockers" subtitle="The sharpest reasons the product is still not self-serve enough">
            {(readiness?.recent_blockers ?? []).length ? (
              <div className="space-y-3">
                {readiness?.recent_blockers.map((item, index) => (
                  <article key={`${item.participant_name}-${index}`} className="rounded-2xl border border-slate-800 bg-slate-950/60 p-4">
                    <div className="flex items-start justify-between gap-3">
                      <div>
                        <p className="font-semibold text-slate-100">{item.participant_name}</p>
                        <p className="text-sm text-slate-400">{item.stage_label}</p>
                      </div>
                      <span className={`text-xs font-semibold uppercase tracking-[0.18em] ${trustTone(item.trust_verdict)}`}>
                        {item.trust_verdict}
                      </span>
                    </div>
                    <p className="mt-3 text-sm text-slate-300">
                      {item.blockers.length ? item.blockers.join(', ') : 'No blocker text captured.'}
                    </p>
                    <p className="mt-2 text-xs text-slate-500">
                      Intervention: {formatBoolean(item.required_intervention)} | Logged {formatDateTime(item.created_at)}
                    </p>
                  </article>
                ))}
              </div>
            ) : (
              <StateBlock
                title="No blockers logged"
                description="Once pilot sessions are recorded, the most recent launch blockers will surface here."
              />
            )}
          </Panel>
        </div>
      </div>

      <Panel title="Recent Check-Ins" subtitle="Latest pilot sessions and whether they turned into decisions">
        {checkinsQuery.isError && !checkins.length ? (
          <StateBlock
            title="Pilot check-ins unavailable"
            description="The session ledger could not be loaded."
            tone="danger"
          />
        ) : (
          <CheckinTable items={checkins} />
        )}
      </Panel>
    </div>
  );
}
