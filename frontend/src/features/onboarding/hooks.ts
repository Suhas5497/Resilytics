import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';

import { request } from '../../lib/api';

export interface WorkspaceStatus {
  company_id: number;
  company_name: string;
  completed_fields: Record<string, boolean>;
  completion_percent: number;
  is_onboarding_completed: boolean;
  has_data: boolean;
  data_state: 'no_data' | 'insufficient_data' | 'sample_data' | 'live_data' | 'stale_data' | string;
  data_origin?: 'live' | 'sample' | 'none' | string;
  data_state_reason?: string;
  data_state_next_action?: string;
  has_sufficient_data?: boolean;
  data_coverage_days?: number | null;
  latest_daily_revenue_date?: string | null;
  latest_snapshot_date?: string | null;
  dataset_version_count: number;
  sales_row_count: number;
  active_dataset_version_id: number | null;
  active_dataset_version_label: string | null;
  active_dataset_source_name: string | null;
  active_dataset_created_at?: string | null;
  active_dataset_activated_at?: string | null;
  active_dataset_trust_status?: string | null;
  active_dataset_decision_ready?: boolean | null;
  sample_dataset_available: boolean;
  recommended_route: string;
  decision_os_destination: string;
  onboarding_destination: string;
}

export interface WorkspaceTransition {
  from_data_state: string;
  to_data_state: string;
  replaced_sample_workspace: boolean;
  activated_live_workspace: boolean;
  previous_dataset_label?: string | null;
  previous_source_name?: string | null;
  current_dataset_label?: string | null;
  current_source_name?: string | null;
  message?: string | null;
  decision_ready?: boolean;
  trust_status?: string | null;
}

export interface ConnectorCatalogItem {
  key: string;
  label: string;
}

export interface ConnectorTemplateField {
  candidates?: string[];
  expression?: string;
  default?: unknown;
}

export interface ConnectorTemplate {
  source_object?: string;
  auth?: {
    mode?: string;
    label?: string;
    supports_refresh?: boolean;
    required_scopes?: string[];
    long_lived_token?: boolean;
  };
  mapping?: Record<string, ConnectorTemplateField>;
}

export interface ConnectorCatalogResponse {
  company_id: number;
  model_version: string;
  connectors: ConnectorCatalogItem[];
  templates: Record<string, ConnectorTemplate>;
}

export interface ConnectorAutoOnboardResponse {
  company_id: number;
  connector: {
    id: number;
    connector_type: string;
    display_name: string;
    status: string;
  };
  schema_detected?: {
    row_count?: number;
    columns?: string[];
    dtypes?: Record<string, string>;
  } | null;
  auto_schema_detection?: {
    auto_mapping?: Record<string, unknown>;
    mapping_confidence?: Record<string, number>;
    review_required?: string[];
  } | null;
  ingestion_job?: {
    job_id?: string;
    status?: string;
    queue_name?: string | null;
    urls?: {
      status?: string;
      result?: string;
    } | null;
    error?: string | null;
    attempts?: number | null;
    created_at?: string | null;
    started_at?: string | null;
    completed_at?: string | null;
  } | null;
  onboarding_status?: string;
  connector_status?: ConnectorOnboardingStatusResponse | null;
}

export interface ConnectorOAuthStartResponse {
  company_id: number;
  connector: {
    id: number;
    connector_type: string;
    display_name: string;
    status: string;
  };
  authorization_url: string;
  oauth_state?: {
    provider?: string;
    expires_at?: string | null;
    callback_url?: string | null;
    frontend_return_url?: string | null;
  } | null;
  connector_status?: ConnectorOnboardingStatusResponse | null;
}

export type ConnectorOAuthProvider = 'salesforce' | 'hubspot' | 'quickbooks';

export type ConnectorLifecycleState =
  | 'NOT_CONNECTED'
  | 'CONFIGURING'
  | 'VALIDATING'
  | 'SYNCING'
  | 'SYNC_COMPLETE'
  | 'SYNC_FAILED'
  | 'RETRYING'
  | 'DISCONNECTED'
  | string;

export interface ConnectorSyncProgressStage {
  label: string;
  description: string;
  status: 'pending' | 'active' | 'done' | 'failed' | string;
}

export interface ConnectorRecoveryAction {
  kind: string;
  label: string;
}

