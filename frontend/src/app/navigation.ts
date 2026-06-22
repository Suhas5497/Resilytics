import {
  AlertTriangle,
  Bell,
  Bot,
  Compass,
  CreditCard,
  Database,
  FileText,
  FlaskConical,
  Gauge,
  HeartPulse,
  History,
  Layers3,
  LineChart,
  Settings2,
  ShieldAlert,
  ShieldCheck,
  UploadCloud,
  Workflow,
  type LucideIcon,
} from 'lucide-react';

import type { AccessPolicy, ProductPersona } from '../auth/access';

export interface NavItem {
  key: string;
  label: string;
  path: string;
  icon: LucideIcon;
  badge?: string;
}

export interface NavSection {
  key: string;
  label: string;
  description: string;
  items: NavItem[];
}

export interface WorkspaceNavigationState {
  has_data?: boolean;
  data_state?: string;
}

export const ONBOARDING_ITEM: NavItem = {
  key: 'onboarding',
  label: 'Get Started',
  path: '/dashboard/onboarding',
  icon: Compass,
};

const ACTIVATION_ITEM: NavItem = {
  key: 'activation',
  label: 'Activation Complete',
  path: '/dashboard/activation',
  icon: ShieldCheck,
};

const DECISION_OS_ITEMS: NavItem[] = [
  {
    key: 'business-health',
    label: 'Business Health',
    path: '/dashboard/business-health',
    icon: HeartPulse,
  },
  {
    key: 'risk-drivers',
    label: 'Risk Drivers',
    path: '/dashboard/risk-drivers',
    icon: AlertTriangle,
  },
  {
    key: 'shock-simulator',
    label: 'Shock Simulator',
    path: '/dashboard/shock-simulator',
    icon: ShieldAlert,
  },
  {
    key: 'decision-scenarios',
    label: 'Decision Scenarios',
    path: '/dashboard/decision-scenarios',
    icon: FlaskConical,
  },
  {
    key: 'ask-resilytics',
    label: 'Ask Resilytics',
    path: '/dashboard/ask-resilytics',
    icon: Bot,
  },
];

const REPORTING_ITEMS: NavItem[] = [
  {
    key: 'reports',
    label: 'Reports',
    path: '/dashboard/reports',
    icon: FileText,
  },
  {
    key: 'decisions',
    label: 'Decision Ledger',
    path: '/dashboard/decisions',
    icon: Workflow,
  },
];

const DATA_ITEMS: NavItem[] = [
  {
    key: 'data-upload',
    label: 'Data Upload',
    path: '/dashboard/data-upload',
    icon: UploadCloud,
  },
  {
    key: 'snapshot-history',
    label: 'Snapshot History',
    path: '/dashboard/snapshot-history',
    icon: History,
  },
  {
    key: 'dataset-versions',
    label: 'Dataset Versions',
    path: '/dashboard/dataset-versions',
    icon: Database,
  },
  {
    key: 'drift-monitoring',
    label: 'Drift Monitoring',
    path: '/dashboard/drift-monitoring',
    icon: Gauge,
  },
];

const ADMINISTRATION_ITEMS: NavItem[] = [
  {
    key: 'model-governance',
    label: 'Model Governance',
    path: '/dashboard/model-governance',
    icon: Layers3,
  },
  {
    key: 'pilot-readiness',
    label: 'Pilot Readiness',
    path: '/dashboard/pilot-readiness',
    icon: FlaskConical,
  },
  {
    key: 'alerts',
    label: 'Alerts',
    path: '/dashboard/alerts',
    icon: Bell,
  },
  {
    key: 'operations',
    label: 'Operations',
    path: '/dashboard/operations',
    icon: Settings2,
  },
  {
    key: 'subscription',
    label: 'Subscription',
    path: '/dashboard/subscription',
    icon: CreditCard,
  },
];

