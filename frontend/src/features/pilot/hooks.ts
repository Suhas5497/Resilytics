import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';

import { request } from '../../lib/api';

export interface PilotStageOption {
  value: string;
  label: string;
}

export interface PilotCheckin {
  id: number;
  participant_name: string;
  participant_identifier: string;
  session_label?: string | null;
  stage_reached: string;
  stage_label: string;
  core_flow_completed: boolean;
  time_to_value_minutes?: number | null;
  required_intervention: boolean;
  intervention_reason?: string | null;
  trust_verdict: 'yes' | 'mixed' | 'no' | string;
  took_real_decision: boolean;
  would_pay_today?: boolean | null;
  blockers: string[];
  notes?: string | null;
  launch_blocker: boolean;
  recorded_by_user_id?: number | null;
  created_at?: string | null;
}

export interface PilotReadinessSummary {
  company_id: number;
  program: {
    stage_options: PilotStageOption[];
    trust_verdicts: Array<{ value: string; label: string }>;
  };
  launch_gate: {
    target_design_partners: number;
    current_design_partners: number;
    remaining_design_partners: number;
    required_core_flow_without_intervention: number;
    current_core_flow_without_intervention: number;
    remaining_core_flow_without_intervention: number;
    required_real_decisions: number;
    current_real_decisions: number;
    remaining_real_decisions: number;
    passed: boolean;
    recommendation: string;
  };
  metrics: {
    sessions_logged: number;
    distinct_participants: number;
    median_time_to_value_minutes?: number | null;
    sessions_requiring_intervention: number;
    sessions_with_launch_blockers: number;
    participants_with_trust_yes: number;
    participants_would_pay_today: number;
    evaluated_decision_count: number;
  };
  stage_funnel: Array<{
    stage: string;
    label: string;
    participants: number;
  }>;
  workspace: {
    data_state?: string;
    data_state_reason?: string | null;
    active_dataset_version_label?: string | null;
    active_dataset_source_name?: string | null;
    active_dataset_trust_status?: string | null;
    active_dataset_decision_ready?: boolean | null;
  };
  recent_checkins: PilotCheckin[];
  recent_blockers: Array<{
    participant_name: string;
    stage_reached: string;
    stage_label: string;
    trust_verdict: string;
    blockers: string[];
    required_intervention: boolean;
    notes?: string | null;
    created_at?: string | null;
  }>;
}

export interface PilotCheckinListResponse {
  company_id: number;
  items: PilotCheckin[];
}

export interface RecordPilotCheckinPayload {
  participant_name: string;
  participant_id?: string;
  session_label?: string;
  stage_reached: string;
  core_flow_completed: boolean;
  time_to_value_minutes?: number;
  required_intervention: boolean;
  intervention_reason?: string;
  trust_verdict: string;
  took_real_decision: boolean;
  would_pay_today?: boolean;
  blockers?: string[];
  notes?: string;
}

export function usePilotReadiness(enabled = true) {
  return useQuery({
    queryKey: ['pilot-readiness'],
    queryFn: () => request<PilotReadinessSummary>('/api/v2/pilot/readiness'),
    enabled,
    staleTime: 15_000,
  });
}

export function usePilotCheckins(limit = 25, enabled = true) {
  return useQuery({
    queryKey: ['pilot-checkins', limit],
    queryFn: () => request<PilotCheckinListResponse>(`/api/v2/pilot/check-ins?limit=${limit}`),
    enabled,
    staleTime: 10_000,
  });
}

export function useRecordPilotCheckin() {
  const queryClient = useQueryClient();

  return useMutation({
    mutationFn: (payload: RecordPilotCheckinPayload) =>
      request<{ message: string; checkin: PilotCheckin }>('/api/v2/pilot/check-ins', {
        method: 'POST',
        data: payload,
      }),
    onSuccess: async () => {
      await Promise.all([
        queryClient.invalidateQueries({ queryKey: ['pilot-readiness'] }),
        queryClient.invalidateQueries({ queryKey: ['pilot-checkins'] }),
      ]);
    },
  });
}