export interface ConnectorErrorDetail {
  code?: string;
  title?: string;
  message?: string;
  stage?: string;
  stage_label?: string;
  recoverable?: boolean;
  auto_retrying?: boolean;
  retries_remaining?: number;
  trace_id?: string;
  connector_type?: string;
  connector_label?: string;
  actions?: ConnectorRecoveryAction[];
}

export interface ConnectorOnboardingStatusResponse {
  company_id: number;
  connector: {
    id: number;
    company_id: number;
    connector_type: string;
    display_name: string;
    status: string;
    has_encrypted_credentials?: boolean;
    metadata?: Record<string, unknown>;
    last_tested_at?: string | null;
    created_at?: string | null;
    updated_at?: string | null;
  } | null;
  lifecycle_state: ConnectorLifecycleState;
  lifecycle_label: string;
  auth_status?: {
    mode?: string;
    label?: string;
    supports_refresh?: boolean;
    required_scopes?: string[];
    granted_scopes?: string[];
    missing_scopes?: string[];
    scope_status?: string;
    connection_state?: string;
    token_status?: string;
    token_expires_at?: string | null;
    refresh_available?: boolean;
    connected_at?: string | null;
    last_refreshed_at?: string | null;
    proof_summary?: string | null;
    reauth_required?: boolean;
    next_action?: string | null;
  } | null;
  source_health?: {
    connection_status?: string | null;
    last_successful_sync_at?: string | null;
    last_sync_attempt_result?: string | null;
    last_error_message?: string | null;
    last_failure_at?: string | null;
    last_failure_reason?: string | null;
    trace_id?: string | null;
    error?: ConnectorErrorDetail | null;
    recovery_actions?: ConnectorRecoveryAction[];
    last_tested_at?: string | null;
    rows_processed_24h?: number | null;
  } | null;
  sync_progress?: {
    active_stage?: number;
    stages?: ConnectorSyncProgressStage[];
  } | null;
  ingestion_job?: {
    job_id?: string;
    status?: string;
    queue_name?: string | null;
    urls?: {
      status?: string;
      result?: string;
    } | null;
    error?: string | null;
    attempts?: number | null;
    created_at?: string | null;
    started_at?: string | null;
    completed_at?: string | null;
  } | null;
  sync_history?: Array<{
    job_id?: string;
    status?: string;
    attempts?: number | null;
    source_name?: string | null;
    connector_type?: string | null;
    rows_received?: number | null;
    rows_inserted?: number | null;
    rows_skipped?: number | null;
    created_at?: string | null;
    started_at?: string | null;
    completed_at?: string | null;
    error_message?: string | null;
  }>;
  activation_payload?: OnboardingUploadResponse | null;
}

export interface OnboardingUploadResponse {
  message?: string;
  company_id?: number;
  dataset_mode?: string;
  file_name?: string;
  dataset_version_id?: number;
  dataset_version_label?: string;
  file_diagnostics?: UploadFileDiagnostics;
  applied_mapping?: Record<string, unknown> | null;
  mapping_applied?: boolean;
  quality_score?: number;
  rows_received?: number;
  detected_format?: string;
  analysis?: Record<string, unknown> | null;
  dataset_summary?: {
    row_count?: number;
    column_count?: number;
    date_range?: {
      field?: string;
      start?: string;
      end?: string;
    } | null;
    key_fields?: string[];
    mapped_fields?: string[];
    entity_counts?: {
      customers?: number;
      products?: number;
      regions?: number;
    } | null;
  } | null;
  workspace_status?: WorkspaceStatus;
  workspace_transition?: WorkspaceTransition | null;
}

export interface UploadWorkflowSchemaColumn {
  name: string;
  detected_type: string;
  sample_values: Array<string | number | null>;
  null_ratio: number;
  non_null_count: number;
  row_count: number;
}

export interface UploadWorkflowIssue {
  severity?: string | null;
  issue_type?: string | null;
  field_name?: string | null;
  message?: string | null;
  affected_rows?: number | null;
  sample_rows?: number[];
}

export interface UploadFileDiagnostics {
  file_name?: string;
  detected_format?: string;
  encoding?: string;
  delimiter?: string;
  header_detected?: boolean;
  file_size_bytes?: number;
  max_size_bytes?: number;
}

