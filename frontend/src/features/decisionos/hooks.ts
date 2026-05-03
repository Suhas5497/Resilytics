import { useMutation, useQuery } from '@tanstack/react-query';

import { buildDashboardScopeKey, useDashboardScopeParams } from '../../app/dashboardScope';
import { getDashboardSection, request } from '../../lib/api';
import type {
  AskResilyticsRequest,
  AskResilyticsResponse,
  AsyncJobResult,
  AsyncJobSubmission,
  DecisionsPayload,
  RiskDriversPayload,
  DriftMonitorPayload,
  ExecutivePayload,
  ScenarioRunResult,
  ShockResult,
  ShockScenarioRequest,
  SimulationPayload,
} from './types';

function useScopedDashboard() {
  const scopeParams = useDashboardScopeParams();
  const scopeKey = buildDashboardScopeKey(scopeParams);
  return { scopeParams, scopeKey };
}

const DASHBOARD_QUERY_OPTIONS = {
  staleTime: 30_000,
  refetchOnWindowFocus: false,
  placeholderData: <T,>(previousData: T | undefined) => previousData,
} as const;

export function useBusinessHealth() {
  const { scopeParams, scopeKey } = useScopedDashboard();

  const executiveQuery = useQuery({
    queryKey: ['decisionos', 'business-health', 'executive', scopeKey],
    queryFn: () => getDashboardSection<ExecutivePayload>('executive', scopeParams),
    ...DASHBOARD_QUERY_OPTIONS,
  });

  const decisionsQuery = useQuery({
    queryKey: ['decisionos', 'business-health', 'decisions', scopeKey],
    queryFn: () => getDashboardSection<DecisionsPayload>('decisions', scopeParams),
    ...DASHBOARD_QUERY_OPTIONS,
  });

  return {
    scopeParams,
    executiveQuery,
    decisionsQuery,
    executive: executiveQuery.data,
    decisions: decisionsQuery.data,
    isLoading: executiveQuery.isLoading || decisionsQuery.isLoading,
    isError: executiveQuery.isError || decisionsQuery.isError,
  };
}

export function useRiskDrivers() {
  const { scopeParams, scopeKey } = useScopedDashboard();

  const executiveQuery = useQuery({
    queryKey: ['decisionos', 'risk-drivers', 'executive', scopeKey],
    queryFn: () => getDashboardSection<ExecutivePayload>('executive', scopeParams),
    ...DASHBOARD_QUERY_OPTIONS,
  });

  const riskQuery = useQuery({
    queryKey: ['decisionos', 'risk-drivers', 'risk', scopeKey],
    queryFn: () => getDashboardSection<RiskDriversPayload>('risk', scopeParams),
    ...DASHBOARD_QUERY_OPTIONS,
  });

  const driftQuery = useQuery({
    queryKey: ['decisionos', 'risk-drivers', 'drift', scopeKey],
    queryFn: () => getDashboardSection<DriftMonitorPayload>('drift', scopeParams),
    ...DASHBOARD_QUERY_OPTIONS,
  });

  return {
    scopeParams,
    executiveQuery,
    riskQuery,
    driftQuery,
    executive: executiveQuery.data,
    risk: riskQuery.data,
    drift: driftQuery.data,
    isLoading: executiveQuery.isLoading || riskQuery.isLoading || driftQuery.isLoading,
    isError: executiveQuery.isError || riskQuery.isError || driftQuery.isError,
  };
}

export function useDecisionScenarios() {
  const { scopeParams, scopeKey } = useScopedDashboard();

  const simulationQuery = useQuery({
    queryKey: ['decisionos', 'decision-scenarios', 'simulation', scopeKey],
    queryFn: () => getDashboardSection<SimulationPayload>('simulation', scopeParams),
    ...DASHBOARD_QUERY_OPTIONS,
  });

  const decisionsQuery = useQuery({
    queryKey: ['decisionos', 'decision-scenarios', 'decisions', scopeKey],
    queryFn: () => getDashboardSection<DecisionsPayload>('decisions', scopeParams),
    ...DASHBOARD_QUERY_OPTIONS,
  });

  return {
    scopeParams,
    simulationQuery,
    decisionsQuery,
    simulation: simulationQuery.data,
    decisions: decisionsQuery.data,
    isLoading: simulationQuery.isLoading || decisionsQuery.isLoading,
    isError: simulationQuery.isError || decisionsQuery.isError,
  };
}

export function useShockSimulation() {
  return useMutation({
    mutationFn: (payload: ShockScenarioRequest) =>
      request<AsyncJobSubmission>('/api/v2/shocks/scenarios', {
        method: 'POST',
        data: payload,
      }),
  });
}

export function useAskResilytics() {
  return useMutation({
    mutationFn: (payload: AskResilyticsRequest) =>
      request<AskResilyticsResponse>('/api/v2/assistant/ask-resilytics', {
        method: 'POST',
        data: payload,
      }),
  });
}

export function useAsyncScenarioResult(jobId: string | null, enabled = true) {
  return useAsyncJobResult<ScenarioRunResult>(jobId, enabled);
}

export function useAsyncShockResult(jobId: string | null, enabled = true) {
  return useAsyncJobResult<ShockResult>(jobId, enabled);
}

export function useAsyncJobResult<T>(jobId: string | null, enabled = true) {
  return useQuery({
    queryKey: ['decisionos', 'jobs', jobId],
    enabled: Boolean(jobId) && enabled,
    queryFn: () => request<AsyncJobResult<T>>(`/api/v2/jobs/${jobId}/result`),
    refetchOnWindowFocus: false,
    refetchInterval: (query) => {
      if (!jobId || !enabled) {
        return false;
      }
      const status = String((query.state.data as AsyncJobResult<T> | undefined)?.status || '').toLowerCase();
      if (status === 'completed' || status === 'failed' || status === 'cancelled') {
        return false;
      }
      return 2000;
    },
  });
}
