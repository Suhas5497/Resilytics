import type { Page, Route } from '@playwright/test';

type JsonRecord = Record<string, unknown>;

interface MockApiOptions {
  workspaceStatus?: JsonRecord;
  connectorCatalog?: JsonRecord;
  connectorStatus?: JsonRecord;
  dataFreshness?: JsonRecord;
  executive?: JsonRecord;
  decisions?: JsonRecord;
}

const defaultUser = {
  id: 1,
  email: 'admin@resilytics.local',
  company_id: 1,
  role: 'admin',
};

const defaultWorkspaceStatus = {
  company_id: 1,
  company_name: 'Resilytics Demo',
  completed_fields: {},
  completion_percent: 20,
  is_onboarding_completed: false,
  has_data: false,
  data_state: 'no_data',
  data_origin: 'none',
  dataset_version_count: 0,
  sales_row_count: 0,
  active_dataset_version_id: null,
  active_dataset_version_label: null,
  active_dataset_source_name: null,
  sample_dataset_available: true,
  recommended_route: '/dashboard/onboarding',
  decision_os_destination: '/dashboard/business-health',
  onboarding_destination: '/dashboard/onboarding',
};

const defaultConnectorCatalog = {
  company_id: 1,
  model_version: 'CONNECTOR_INTELLIGENCE_v1',
  connectors: [{ key: 'salesforce', label: 'Salesforce Connector' }],
  templates: {
    salesforce: {
      source_object: 'opportunity',
      auth: {
        mode: 'oauth',
        label: 'OAuth 2.0',
        supports_refresh: true,
        required_scopes: ['api'],
      },
      mapping: {},
    },
  },
};

const defaultConnectorStatus = {
  company_id: 1,
  connector: {
    id: 21,
    company_id: 1,
    connector_type: 'salesforce',
    display_name: 'Salesforce CRM',
    status: 'active',
    has_encrypted_credentials: true,
    metadata: {},
  },
  lifecycle_state: 'SYNC_COMPLETE',
  lifecycle_label: 'Sync complete',
  auth_status: {
    mode: 'oauth',
    label: 'OAuth 2.0',
    supports_refresh: true,
    required_scopes: ['api'],
    granted_scopes: ['api'],
    missing_scopes: [],
    scope_status: 'verified',
    connection_state: 'connected',
    token_status: 'active',
    token_expires_at: '2026-03-30T10:00:00+00:00',
    refresh_available: true,
    connected_at: '2026-03-24T08:30:00+00:00',
    last_refreshed_at: '2026-03-24T08:30:00+00:00',
    proof_summary: 'OAuth 2.0 lifecycle is tracked with token status active and 1 granted scopes.',
    reauth_required: false,
    next_action: 'Sync can run with the current connector authorization.',
  },
  source_health: {
    connection_status: 'healthy',
    last_successful_sync_at: '2026-03-24T09:00:00+00:00',
    last_sync_attempt_result: 'success',
    rows_processed_24h: 1820,
  },
  sync_progress: {
    active_stage: 3,
    stages: [
      { label: 'Connector configured', description: 'Connection details are registered for this tenant.', status: 'done' },
      { label: 'Connection validated', description: 'The source was reached and the schema profile was detected.', status: 'done' },
      { label: 'Initial sync running', description: 'Source entities are being fetched, mapped, and ingested.', status: 'done' },
      { label: 'Intelligence model activated', description: 'The Decision OS workspace is ready to open.', status: 'done' },
    ],
  },
  ingestion_job: {
    job_id: 'job-sync-1',
    status: 'completed',
    attempts: 1,
    created_at: '2026-03-24T08:50:00+00:00',
    started_at: '2026-03-24T08:51:00+00:00',
    completed_at: '2026-03-24T09:00:00+00:00',
  },
  sync_history: [
    {
      job_id: 'job-sync-1',
      status: 'completed',
      source_name: 'Salesforce CRM',
      rows_received: 1820,
      rows_inserted: 1764,
      rows_skipped: 56,
      created_at: '2026-03-24T08:50:00+00:00',
      started_at: '2026-03-24T08:51:00+00:00',
      completed_at: '2026-03-24T09:00:00+00:00',
      error_message: null,
    },
  ],
  activation_payload: null,
};

