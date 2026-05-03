import { useMemo } from 'react';
import { Navigate, useNavigate } from 'react-router-dom';
import { ArrowRight, ShieldCheck } from 'lucide-react';

import { CompletionBanner } from '../../components/common/CompletionBanner';
import { Panel } from '../../components/common/Panel';
import { StateBlock } from '../../components/common/StateBlock';
import { DecisionOSLayout } from '../../components/layout/DecisionOSLayout';
import { WorkflowStageRail } from '../../components/onboarding/WorkflowStageRail';
import { DocumentContextStrip } from '../../components/reporting/DocumentContextStrip';
import { clearActivationPayload, readActivationPayload } from '../../features/onboarding/activationStorage';
import { useWorkspaceStatus } from '../../features/onboarding/hooks';

const PIPELINE_STEPS = [
  {
    label: 'Dataset parsed',
    status: 'done' as const,
    description: 'The raw upload was normalized and prepared for modeling.',
  },
  {
    label: 'Schema mapped',
    status: 'done' as const,
    description: 'Detected source columns were aligned to the canonical Resilytics model.',
  },
  {
    label: 'Canonical data model built',
    status: 'done' as const,
    description: 'The shared business structure is now ready for downstream analysis.',
  },
  {
    label: 'Intelligence engine initialized',
    status: 'done' as const,
    description: 'Business Health, risk, and scenario workflows are now unlocked for this tenant.',
  },
];

const UNLOCKED_CAPABILITIES = [
  'Analyze Business Health',
  'Identify Risk Drivers',
  'Simulate economic or market shocks',
  'Evaluate strategic scenarios',
];

function formatDate(value?: string | null): string {
  if (!value) {
    return 'Unavailable';
  }
  const parsed = new Date(value);
  return Number.isNaN(parsed.getTime()) ? value : parsed.toLocaleDateString();
}

function formatCount(value?: number | null): string {
  if (value === null || value === undefined) {
    return '-';
  }
  return value.toLocaleString();
}

