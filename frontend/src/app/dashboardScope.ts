import { useMemo } from 'react';

import { useIntelligenceContext } from './IntelligenceContext';

export interface DashboardScopeParams extends Record<string, string | number | boolean> {
  scope_company: string;
  scope_snapshot_index: number;
  scope_compare_to_last_snapshot: boolean;
  scope_multi_quarter_overlay: boolean;
}

function normalizeCompanyScope(value: string): string {
  return value.trim().toLowerCase().replace(/\s+/g, '-');
}

export function useDashboardScopeParams(): DashboardScopeParams {
  const { company, snapshotIndex, compareToLastSnapshot, multiQuarterOverlay } = useIntelligenceContext();

  return useMemo(
    () => ({
      scope_company: normalizeCompanyScope(company || 'current-tenant'),
      scope_snapshot_index: snapshotIndex,
      scope_compare_to_last_snapshot: compareToLastSnapshot,
      scope_multi_quarter_overlay: multiQuarterOverlay,
    }),
    [company, snapshotIndex, compareToLastSnapshot, multiQuarterOverlay],
  );
}

export function buildDashboardScopeKey(scope: DashboardScopeParams): string {
  return [
    scope.scope_company,
    scope.scope_snapshot_index,
    scope.scope_compare_to_last_snapshot ? 'cmp1' : 'cmp0',
    scope.scope_multi_quarter_overlay ? 'mqo1' : 'mqo0',
  ].join('|');
}