export function buildNavSections(
  workspace?: WorkspaceNavigationState | null,
  accessPolicy?: AccessPolicy | null,
  viewPersona: ProductPersona = accessPolicy?.persona ?? 'executive',
): NavSection[] {
  const sections: NavSection[] = [];
  const needsOnboarding = !workspace?.has_data;

  if (needsOnboarding) {
    return [
      {
      key: 'setup',
      label: 'Start Here',
      description: 'Connect real data before executive intelligence and governance controls open',
      items: [{ ...ONBOARDING_ITEM, badge: 'Required' }],
      },
    ];
  }

  if (viewPersona === 'executive') {
    sections.push(
      {
        key: 'decision-os',
        label: 'Decision OS',
        description: 'Primary executive workflow from health to action',
        items: DECISION_OS_ITEMS,
      },
      {
        key: 'analytics',
        label: 'Analytics',
        description: 'Board-ready reporting and executive review',
        items: REPORTING_ITEMS.filter((item) => item.key === 'reports'),
      },
    );
  }

  if (viewPersona === 'analyst' && accessPolicy?.canAccessAnalystTools) {
    sections.push(
      {
        key: 'decision-os',
        label: 'Decision OS',
        description: 'Value-first workflow from health signals to action',
        items: DECISION_OS_ITEMS,
      },
      {
        key: 'platform',
        label: 'Platform',
        description: 'Data onboarding, versioning, and monitoring workflows',
        items: DATA_ITEMS,
      },
      {
        key: 'analytics',
        label: 'Analytics',
        description: 'Reporting and decision-review surfaces',
        items: REPORTING_ITEMS,
      },
    );
  }

  if (viewPersona === 'admin' && accessPolicy?.canAccessAdministration) {
    sections.push(
      {
        key: 'decision-os',
        label: 'Decision OS',
        description: 'Executive value surface that should stay visible before admin tooling',
        items: DECISION_OS_ITEMS,
      },
      {
        key: 'analytics',
        label: 'Analytics',
        description: 'Board-ready reporting and decision review surfaces',
        items: REPORTING_ITEMS,
      },
      {
        key: 'platform',
        label: 'Platform',
        description: 'Ingestion, lineage, and operational data controls',
        items: accessPolicy.canAccessAnalystTools ? DATA_ITEMS : [],
      },
      {
        key: 'administration',
        label: 'Administration',
        description: 'Governance, operations, alerting, and subscription controls',
        items: ADMINISTRATION_ITEMS,
      },
    );
  }

  return sections.filter((section) => section.items.length > 0);
}

const SUPPORT_ITEMS: NavItem[] = [
  {
    key: 'summary',
    label: 'Executive Summary',
    path: '/dashboard/summary',
    icon: ShieldCheck,
  },
  {
    key: 'overview',
    label: 'Analytics Overview',
    path: '/dashboard/overview',
    icon: LineChart,
  },
];

// Reachable via the topbar settings icon rather than the persona-scoped sidebar,
// but still registered here so the topbar title/section resolve correctly.
const SETTINGS_ITEM: NavItem = {
  key: 'settings',
  label: 'Settings',
  path: '/dashboard/settings',
  icon: Settings2,
};

export const NAV_ITEMS: NavItem[] = [
  ONBOARDING_ITEM,
  ACTIVATION_ITEM,
  ...DECISION_OS_ITEMS,
  ...REPORTING_ITEMS,
  ...DATA_ITEMS,
  ...ADMINISTRATION_ITEMS,
  ...SUPPORT_ITEMS,
  SETTINGS_ITEM,
];

export interface NavContext {
  item: NavItem | null;
  sectionLabel: string;
}

const CANONICAL_SECTION_LABELS = new Map<string, string>([
  ...DECISION_OS_ITEMS.map((item) => [item.key, 'Decision OS'] as const),
  ...REPORTING_ITEMS.map((item) => [item.key, 'Analytics'] as const),
  ...DATA_ITEMS.map((item) => [item.key, 'Platform'] as const),
  ...ADMINISTRATION_ITEMS.map((item) => [item.key, 'Administration'] as const),
  [SETTINGS_ITEM.key, 'Account'],
  ...SUPPORT_ITEMS.map((item) => [item.key, 'Analytics'] as const),
  [ONBOARDING_ITEM.key, 'Start Here'],
  [ACTIVATION_ITEM.key, 'Start Here'],
]);

export function resolveNavContext(
  pathname: string,
  workspace?: WorkspaceNavigationState | null,
  accessPolicy?: AccessPolicy | null,
  viewPersona: ProductPersona = accessPolicy?.persona ?? 'executive',
): NavContext {
  const sections = buildNavSections(workspace, accessPolicy, viewPersona);
  for (const section of sections) {
    const item = section.items.find((candidate) => pathname.startsWith(candidate.path));
    if (item) {
      return {
        item,
        sectionLabel: section.label,
      };
    }
  }

  const supportItem = SUPPORT_ITEMS.find((candidate) => pathname.startsWith(candidate.path));
  if (supportItem) {
    return {
      item: supportItem,
      sectionLabel: 'Analytics',
    };
  }

  const fallbackItem = NAV_ITEMS.find((candidate) => pathname.startsWith(candidate.path));
  if (fallbackItem) {
    return {
      item: fallbackItem,
      sectionLabel: CANONICAL_SECTION_LABELS.get(fallbackItem.key) || 'Decision OS',
    };
  }

  return {
    item: null,
    sectionLabel: viewPersona === 'admin' ? 'Administration' : viewPersona === 'analyst' ? 'Platform' : 'Decision OS',
  };
}