const defaultDataFreshness = {
  company_id: 1,
  freshness: {
    data_state: 'live_data',
    refresh_required: false,
    latest_live_signal_at: '2026-03-24T09:00:00+00:00',
    latest_dataset_activated_at: '2026-03-24T09:05:00+00:00',
  },
  active_dataset: {
    version_id: 77,
    version_label: 'fresh_sales.csv',
    source_name: 'fresh_sales.csv',
    trust_status: 'healthy',
    decision_ready: true,
  },
  connectors: {
    total: 1,
    healthy: 1,
    degraded: 0,
    failed: 0,
    attention_required: 0,
    items: [],
  },
  governance: {
    pending_approvals: 1,
    open_alerts: 0,
  },
};

const defaultExecutive = {
  company_id: 1,
  data_state: 'live_data',
  data_origin: 'live',
  provenance: {
    model_version: 'FORECAST_v2_CAL',
    last_calculated_at: '2026-03-24T09:10:00+00:00',
    data_coverage_days: 180,
    data_window_start: '2025-09-26',
    data_window_end: '2026-03-24',
    reliability_score: 0.61,
    confidence_level: 'provisional',
    data_origin: 'live',
    staleness_label: 'fresh',
    provenance_summary: 'Live sales data with provisional forecast calibration.',
  },
  explain: {
    rdi_score: 67.4,
  },
  forecast: {
    downside_probability_3m: null,
    directional_downside_probability_3m: 0.18,
    calibration_warning: 'Backtest gate has not passed yet.',
    backtest: {
      wmape: 0.29,
      coverage_90: 0.0,
      coverage_95: 0.0,
      folds: 2,
    },
    confidence_gate: {
      passed: false,
    },
  },
  drift: {
    drift_score: 0.22,
  },
  narrative: {
    primary_risk_driver: 'concentration',
    tactical_action: 'Review revenue concentration before scaling spend.',
  },
  risk: {
    structural_risk_index: 44.1,
    growth_fragility_index: 39.2,
    concentration_risk_index: 58.4,
    operational_risk_index: 33.1,
  },
  rdi_history: [
    { snapshot_date: '2026-03-20', rdi_score: 65.4, model_version: 'FORECAST_v2_CAL' },
    { snapshot_date: '2026-03-21', rdi_score: 66.3, model_version: 'FORECAST_v2_CAL' },
    { snapshot_date: '2026-03-22', rdi_score: 66.8, model_version: 'FORECAST_v2_CAL' },
    { snapshot_date: '2026-03-23', rdi_score: 67.1, model_version: 'FORECAST_v2_CAL' },
    { snapshot_date: '2026-03-24', rdi_score: 67.4, model_version: 'FORECAST_v2_CAL' },
  ],
};

const defaultDecisions = {
  policy_preview: {
    regime: 'watch',
    model_version: 'POLICY_v2',
    recommendations: [
      {
        decision: 'Protect core accounts before pushing expansion',
        strategy_score: 0.71,
        deterministic_result: {
          confidence: 0.74,
          expected_revenue_delta_percent: 0.06,
          expected_margin_delta: 0.01,
        },
        risk_profile: {
          downside_probability: 0.18,
        },
      },
    ],
  },
  decision_objects: [
    {
      id: 101,
      title: 'Protect core accounts',
      decision_type: 'retention',
      summary: 'Reduce exposure to concentration risk before acceleration.',
      confidence: 0.74,
      owner: 'Revenue Ops',
    },
  ],
  scenario_comparison: [
    {
      decision: 'Protect core accounts',
      confidence: 0.74,
      downside_probability: 0.18,
      strategy_score: 0.71,
      is_safe_policy: true,
    },
  ],
  impact_tracking: {
    evaluated_decision_count: 4,
    pending_decision_count: 1,
    mean_absolute_prediction_error: 0.12,
    direction_accuracy_percent: 81,
  },
  recent_decisions: [
    {
      id: 11,
      decision_type: 'pricing',
      decision_status: 'approved',
      created_at: '2026-03-23T10:00:00+00:00',
      governance: {
        last_status_change_at: '2026-03-23T10:20:00+00:00',
        last_status_change_by: 'admin@resilytics.local',
      },
    },
  ],
  approval_queue: [
    {
      id: 12,
      decision_type: 'retention',
      decision_status: 'in_review',
      simulation_confidence: 0.81,
      predicted_revenue_delta: 0.08,
      owner: 'Revenue Ops',
      approval_note: 'Review concentration signal before approval.',
      last_status_change_at: '2026-03-24T09:00:00+00:00',
      last_status_change_by: 'admin@resilytics.local',
      last_note_at: '2026-03-24T09:05:00+00:00',
      last_note_by: 'admin@resilytics.local',
      status_history: [
        {
          status: 'in_review',
          from_status: 'draft',
          note: 'Escalated for approval.',
          changed_at: '2026-03-24T09:00:00+00:00',
          changed_by: 'admin@resilytics.local',
        },
      ],
      collaboration_notes: [
        {
          note: 'Need board-safe rationale in the export.',
          status: 'in_review',
          added_at: '2026-03-24T09:05:00+00:00',
          added_by: 'admin@resilytics.local',
        },
      ],
      created_at: '2026-03-24T08:40:00+00:00',
    },
  ],
};