export function ActivationPage() {
  const navigate = useNavigate();
  const activationPayload = useMemo(() => readActivationPayload(), []);
  const workspaceStatus = useWorkspaceStatus(!activationPayload);
  const resolvedWorkspaceStatus = activationPayload?.workspace_status || workspaceStatus.data || null;
  const workspaceTransition = activationPayload?.workspace_transition || null;

  const openDestination = (path: string) => {
    clearActivationPayload();
    navigate(path, { replace: true });
  };

  if (!activationPayload) {
    if (workspaceStatus.isLoading) {
      return <StateBlock title="Preparing activation" description="Checking whether the tenant model is already ready." tone="loading" />;
    }

    if (workspaceStatus.data?.has_data) {
      return <Navigate to="/dashboard/business-health" replace />;
    }

    return <Navigate to="/dashboard/onboarding" replace />;
  }

  const datasetSummary = activationPayload.dataset_summary || null;
  const dateRange = datasetSummary?.date_range
    ? `${formatDate(datasetSummary.date_range.start)} - ${formatDate(datasetSummary.date_range.end)}`
    : 'Unavailable';
  const mappedFields = datasetSummary?.mapped_fields?.length
    ? datasetSummary.mapped_fields
    : datasetSummary?.key_fields || [];
  const entityCounts = datasetSummary?.entity_counts || null;
  const liveCoverageSummary =
    resolvedWorkspaceStatus?.data_coverage_days && resolvedWorkspaceStatus.latest_daily_revenue_date
      ? `${resolvedWorkspaceStatus.data_coverage_days} days through ${formatDate(resolvedWorkspaceStatus.latest_daily_revenue_date)}`
      : dateRange;
  const activationDescription =
    workspaceTransition?.message ||
    'The upload is complete and Resilytics has finished translating the dataset into a decision-ready company workspace.';
  const readinessMessage =
    resolvedWorkspaceStatus?.data_state === 'insufficient_data' || !resolvedWorkspaceStatus?.active_dataset_decision_ready
      ? 'Initial live insights are available, but additional history is still recommended before relying on full forecasting and scenario confidence.'
      : 'This workspace is now ready for live executive analysis, risk diagnosis, and decision simulation.';

  return (
    <DecisionOSLayout
      className="briefing-document"
      eyebrow="Activation Complete"
      title="Your company intelligence model is ready"
      subtitle="Resilytics has finished processing the uploaded dataset. Review what was modeled, confirm what capabilities are now unlocked, and then enter the Decision OS."
      executiveQuestion="What is now ready for decision intelligence?"
      keyVerdict={`${activationPayload.dataset_version_label || 'The uploaded dataset'} is fully modeled and ready for executive analysis.`}
      whyItMatters="This is the point where raw operational data becomes a structured company model that can power health diagnostics, structural risk analysis, shock simulation, and strategic decision workflows."
      recommendedAction="Open Business Health first, then move into Risk Drivers to understand why the current posture looks the way it does."
      workflowActions={[
        {
          label: 'Open Business Health',
          path: '/dashboard/business-health',
          description: 'Start with the current operating verdict and executive baseline.',
          tone: 'primary',
        },
        {
          label: 'Explore Risk Drivers',
          path: '/dashboard/risk-drivers',
          description: 'Trace the structural reasons shaping the company outlook.',
        },
      ]}
      actions={
        <div className="export-omit flex flex-wrap gap-2">
          <button
            type="button"
            onClick={() => openDestination('/dashboard/risk-drivers')}
            className="rounded-lg border border-slate-700 px-4 py-2 text-sm font-semibold text-slate-200 transition hover:border-slate-500"
          >
            Explore Risk Drivers
          </button>
          <button
            type="button"
            onClick={() => openDestination('/dashboard/business-health')}
            className="inline-flex items-center gap-2 rounded-lg bg-teal-600 px-4 py-2 text-sm font-semibold text-white transition hover:bg-teal-500"
          >
            Open Business Health
            <ArrowRight size={16} />
          </button>
        </div>
      }
    >
      <DocumentContextStrip
        title="Activation Briefing"
        subtitle="A concise activation record showing when this workspace became decision-ready and what capabilities are now unlocked."
        items={[
          { label: 'Workspace', value: resolvedWorkspaceStatus?.company_name || 'Current tenant' },
          { label: 'Generated', value: new Date().toLocaleString() },
          { label: 'Dataset', value: activationPayload.file_name || activationPayload.dataset_version_label || 'Uploaded dataset' },
          { label: 'Status', value: resolvedWorkspaceStatus?.data_state === 'insufficient_data' ? 'Live data - limited readiness' : 'Live model ready' },
        ]}
      />

      <CompletionBanner
        title={workspaceTransition?.replaced_sample_workspace ? 'Sample workspace replaced' : 'Company model activated'}
        description={activationDescription}
        actions={
          <div className="export-omit flex flex-wrap gap-2">
            <button
              type="button"
              onClick={() => openDestination('/dashboard/risk-drivers')}
              className="rounded-lg border border-emerald-400/35 px-4 py-2 text-sm font-semibold text-emerald-50 transition hover:border-emerald-300/60"
            >
              Explore Risk Drivers
            </button>
            <button
              type="button"
              onClick={() => openDestination('/dashboard/business-health')}
              className="inline-flex items-center gap-2 rounded-lg bg-emerald-500 px-4 py-2 text-sm font-semibold text-slate-950 transition hover:bg-emerald-400"
            >
              Open Business Health
              <ArrowRight size={16} />
            </button>
          </div>
        }
      />

      {workspaceTransition?.replaced_sample_workspace ? (
        <Panel title="Trust Upgrade Confirmed" subtitle="Resilytics is no longer using demo intelligence for this workspace.">
          <div className="grid gap-4 xl:grid-cols-[1.05fr_0.95fr]">
            <div className="rounded-2xl border border-emerald-500/25 bg-emerald-500/10 p-4 text-sm leading-7 text-slate-100">
              {workspaceTransition.message}
            </div>
            <div className="grid gap-3 sm:grid-cols-2">
              <div className="rounded-2xl border border-slate-800 bg-slate-950/60 p-4">
                <p className="text-xs uppercase tracking-[0.12em] text-slate-500">Previous mode</p>
                <p className="mt-2 text-sm font-semibold text-slate-100">
                  {workspaceTransition.previous_dataset_label || workspaceTransition.from_data_state.replace(/_/g, ' ')}
                </p>
              </div>
              <div className="rounded-2xl border border-slate-800 bg-slate-950/60 p-4">
                <p className="text-xs uppercase tracking-[0.12em] text-slate-500">Current mode</p>
                <p className="mt-2 text-sm font-semibold text-slate-100">
                  {resolvedWorkspaceStatus?.active_dataset_version_label || workspaceTransition.current_dataset_label || 'Live company data'}
                </p>
              </div>
            </div>
          </div>
        </Panel>
      ) : null}

      <Panel
        title="Dataset Modeling Summary"
        subtitle="The uploaded source has been transformed into the canonical model used throughout the Decision OS."
      >
        <div className="grid gap-4 xl:grid-cols-[1.1fr_0.9fr]">
          <div className="grid gap-3 sm:grid-cols-2 xl:grid-cols-3">
            <div className="rounded-2xl border border-slate-800 bg-slate-950/60 p-4">
              <p className="text-xs uppercase tracking-[0.12em] text-slate-500">Dataset Source</p>
              <p className="mt-2 text-sm font-semibold text-slate-100">
                {activationPayload.file_name || activationPayload.dataset_version_label || 'Uploaded dataset'}
              </p>
            </div>
            <div className="rounded-2xl border border-slate-800 bg-slate-950/60 p-4">
              <p className="text-xs uppercase tracking-[0.12em] text-slate-500">Rows Ingested</p>
              <p className="mt-2 text-lg font-semibold text-slate-100">
                {formatCount(datasetSummary?.row_count ?? activationPayload.rows_received)}
              </p>
            </div>
            <div className="rounded-2xl border border-slate-800 bg-slate-950/60 p-4">
              <p className="text-xs uppercase tracking-[0.12em] text-slate-500">Date Range Modeled</p>
              <p className="mt-2 text-sm font-semibold text-slate-100">{dateRange}</p>
            </div>
            <div className="rounded-2xl border border-slate-800 bg-slate-950/60 p-4">
              <p className="text-xs uppercase tracking-[0.12em] text-slate-500">Live Coverage</p>
              <p className="mt-2 text-sm font-semibold text-slate-100">{liveCoverageSummary}</p>
            </div>
            <div className="rounded-2xl border border-slate-800 bg-slate-950/60 p-4">
              <p className="text-xs uppercase tracking-[0.12em] text-slate-500">Mapped Fields</p>
              <p className="mt-2 text-lg font-semibold text-slate-100">{formatCount(mappedFields.length)}</p>
            </div>
            <div className="rounded-2xl border border-slate-800 bg-slate-950/60 p-4">
              <p className="text-xs uppercase tracking-[0.12em] text-slate-500">Products</p>
              <p className="mt-2 text-lg font-semibold text-slate-100">{formatCount(entityCounts?.products)}</p>
            </div>
            <div className="rounded-2xl border border-slate-800 bg-slate-950/60 p-4">
              <p className="text-xs uppercase tracking-[0.12em] text-slate-500">Customers</p>
              <p className="mt-2 text-lg font-semibold text-slate-100">{formatCount(entityCounts?.customers)}</p>
            </div>
            <div className="rounded-2xl border border-slate-800 bg-slate-950/60 p-4">
              <p className="text-xs uppercase tracking-[0.12em] text-slate-500">Last ingestion</p>
              <p className="mt-2 text-sm font-semibold text-slate-100">
                {formatDate(resolvedWorkspaceStatus?.active_dataset_activated_at || resolvedWorkspaceStatus?.active_dataset_created_at)}
              </p>
            </div>
          </div>

          <div className="rounded-2xl border border-slate-800 bg-slate-950/60 p-5">
            <p className="text-xs uppercase tracking-[0.12em] text-slate-500">Key Mapped Fields</p>
            {mappedFields.length ? (
              <div className="mt-4 flex flex-wrap gap-2">
                {mappedFields.map((field) => (
                  <span
                    key={field}
                    className="rounded-full border border-teal-500/25 bg-teal-500/10 px-3 py-1 text-xs font-semibold text-teal-100"
                  >
                    {field}
                  </span>
                ))}
              </div>
            ) : (
              <p className="mt-4 text-sm text-slate-400">
                Canonical mappings were applied, but the field summary is unavailable for this dataset.
              </p>
            )}
          </div>
        </div>
      </Panel>

      <section className="grid gap-6 xl:grid-cols-[0.95fr_1.05fr]">
        <Panel title="Pipeline Completed" subtitle="What Resilytics finished before opening the executive workspace">
          <WorkflowStageRail
            compact
            steps={PIPELINE_STEPS}
          />
        </Panel>

        <Panel title="Intelligence Ready" subtitle="What the platform can now do with this company model">
          <div className="space-y-4">
            <div className="rounded-2xl border border-teal-500/20 bg-teal-500/10 p-4 text-sm leading-7 text-slate-100">
              {readinessMessage}
            </div>
            <div className="grid gap-3 sm:grid-cols-2">
              {UNLOCKED_CAPABILITIES.map((capability) => (
                <div
                  key={capability}
                  className="flex items-start gap-3 rounded-2xl border border-slate-800 bg-slate-950/60 p-4"
                >
                  <ShieldCheck size={18} className="mt-0.5 text-teal-300" />
                  <p className="text-sm text-slate-200">{capability}</p>
                </div>
              ))}
            </div>
          </div>
        </Panel>
      </section>
    </DecisionOSLayout>
  );
}

