import type { LucideIcon } from 'lucide-react';
import {
  AlertTriangle,
  FileText,
  FlaskConical,
  HeartPulse,
  History,
  ShieldAlert,
  Sparkles,
  Workflow,
} from 'lucide-react';

import type { DashboardDataStateMeta, TenantDataState } from './types';

export type GuidedEmptyStateModule =
  | 'business-health'
  | 'risk-drivers'
  | 'shock-simulator'
  | 'decision-scenarios'
  | 'reports'
  | 'decision-ledger'
  | 'snapshot-history';

export type GuidedEmptyStateKind = TenantDataState | 'no_simulation_run' | 'no_decisions' | 'no_history';

export interface EmptyStateAction {
  label: string;
  href: string;
}

export interface GuidedEmptyStateSpec {
  icon: LucideIcon;
  eyebrow: string;
  title: string;
  description: string;
  primaryAction?: EmptyStateAction;
  secondaryAction?: EmptyStateAction;
}

function stateReason(meta?: DashboardDataStateMeta | null, fallback?: string): string {
  return String(meta?.data_state_reason || meta?.data_state_next_action || fallback || '').trim();
}

export function resolveEmptyStateSpec(
  module: GuidedEmptyStateModule,
  kind: GuidedEmptyStateKind,
  meta?: DashboardDataStateMeta | null,
): GuidedEmptyStateSpec {
  if (kind === 'no_simulation_run') {
    return {
      icon: ShieldAlert,
      eyebrow: 'Shock Simulator',
      title: 'Run your first shock scenario',
      description:
        'Stress-test downside events like revenue decline, customer churn, or product collapse before they affect the business.',
      primaryAction: { label: 'Use sample questions', href: '/dashboard/ask-resilytics' },
      secondaryAction: { label: 'Open scenario workspace', href: '/dashboard/decision-scenarios' },
    };
  }

  if (kind === 'no_decisions') {
    if (module === 'decision-ledger') {
      return {
        icon: Workflow,
        eyebrow: 'Decision Ledger',
        title: 'No decisions have been tracked yet',
        description:
          'The ledger records strategy choices, recommendation confidence, and actual outcomes after a scenario or policy run.',
        primaryAction: { label: 'Create a decision scenario', href: '/dashboard/decision-scenarios' },
        secondaryAction: { label: 'Ask Resilytics', href: '/dashboard/ask-resilytics' },
      };
    }

    return {
      icon: FlaskConical,
      eyebrow: 'Decision Scenarios',
      title: 'No strategic scenarios have been generated yet',
      description:
        'Scenario comparison appears after you evaluate alternative growth, pricing, or mitigation paths against the current baseline.',
      primaryAction: { label: 'Open scenario workspace', href: '/dashboard/decision-scenarios' },
      secondaryAction: { label: 'Ask for a recommendation', href: '/dashboard/ask-resilytics' },
    };
  }

  if (kind === 'no_history') {
    if (module === 'snapshot-history') {
      return {
        icon: History,
        eyebrow: 'Snapshot History',
        title: 'No historical snapshots yet',
        description:
          'Historical comparison becomes useful after recurring snapshots are generated from real company data over time.',
        primaryAction: { label: 'Refresh data workspace', href: '/dashboard/data-upload' },
        secondaryAction: { label: 'Review dataset versions', href: '/dashboard/dataset-versions' },
      };
    }

    if (module === 'reports') {
      return {
        icon: FileText,
        eyebrow: 'Reports',
        title: 'No reporting history is available yet',
        description:
          'Executive reports become richer once the platform has snapshots, contribution trends, and at least one generated scenario to compare.',
        primaryAction: { label: 'Open Business Health', href: '/dashboard/business-health' },
        secondaryAction: { label: 'Create a scenario', href: '/dashboard/decision-scenarios' },
      };
    }

    if (module === 'risk-drivers') {
      return {
        icon: AlertTriangle,
        eyebrow: 'Risk Drivers',
        title: 'Risk history is still forming',
        description:
          'Driver trends and drift timelines need recurring revenue history before Resilytics can explain how risk is changing over time.',
        primaryAction: { label: 'Upload more history', href: '/dashboard/data-upload' },
        secondaryAction: { label: 'Use sample dataset', href: '/dashboard/onboarding' },
      };
    }

    return {
      icon: HeartPulse,
      eyebrow: 'Business Health',
      title: 'Health history is not available yet',
      description:
        'Trend evidence appears after the platform has enough snapshots to compare how durability and downside risk change over time.',
      primaryAction: { label: 'Refresh company data', href: '/dashboard/data-upload' },
      secondaryAction: { label: 'Open Risk Drivers', href: '/dashboard/risk-drivers' },
    };
  }

  switch (kind) {
    case 'no_data':
      return {
        icon:
          module === 'risk-drivers'
            ? AlertTriangle
            : module === 'shock-simulator'
              ? ShieldAlert
              : module === 'decision-scenarios'
                ? FlaskConical
                : module === 'reports'
                  ? FileText
                  : module === 'snapshot-history'
                    ? History
                    : HeartPulse,
        eyebrow:
          module === 'business-health'
            ? 'Business Health'
            : module === 'risk-drivers'
              ? 'Risk Drivers'
              : module === 'shock-simulator'
                ? 'Shock Simulator'
                : module === 'decision-scenarios'
                  ? 'Decision Scenarios'
                  : module === 'reports'
                    ? 'Reports'
                    : module === 'snapshot-history'
                      ? 'Snapshot History'
                      : 'Decision Ledger',
        title:
          module === 'reports'
            ? 'Reports need real company data first'
            : module === 'decision-ledger'
              ? 'No decision history is available yet'
              : 'No company dataset uploaded',
        description:
          stateReason(
            meta,
            module === 'shock-simulator'
              ? 'Shock analysis needs company data so downside events can be measured against a real baseline.'
              : module === 'decision-scenarios'
                ? 'Decision Scenarios compares strategy paths only after Resilytics has enough data to build a live business baseline.'
                : 'Upload or connect company data to unlock live executive intelligence.',
          ) || 'Upload or connect company data to unlock live executive intelligence.',
        primaryAction: { label: 'Upload or connect data', href: '/dashboard/onboarding' },
        secondaryAction: { label: 'Explore sample dataset', href: '/dashboard/onboarding' },
      };
    case 'insufficient_data':
      return {
        icon:
          module === 'risk-drivers'
            ? AlertTriangle
            : module === 'decision-scenarios'
              ? FlaskConical
              : module === 'reports'
                ? FileText
                : HeartPulse,
        eyebrow: 'Insufficient Data',
        title:
          module === 'risk-drivers'
            ? 'Risk analysis needs more historical depth'
            : module === 'decision-scenarios'
              ? 'Scenario intelligence needs more history'
              : 'There is not enough history to compute live intelligence',
        description:
          stateReason(
            meta,
            'Resilytics needs more dated revenue history before it can calculate reliable executive intelligence for this module.',
          ) || 'Resilytics needs more dated revenue history before it can calculate reliable executive intelligence for this module.',
        primaryAction: { label: 'Upload more historical data', href: '/dashboard/data-upload' },
        secondaryAction: { label: 'Review upload workflow', href: '/dashboard/onboarding' },
      };
    case 'sample_data':
      return {
        icon: Sparkles,
        eyebrow: 'Demo Intelligence',
        title: 'You are viewing sample dataset outputs',
        description:
          stateReason(
            meta,
            'These insights are generated from the built-in sample dataset so you can explore the Decision OS before connecting live company data.',
          ) || 'These insights are generated from the built-in sample dataset so you can explore the Decision OS before connecting live company data.',
        primaryAction: { label: 'Replace with company data', href: '/dashboard/onboarding' },
        secondaryAction: { label: 'Open data workspace', href: '/dashboard/data-upload' },
      };
    case 'stale_data':
      return {
        icon: AlertTriangle,
        eyebrow: 'Data Freshness',
        title: 'Company data needs to be refreshed',
        description:
          stateReason(
            meta,
            'These screens are holding older results. Refresh the data workspace before making live operating decisions from this output.',
          ) || 'These screens are holding older results. Refresh the data workspace before making live operating decisions from this output.',
        primaryAction: { label: 'Refresh company data', href: '/dashboard/data-upload' },
        secondaryAction: { label: 'Review dataset versions', href: '/dashboard/dataset-versions' },
      };
    case 'live_data':
    default:
      return {
        icon: HeartPulse,
        eyebrow: 'Data State',
        title: 'No guided empty state',
        description: 'This module is active.',
      };
  }
}