async function fulfillJson(route: Route, payload: unknown, status = 200) {
  await route.fulfill({
    status,
    contentType: 'application/json',
    body: JSON.stringify(payload),
  });
}

export async function seedAuthenticatedSession(page: Page) {
  await page.addInitScript(() => {
    window.localStorage.setItem('resilytics_access_token', 'test-token');
  });
}

export async function installMockApi(page: Page, options: MockApiOptions = {}) {
  const workspaceStatus = { ...defaultWorkspaceStatus, ...(options.workspaceStatus || {}) };
  const connectorCatalog = { ...defaultConnectorCatalog, ...(options.connectorCatalog || {}) };
  const connectorStatus = { ...defaultConnectorStatus, ...(options.connectorStatus || {}) };
  const dataFreshness = { ...defaultDataFreshness, ...(options.dataFreshness || {}) };
  const executive = { ...defaultExecutive, ...(options.executive || {}) };
  const decisions = { ...defaultDecisions, ...(options.decisions || {}) };

  await page.route('**/api/**', async (route) => {
    const url = new URL(route.request().url());
    const path = url.pathname;

    if (route.request().method() === 'OPTIONS') {
      await route.fulfill({ status: 204 });
      return;
    }

    if (route.request().method() === 'POST' && /^\/api\/v2\/connectors\/oauth\/[^/]+\/start$/.test(path)) {
      const provider = path.split('/')[5] || 'salesforce';
      const connectorType = String(provider);
      await fulfillJson(route, {
        company_id: 1,
        connector: {
          id: 21,
          connector_type: connectorType,
          display_name:
            connectorType === 'hubspot'
              ? 'HubSpot CRM'
              : connectorType === 'quickbooks'
                ? 'QuickBooks Online'
                : 'Salesforce CRM',
          status: 'configured',
        },
        authorization_url: `https://oauth.example.local/${connectorType}/authorize`,
        oauth_state: {
          provider: connectorType,
          expires_at: '2026-03-24T10:00:00+00:00',
          callback_url: `https://api.example.local/api/v2/connectors/oauth/${connectorType}/callback`,
          frontend_return_url: 'http://127.0.0.1:4173/dashboard/onboarding',
        },
        connector_status: connectorStatus,
      });
      return;
    }

    switch (path) {
      case '/api/v1/auth/login':
      case '/api/v1/auth/demo-login':
        await fulfillJson(route, { access_token: 'test-token', token_type: 'bearer' });
        return;
      case '/api/v1/auth/me':
        await fulfillJson(route, defaultUser);
        return;
      case '/api/v1/onboarding/status':
        await fulfillJson(route, workspaceStatus);
        return;
      case '/api/v2/connectors/catalog':
        await fulfillJson(route, connectorCatalog);
        return;
      case '/api/v1/onboarding/connector-status':
        await fulfillJson(route, connectorStatus);
        return;
      case '/api/v2/data/freshness':
        await fulfillJson(route, dataFreshness);
        return;
      case '/api/v1/dashboard/executive':
        await fulfillJson(route, executive);
        return;
      case '/api/v1/dashboard/decisions':
        await fulfillJson(route, decisions);
        return;
      case '/api/v1/dashboard/decisions/12/status':
        await fulfillJson(route, { status: 'in_review', note: 'Saved from browser regression test.' });
        return;
      default:
        await fulfillJson(route, {});
    }
  });
}
