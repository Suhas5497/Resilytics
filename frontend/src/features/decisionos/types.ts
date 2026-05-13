export type TenantDataState = 'no_data' | 'insufficient_data' | 'sample_data' | 'live_data' | 'stale_data';

export interface ProvenanceMetadata {
  data_state?: TenantDataState | string;
  data_origin?: string | null;
  last_calculated_at?: string | null;
  data_window_start?: string | null;
  data_window_end?: string | null;
  data_coverage_days?: number | null;
  sample_size?: number | null;
  sufficiency_label?: string | null;
  reliability_score?: number | null;
  confidence_level?: string | null;
  model_version?: string | null;
  calculation_basis?: string | null;
  staleness_label?: string | null;
  coverage_90?: number | null;
  coverage_95?: number | null;
  calibration_warning?: string | null;
  requires_refresh?: boolean;
  recommended_next_action?: string | null;
  provenance_summary?: string | null;
}

export interface DashboardDataStateMeta {
  data_state?: TenantDataState | string;
  data_state_reason?: string | null;
  data_state_next_action?: string | null;
  data_origin?: string | null;
  has_data?: boolean;
  has_sufficient_data?: boolean;
  is_blocking_data_state?: boolean;
  dataset_version_count?: number;
  sales_row_count?: number;
  daily_revenue_points?: number;
  kpi_snapshot_count?: number;
  data_coverage_days?: number | null;
  latest_daily_revenue_date?: string | null;
  latest_snapshot_date?: string | null;
  active_dataset_version_id?: number | null;
  active_dataset_version_label?: string | null;
  active_dataset_source_name?: string | null;
  minimum_required_sales_rows?: number;
  minimum_required_daily_points?: number;
  minimum_required_snapshots?: number;
  stale_after_days?: number;
  evaluated_at?: string | null;
  provenance?: ProvenanceMetadata | null;
}

export interface RiskSummary {
  structural_risk_index?: number;
  operational_risk_index?: number;
  concentration_risk_index?: number;
  growth_fragility_index?: number;
  portfolio_risk_index?: number;
}

export interface ExplainPayload {
  rdi_score?: number;
  dominant_contributor?: string;
  dominant_sensitivity_driver?: string;
  component_contribution_percent?: Record<string, number>;
  snapshot_deltas?: {
    delta_rdi_score?: number;
  };
}

export interface NarrativePayload {
  executive_brief?: string;
  primary_risk_driver?: string;
  secondary_risk?: string;
  tactical_action?: string;
  stability_outlook?: string;
}

export interface ExecutiveDriftPayload {
  message?: string;
  drift_score?: number;
  alert_flag?: string;
}

export interface HistoryPoint {
  snapshot_date?: string;
  model_version?: string;
  rdi_score?: number;
}

export interface ProjectionPoint {
  year?: number;
  month?: number;
  expected_revenue?: number;
  p10_revenue?: number;
  p90_revenue?: number;
}

export interface ForecastPayload {
  message?: string;
  expected_total_revenue_3m?: number;
  downside_probability_3m?: number | null;
  directional_downside_probability_3m?: number;
  confidence_interval_3m?: number[];
  baseline_last_90d_revenue?: number;
  projection_3m?: ProjectionPoint[];
  distribution_family?: string;
  reliability_score?: number;
  sample_size?: number;
  coverage_90?: number;
  coverage_95?: number;
  headline_metrics_ready?: boolean;
  headline_status?: string;
  decision_use_authorized?: boolean;
  backtest?: {
    mae?: number | null;
    rmse?: number | null;
    coverage_90?: number | null;
    coverage_95?: number | null;
    folds?: number | null;
    train_window_days?: number | null;
    forecast_horizon_days?: number | null;
    downside_probability_calibration_error?: number | null;
  };
  confidence_gate?: {
    passed?: boolean;
    reason?: string;
    coverage_ready?: boolean;
    folds_ready?: boolean;
    reliability_ready?: boolean;
    folds?: number;
  };
  output_confidence_label?: string;
  calibration_warning?: string;
}

export interface ExecutivePayload extends DashboardDataStateMeta {
  risk?: RiskSummary;
  explain?: ExplainPayload;
  narrative?: NarrativePayload;
  drift?: ExecutiveDriftPayload;
  forecast?: ForecastPayload;
  rdi_history?: HistoryPoint[];
}