export interface UploadWorkflowResponse {
  company_id: number;
  file_name: string;
  detected_format: string;
  rows_received: number;
  supported_formats: string[];
  source_type: string;
  file_diagnostics?: UploadFileDiagnostics;
  schema_preview: {
    columns: UploadWorkflowSchemaColumn[];
    sample_rows: Array<Record<string, unknown>>;
  };
  auto_mapping: Record<string, unknown>;
  mapping_confidence: Record<string, number>;
  review_required: string[];
  auto_accept_recommended: boolean;
  applied_mapping: Record<string, unknown>;
  canonical_preview_rows: Array<Record<string, unknown>>;
  mapped_rows: number;
  validation: {
    is_valid?: boolean;
    errors?: string[];
    warnings?: string[];
    row_count_input?: number;
    row_count_output?: number;
    null_ratio_by_required_field?: Record<string, number>;
  };
  quality_score: number;
  quality_report: Record<string, unknown>;
  quality_issues: UploadWorkflowIssue[];
  validation_ready: boolean;
  status: string;
}

export interface SampleDatasetResponse {
  message?: string;
  dataset_origin?: string;
  dataset_version_id?: number;
  dataset_version_label?: string;
  workspace_status: WorkspaceStatus;
  destination?: string;
}

export interface AsyncJobStatusResponse {
  job_id: string;
  company_id?: number;
  job_type?: string;
  status: 'queued' | 'running' | 'completed' | 'failed' | 'cancelled' | string;
  error_message?: string | null;
  result_ref?: string | null;
  started_at?: string | null;
  completed_at?: string | null;
}

export interface DataFreshnessConnectorItem {
  id?: number;
  display_name?: string;
  connector_type?: string;
  status?: string;
  health?: {
    status?: string | null;
    sync_lag_minutes?: number | null;
    error_rate_24h?: number | null;
    rows_processed_24h?: number | null;
    last_success_at?: string | null;
    last_error_at?: string | null;
    last_error_message?: string | null;
    last_failure_reason?: string | null;
    trace_id?: string | null;
    recovery_action_count?: number | null;
  } | null;
}

export interface DataFreshnessResponse {
  company_id: number;
  freshness?: {
    data_state?: string;
    data_state_reason?: string | null;
    refresh_required?: boolean;
    latest_live_signal_at?: string | null;
    latest_dataset_activated_at?: string | null;
    latest_daily_revenue_date?: string | null;
    latest_snapshot_date?: string | null;
    data_coverage_days?: number | null;
  } | null;
  active_dataset?: {
    version_id?: number | null;
    version_label?: string | null;
    source_name?: string | null;
    trust_status?: string | null;
    decision_ready?: boolean | null;
    quality_report?: {
      dataset_semantics?: {
        detected_family?: string | null;
      } | null;
      quality_score?: number;
      source_quality_score?: number;
      modeling_coverage_score?: number;
      rejection_rate?: number;
    } | null;
  } | null;
  connectors?: {
    total?: number;
    healthy?: number;
    degraded?: number;
    failed?: number;
    attention_required?: number;
    last_successful_sync_at?: string | null;
    latest_failure_at?: string | null;
    items?: DataFreshnessConnectorItem[];
  } | null;
  governance?: {
    pending_approvals?: number;
    open_alerts?: number;
  } | null;
}

export function useWorkspaceStatus(enabled = true) {
  return useQuery({
    queryKey: ['workspace-status'],
    queryFn: () => request<WorkspaceStatus>('/api/v1/onboarding/status'),
    enabled,
    staleTime: 30_000,
  });
}

export function useConnectorCatalog(enabled = true) {
  return useQuery({
    queryKey: ['connector-catalog'],
    queryFn: () => request<ConnectorCatalogResponse>('/api/v2/connectors/catalog'),
    enabled,
    staleTime: 5 * 60_000,
  });
}

export function useDataFreshness(enabled = true) {
  return useQuery({
    queryKey: ['data-freshness'],
    queryFn: () => request<DataFreshnessResponse>('/api/v2/data/freshness'),
    enabled,
    staleTime: 30_000,
  });
}

export function useConnectorAutoOnboard() {
  return useMutation({
    mutationFn: (payload: {
      connector_type: string;
      display_name?: string | null;
      source_name?: string | null;
      config: Record<string, unknown>;
      refresh_warehouse?: boolean;
    }) =>
      request<ConnectorAutoOnboardResponse>('/api/v1/onboarding/connector-auto-onboard', {
        method: 'POST',
        data: payload,
      }),
  });
}

