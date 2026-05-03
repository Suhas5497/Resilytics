import { GuidedEmptyStatePanel } from './GuidedEmptyStatePanel';
import { resolveEmptyStateSpec, type GuidedEmptyStateModule } from '../../features/decisionos/emptyStates';
import type { DashboardDataStateMeta } from '../../features/decisionos/types';

interface DataStatePanelProps {
  meta: DashboardDataStateMeta | null | undefined;
  module?: GuidedEmptyStateModule;
  actionHref?: string;
  actionLabel?: string;
}
export function DataStatePanel({
  meta,
  module = 'business-health',
  actionHref = '/dashboard/onboarding',
  actionLabel,
}: DataStatePanelProps) {
  if (!meta?.data_state || meta.data_state === 'live_data') {
    return null;
  }

  const spec = resolveEmptyStateSpec(module, meta.data_state as Parameters<typeof resolveEmptyStateSpec>[1], meta);
  const metadata = [
    meta.daily_revenue_points !== undefined ? `${meta.daily_revenue_points} daily points` : null,
    meta.kpi_snapshot_count !== undefined ? `${meta.kpi_snapshot_count} snapshots` : null,
    meta.active_dataset_source_name ? `Source: ${meta.active_dataset_source_name}` : null,
  ].filter((value): value is string => Boolean(value));
  return (
    <GuidedEmptyStatePanel
      icon={spec.icon}
      eyebrow={spec.eyebrow}
      title={spec.title}
      description={spec.description}
      metadata={metadata}
      primaryAction={actionHref ? { label: actionLabel || spec.primaryAction?.label || 'Open onboarding', href: actionHref } : spec.primaryAction}
      secondaryAction={actionHref ? spec.secondaryAction : spec.secondaryAction}
    />
  );
}