export interface RiskDriversPayload extends DashboardDataStateMeta {
  [key: string]: unknown;
}

export interface MonthlyTrendPoint {
  year?: number;
  month?: number;
  revenue?: number;
  orders?: number;
  growth_rate?: number | null;
  moving_avg_3m?: number;
}

export interface SimulationPayload extends DashboardDataStateMeta {
  forecast_3m?: ForecastPayload;
  monthly_trend?: MonthlyTrendPoint[];
}

export interface PolicyRecommendation {
  decision?: string;
  rationale?: string;
  strategy_score?: number;
  is_safe_policy?: boolean;
  deterministic_result?: {
    expected_revenue_delta_percent?: number;
    expected_margin_delta?: number;
    confidence?: number;
  };
  risk_profile?: {
    downside_probability?: number;
    std_dev?: number;
  };
}

export interface ScenarioDelta {
  decision?: string;
  delta?: {
    rrs?: number;
    expected_revenue_delta_percent?: number;
    expected_margin_delta?: number;
  };
  confidence?: number;
  downside_probability?: number;
  strategy_score?: number;
}

export interface DecisionsPayload extends DashboardDataStateMeta {
  policy_preview?: {
    regime?: string;
    model_version?: string;
    baseline_rrs?: number;
    safe_candidate_count?: number;
    used_safe_filter?: boolean;
    policy_constraints?: {
      risk_aversion_lambda?: number;
      min_confidence?: number;
      max_downside_probability?: number;
      top_k?: number;
      iterations?: number;
    };
    recommendations?: PolicyRecommendation[];
    message?: string;
  };
  scenario_comparison?: ScenarioDelta[];
}

export interface DriftHistoryPoint {
  drift_date?: string;
  drift_score?: number;
  alert_flag?: string;
}

export interface DriftMonitorPayload extends DashboardDataStateMeta {
  current_drift?: ExecutiveDriftPayload;
  history?: DriftHistoryPoint[];
}

export interface StructuredDecisionPayload {
  problem?: string;
  cause?: string;
  impact?: Record<string, unknown>;
  recommended_decision?: string | Record<string, unknown>;
  expected_outcome?: Record<string, unknown>;
}

export interface ScenarioOption {
  option_name?: string;
  rank?: number;
  strategy_score?: number;
  projected_revenue_delta_pct?: number;
  projected_margin_delta_bps?: number;
  confidence?: number;
  learning_adjustment?: number;
  recommended_mitigation?: Record<string, unknown>;
  risk_delta?: {
    delta_rrs?: number;
    downside_probability?: number;
    risk_std_dev?: number;
    expected_gain?: number;
    revenue_ci_95?: number[];
    rrs_ci_95?: number[];
  };
}

export interface ScenarioRunResult extends StructuredDecisionPayload, DashboardDataStateMeta {
  scenario_run_id?: string;
  status?: string;
  question?: string;
  options?: ScenarioOption[];
}

export interface ShockDistributionBin {
  bin_start?: number;
  bin_end?: number;
  probability?: number;
}

export interface ShockStrategy {
  strategy_name?: string;
  rank?: number;
  strategy_score?: number;
  expected_revenue_recovery_pct?: number;
  expected_margin_recovery_bps?: number;
  projected_downside_probability?: number;
  risk_reduction_score?: number;
  probability_of_success?: number;
  confidence_score?: number;
  operational_feasibility?: number;
  recommended_mitigation?: Record<string, unknown>;
  risk_profile?: Record<string, unknown>;
  distribution?: Record<string, unknown>;
  learning_adjustment?: number;
}

export interface ShockResult extends StructuredDecisionPayload, DashboardDataStateMeta {
  shock_run_id?: string;
  scenario_run_id?: string;
  status?: string;
  question?: string;
  shock_input?: Record<string, unknown>;
  iterations?: number;
  revenue_distribution?: {
    expected_value?: number;
    median?: number;
    std_dev?: number;
    p05?: number;
    p10?: number;
    p50?: number;
    p90?: number;
    p95?: number;
    downside_probability?: number;
    expected_revenue_impact_pct?: number;
    confidence_interval_95_pct?: number[];
    probability_revenue_decline_beyond_threshold?: number;
    downside_threshold_pct?: number;
    severe_downside_probability?: number;
    expected_margin_impact_bps?: number;
    risk_volatility?: number;
    distribution_curve?: ShockDistributionBin[];
    distribution_family?: string;
    reliability_score?: number;
    sample_size?: number;
    coverage_90?: number;
    coverage_95?: number;
    output_confidence_label?: string;
    calibration_warning?: string;
  };
  risk_impact_analysis?: Record<string, unknown>;
  ranked_strategies?: ShockStrategy[];
  mitigation_recommendations?: ShockStrategy[];
}