export function useConnectorOnboardingStatus(connectorId?: number | null, enabled = true) {
  return useQuery({
    queryKey: ['connector-onboarding-status', connectorId ?? 'latest'],
    queryFn: () =>
      request<ConnectorOnboardingStatusResponse>(
        connectorId ? `/api/v1/onboarding/connector-status?connector_id=${connectorId}` : '/api/v1/onboarding/connector-status',
      ),
    enabled,
    refetchInterval: (query) => {
      const state = query.state.data?.lifecycle_state;
      if (state && ['SYNCING', 'RETRYING', 'VALIDATING', 'CONFIGURING'].includes(state)) {
        return 2_000;
      }
      return false;
    },
    staleTime: 0,
  });
}

export function useConnectorRetryOnboard() {
  return useMutation({
    mutationFn: (connectorId: number) =>
      request<ConnectorAutoOnboardResponse>(`/api/v1/onboarding/connector-retry/${connectorId}`, {
        method: 'POST',
      }),
  });
}

export function useConnectorOAuthStart() {
  return useMutation({
    mutationFn: (payload: {
      provider: ConnectorOAuthProvider;
      connector_id?: number | null;
      display_name?: string | null;
      source_name?: string | null;
      frontend_return_path?: string;
      config?: Record<string, unknown>;
      login_base_url?: string | null;
    }) =>
      request<ConnectorOAuthStartResponse>(`/api/v2/connectors/oauth/${payload.provider}/start`, {
        method: 'POST',
        data: {
          connector_id: payload.connector_id,
          display_name: payload.display_name,
          source_name: payload.source_name,
          frontend_return_path: payload.frontend_return_path,
          config: payload.config,
          login_base_url: payload.login_base_url,
        },
      }),
  });
}

export function useLoadSampleDataset() {
  const queryClient = useQueryClient();

  return useMutation({
    mutationFn: () =>
      request<SampleDatasetResponse>('/api/v1/onboarding/sample-dataset', {
        method: 'POST',
      }),
    onSuccess: (payload) => {
      if (payload.workspace_status) {
        queryClient.setQueryData(['workspace-status'], payload.workspace_status);
      }
    },
  });
}

export function useWorkspaceUpload() {
  const queryClient = useQueryClient();

  return useMutation({
    mutationFn: ({ file, mapping }: { file: File; mapping?: Record<string, unknown> | null }) => {
      const formData = new FormData();
      formData.append('file', file);
      formData.append('dataset_mode', 'replace');
      formData.append('refresh_warehouse', 'true');
      if (mapping && Object.keys(mapping).length) {
        formData.append('mapping_override_json', JSON.stringify(mapping));
      }
      return request<OnboardingUploadResponse>('/api/v1/onboarding/upload-run', {
        method: 'POST',
        data: formData,
        timeout: 0,
      });
    },
    onSuccess: (payload) => {
      if (payload.workspace_status) {
        queryClient.setQueryData(['workspace-status'], payload.workspace_status);
      }
    },
  });
}

function buildUploadFormData(file: File, mapping?: Record<string, unknown> | null) {
  const formData = new FormData();
  formData.append('file', file);
  if (mapping && Object.keys(mapping).length) {
    formData.append('mapping_override_json', JSON.stringify(mapping));
  }
  return formData;
}

export function useUploadWorkflowPreview() {
  return useMutation({
    mutationFn: ({ file, mapping }: { file: File; mapping?: Record<string, unknown> | null }) =>
      request<UploadWorkflowResponse>('/api/v1/onboarding/upload-preview', {
        method: 'POST',
        data: buildUploadFormData(file, mapping),
        timeout: 0,
      }),
  });
}

export function useUploadWorkflowValidate() {
  return useMutation({
    mutationFn: ({ file, mapping }: { file: File; mapping?: Record<string, unknown> | null }) =>
      request<UploadWorkflowResponse>('/api/v1/onboarding/upload-validate', {
        method: 'POST',
        data: buildUploadFormData(file, mapping),
        timeout: 0,
      }),
  });
}

export function useAsyncJobStatus(jobId?: string | null, enabled = true) {
  return useQuery({
    queryKey: ['async-job-status', jobId],
    queryFn: () => request<AsyncJobStatusResponse>(`/api/v2/jobs/${jobId}`),
    enabled: enabled && Boolean(jobId),
    refetchInterval: (query) => {
      const status = query.state.data?.status;
      if (!status || ['queued', 'running'].includes(status)) {
        return 2_000;
      }
      return false;
    },
    staleTime: 0,
  });
}