export interface ShockScenarioRequest {
  question?: string;
  shock_type?:
    | 'revenue_decline'
    | 'customer_churn'
    | 'product_demand_collapse'
    | 'price_change'
    | 'cost_increase'
    | 'marketing_budget_reduction';
  percentage_change?: number;
  affected_product?: string;
  affected_customer?: string;
  time_horizon_days?: number;
  confidence_assumption?: number;
  downside_threshold_pct?: number;
  assumptions?: Record<string, unknown>;
  iterations?: number;
}

export interface JobUrls {
  status?: string;
  result?: string;
}

export interface AsyncJobSubmission {
  job_id?: string;
  status?: string;
  queue_name?: string;
  urls?: JobUrls;
  result_ref?: Record<string, unknown>;
}

export interface AsyncJobResult<T> {
  job_id?: string;
  job_type?: string;
  status?: string;
  result_ref?: Record<string, unknown>;
  error_message?: string | null;
  result?: T;
}

export interface AskResilyticsRequest {
  question: string;
  assumptions?: Record<string, unknown>;
  iterations?: number;
  history?: Array<{ role: 'user' | 'assistant'; content: string }>;
  conversation_id?: string | null;
}

export type AssistantInteractionMode = 'onboarding' | 'exploration' | 'analysis' | 'decision';

export interface AssistantNavigationAction {
  label: string;
  path?: string;
  reason?: string;
}

export interface AssistantConfidenceMeta {
  label?: string;
  reliability_score?: number | null;
  staleness_label?: string | null;
  requires_refresh?: boolean;
}

export interface AssistantDataCoverageMeta {
  window_start?: string | null;
  window_end?: string | null;
  days?: number | null;
  last_calculated_at?: string | null;
  provenance_summary?: string | null;
}

export interface AssistantLlmCircuitMeta {
  state?: string | null;
  opened_at_epoch?: number | null;
  cooldown_seconds?: number | null;
  last_error?: string | null;
}

export interface AssistantLlmMeta {
  used?: boolean;
  provider?: string | null;
  model?: string | null;
  error?: string | null;
  circuit?: AssistantLlmCircuitMeta | Record<string, unknown> | null;
}

export interface AssistantRecommendedNextStep {
  label?: string;
  path?: string;
  reason?: string;
}

export interface AskResilyticsResponse extends StructuredDecisionPayload {
  question?: string;
  conversation_id?: string;
  job_id?: string;
  job_status?: string;
  scenario_run_id?: string;
  shock_run_id?: string;
  llm_used?: boolean;
  llm?: AssistantLlmMeta | null;
  mode?: string;
  confidence_level?: string;
  supporting_metrics?: Record<string, unknown>;
  assumptions?: Record<string, unknown>;
  narrative?: string;
  data_state?: TenantDataState | string;
  data_state_reason?: string | null;
  data_state_next_action?: string | null;
  assistant_mode?: AssistantInteractionMode | string;
  starter_prompts?: string[];
  navigation_actions?: AssistantNavigationAction[];
  key_finding?: string;
  main_drivers?: string[];
  potential_impact?: string;
  strategic_insight?: string;
  decision_priority?: string;
  confidence_interpretation?: string;
  follow_up_questions?: string[];
  confidence?: AssistantConfidenceMeta;
  data_coverage?: AssistantDataCoverageMeta;
  recommended_next_step?: AssistantRecommendedNextStep;
  response_signature?: Record<string, unknown>;
  model_version?: Record<string, unknown>;
  provenance?: ProvenanceMetadata | null;
  message?: string | null;
  data_table?: { columns: string[]; rows: Record<string, string>[] } | null;
  action?: string | null;
  follow_up?: string | null;
  chat_meta?: Record<string, unknown> | null;
}
