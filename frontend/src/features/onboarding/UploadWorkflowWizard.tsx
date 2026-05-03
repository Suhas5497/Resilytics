
import { useEffect, useMemo, useState } from 'react';
import { useQueryClient } from '@tanstack/react-query';
import { useNavigate, useSearchParams } from 'react-router-dom';
import {
  ArrowRight,
  CheckCircle2,
  ChevronDown,
  ChevronLeft,
  ChevronUp,
  Database,
  FileSpreadsheet,
  Loader2,
  PlugZap,
  Sparkles,
  UploadCloud,
} from 'lucide-react';

import { Panel } from '../../components/common/Panel';
import { StateBlock } from '../../components/common/StateBlock';
import { WorkflowStageRail } from '../../components/onboarding/WorkflowStageRail';
import { downloadBlob } from '../../lib/export';
import { getAccessToken, getApiBaseUrl, isApiError } from '../../lib/api';
import {
  type ConnectorAutoOnboardResponse,
  type ConnectorCatalogItem,
  type ConnectorCatalogResponse,
  type ConnectorOnboardingStatusResponse,
  type ConnectorOAuthProvider,
  type ConnectorRecoveryAction,
  type ConnectorTemplate,
  type OnboardingUploadResponse,
  type UploadWorkflowResponse,
  type WorkspaceStatus,
  useConnectorAutoOnboard,
  useConnectorOAuthStart,
  useConnectorOnboardingStatus,
  useConnectorRetryOnboard,
  useLoadSampleDataset,
  useUploadWorkflowPreview,
  useUploadWorkflowValidate,
  useWorkspaceUpload,
} from './hooks';
import { saveActivationPayload } from './activationStorage';
import {
  clearConnectorOnboardingState,
  readConnectorOnboardingState,
  saveConnectorOnboardingState,
} from './connectorOnboardingStorage';
import { resolveWorkspaceRoute } from './workspaceRoutes';

const FILE_STEPS = [
  'Choose source',
  'Upload file',
  'Preview schema',
  'Confirm mappings',
  'Validate dataset',
  'Run analysis',
  'Enter Decision OS',
];

const PROCESSING_STAGES = [
  'Parsing dataset',
  'Detecting schema',
  'Building canonical data model',
  'Computing Business Health metrics',
  'Running intelligence analysis',
];

const PROCESSING_STAGE_DETAILS = [
  'Reviewing the uploaded file and normalizing the raw rows.',
  'Detecting field meaning and checking canonical mapping readiness.',
  'Converting source columns into the shared business model.',
  'Initializing executive health and structural risk calculations.',
  'Preparing the activation summary and Decision OS entry point.',
];

const SCHEMA_PREVIEW_VISIBLE_COUNT = 18;
const QUALITY_ISSUES_VISIBLE_COUNT = 8;
const CANONICAL_PREVIEW_VISIBLE_COUNT = 4;
const DEFAULT_MAX_UPLOAD_FILE_BYTES = 50 * 1024 * 1024;
const MAX_UPLOAD_FILE_BYTES = Number(import.meta.env.VITE_MAX_UPLOAD_BYTES || DEFAULT_MAX_UPLOAD_FILE_BYTES);

const CANONICAL_FIELDS = [
  'timestamp',
  'sku_id',
  'quantity',
  'price_per_unit',
  'revenue_amount',
  'region',
  'customer_id',
  'channel',
  'currency',
] as const;

const FIELD_LABELS: Record<string, string> = {
  timestamp: 'Date / Timestamp',
  sku_id: 'Product / SKU',
  quantity: 'Quantity',
  price_per_unit: 'Price per Unit',
  revenue_amount: 'Revenue',
  region: 'Region / Location',
  customer_id: 'Customer ID',
  channel: 'Channel',
  currency: 'Currency',
};

const REQUIRED_ANALYSIS_FIELDS = [
  'timestamp',
  'sku_id',
  'quantity',
  'price_per_unit',
  'revenue_amount',
  'region',
  'channel',
] as const;

type SourceChoice = 'file' | 'connector' | 'sample' | null;

interface UploadWorkflowRecoveryAction {
  kind: string;
  label: string;
}

interface UploadWorkflowErrorDetail {
  error_code?: string;
  title?: string;
  message?: string;
  remediation_hints?: string[];
  duplicate_columns?: string[];
  parse_error?: string;
  row_samples?: Array<{
    row_number?: number;
    issue?: string;
    message?: string;
    values?: unknown;
  }>;
  file_diagnostics?: {
    file_name?: string;
    detected_format?: string;
    encoding?: string;
    delimiter?: string;
    header_detected?: boolean;
    file_size_bytes?: number;
    max_size_bytes?: number;
  };
  date_diagnostics?: Array<{
    field_name?: string;
    affected_rows?: number;
    expected_format?: string;
    sample_rows?: number[];
    sample_values?: unknown[];
  }>;
  recovery_actions?: UploadWorkflowRecoveryAction[];
}

interface UploadWorkflowWizardProps {
  status: WorkspaceStatus;
  connectorCatalog: ConnectorCatalogResponse | null;
  isAdmin: boolean;
  replaceLiveMode?: boolean;
  allowSampleChoice?: boolean;
}

type ConnectorFieldType = 'text' | 'password' | 'url' | 'textarea';

interface ConnectorFieldDefinition {
  key: string;
  label: string;
  placeholder: string;
  type?: ConnectorFieldType;
  required?: boolean;
}

interface ConnectorOnboardingDefinition {
  summary: string;
  cadence: string;
  entities: string[];
  permissions: string[];
  prerequisites: string[];
  fields: ConnectorFieldDefinition[];
  oauthStrategy?: ConnectorOAuthProvider;
}

const CONNECTOR_ONBOARDING_DEFINITIONS: Record<string, ConnectorOnboardingDefinition> = {
  shopify: {
    summary: 'Sync Shopify orders into the canonical sales model with an initial order pull and recurring refreshes.',
    cadence: 'Recurring storefront sync',
    entities: ['Orders', 'Revenue', 'Customers', 'Products'],
    permissions: ['Shopify Admin API access token with read_orders scope'],
    prerequisites: ['Shop domain', 'Private app token', 'Admin API access'],
    fields: [
      { key: 'shop', label: 'Shop domain', placeholder: 'your-store.myshopify.com', required: true },
      { key: 'access_token', label: 'Admin API access token', placeholder: 'shpat_...', type: 'password', required: true },
      { key: 'api_version', label: 'API version', placeholder: '2024-10' },
      { key: 'scopes', label: 'Granted scopes', placeholder: 'read_orders' },
    ],
  },
  stripe: {
    summary: 'Pull Stripe charges to build revenue, customer, and product-level decision signals.',
    cadence: 'Recurring billing sync',
    entities: ['Charges', 'Revenue', 'Customers'],
    permissions: ['Stripe secret key with read access'],
    prerequisites: ['Production or test secret key', 'Charge history available'],
    fields: [{ key: 'secret_key', label: 'Secret key', placeholder: 'sk_live_...', type: 'password', required: true }],
  },
  quickbooks: {
    summary: 'Import QuickBooks invoices so financial history can power Business Health and reporting.',
    cadence: 'Recurring finance sync',
    entities: ['Invoices', 'Revenue', 'Customers'],
    permissions: ['QuickBooks company query access', 'Invoice read permission'],
    prerequisites: ['Realm ID', 'Access token', 'Invoice data enabled'],
    oauthStrategy: 'quickbooks',
    fields: [
      { key: 'realm_id', label: 'Realm ID', placeholder: '1234567890', required: true },
      { key: 'access_token', label: 'Access token', placeholder: 'Bearer token', type: 'password', required: true },
      { key: 'refresh_token', label: 'Refresh token', placeholder: 'Refresh token', type: 'password' },
      { key: 'expires_in_seconds', label: 'Expires in seconds', placeholder: '3600' },
      { key: 'scopes', label: 'Granted scopes', placeholder: 'com.intuit.quickbooks.accounting' },
    ],
  },
  hubspot: {
    summary: 'Use HubSpot deals to map pipeline and revenue signals into the Decision OS.',
    cadence: 'Recurring CRM sync',
    entities: ['Deals', 'Pipeline revenue'],
    permissions: ['Private app token with CRM object read access'],
    prerequisites: ['Private app token', 'Deals object available'],
    oauthStrategy: 'hubspot',
    fields: [
      { key: 'access_token', label: 'Private app token', placeholder: 'pat-...', type: 'password', required: true },
      { key: 'object_type', label: 'Object type', placeholder: 'deals' },
      { key: 'refresh_token', label: 'Refresh token', placeholder: 'Refresh token', type: 'password' },
      { key: 'expires_in_seconds', label: 'Expires in seconds', placeholder: '3600' },
      { key: 'scopes', label: 'Granted scopes', placeholder: 'crm.objects.deals.read' },
    ],
  },
  salesforce: {
    summary: 'Pull Salesforce opportunities into the canonical model for forecast and strategy workflows.',
    cadence: 'Recurring CRM sync',
    entities: ['Opportunities', 'Pipeline value', 'Accounts'],
    permissions: ['API access', 'SOQL query access to Opportunity'],
    prerequisites: ['Instance URL', 'OAuth access token', 'Opportunity object access'],
    oauthStrategy: 'salesforce',
    fields: [
      { key: 'login_base_url', label: 'Login host (optional)', placeholder: 'https://login.salesforce.com', type: 'url' },
      { key: 'instance_url', label: 'Instance URL', placeholder: 'https://your-domain.my.salesforce.com', type: 'url', required: true },
      { key: 'access_token', label: 'Access token', placeholder: 'Bearer token', type: 'password', required: true },
      { key: 'refresh_token', label: 'Refresh token', placeholder: 'Refresh token', type: 'password' },
      { key: 'expires_in_seconds', label: 'Expires in seconds', placeholder: '3600' },
      { key: 'scopes', label: 'Granted scopes', placeholder: 'api' },
    ],
  },
  postgresql: {
    summary: 'Query a PostgreSQL source directly when your transaction data already lives in an operational database.',
    cadence: 'Recurring database sync',
    entities: ['Query-defined transaction rows'],
    permissions: ['Database connection credentials', 'SELECT access on source tables'],
    prerequisites: ['Reachable database', 'Connection URI', 'Read-only SQL query'],
    fields: [
      { key: 'connection_uri', label: 'Connection URI', placeholder: 'postgresql://user:password@host:5432/db', type: 'password', required: true },
      { key: 'query', label: 'SQL query', placeholder: 'SELECT * FROM sales', type: 'textarea', required: true },
    ],
  },
  mysql: {
    summary: 'Query MySQL transaction data without exporting files from the source system.',
    cadence: 'Recurring database sync',
    entities: ['Query-defined transaction rows'],
    permissions: ['Database connection credentials', 'SELECT access on source tables'],
    prerequisites: ['Reachable database', 'Connection URI', 'Read-only SQL query'],
    fields: [
      { key: 'connection_uri', label: 'Connection URI', placeholder: 'mysql+pymysql://user:password@host:3306/db', type: 'password', required: true },
      { key: 'query', label: 'SQL query', placeholder: 'SELECT * FROM sales', type: 'textarea', required: true },
    ],
  },
  snowflake: {
    summary: 'Connect a Snowflake warehouse for recurring analytical refreshes.',
    cadence: 'Recurring warehouse sync',
    entities: ['Warehouse query results'],
    permissions: ['Warehouse access', 'SELECT on target schema'],
    prerequisites: ['Snowflake connection URI', 'Warehouse-selected SQL query'],
    fields: [
      { key: 'connection_uri', label: 'Connection URI', placeholder: 'snowflake://user:password@account/db/schema?warehouse=wh', type: 'password', required: true },
      { key: 'query', label: 'SQL query', placeholder: 'SELECT * FROM SALES_FACT', type: 'textarea', required: true },
    ],
  },
  bigquery: {
    summary: 'Connect a BigQuery dataset for recurring decision intelligence refreshes.',
    cadence: 'Recurring warehouse sync',
    entities: ['Warehouse query results'],
    permissions: ['Dataset read access', 'Query execution permission'],
    prerequisites: ['BigQuery connection URI', 'Query against modeled dataset'],
    fields: [
      { key: 'connection_uri', label: 'Connection URI', placeholder: 'bigquery://project/dataset', type: 'password', required: true },
      { key: 'query', label: 'SQL query', placeholder: 'SELECT * FROM dataset.sales', type: 'textarea', required: true },
    ],
  },
};

function defaultConnectorFieldValue(field: ConnectorFieldDefinition): string {
  if (field.key === 'api_version') {
    return '2024-10';
  }
  if (field.key === 'object_type') {
    return 'deals';
  }
  return '';
}

function buildConnectorForm(definition?: ConnectorOnboardingDefinition): Record<string, string> {
  const base: Record<string, string> = {
    display_name: '',
    source_name: '',
  };
  for (const field of definition?.fields || []) {
    base[field.key] = defaultConnectorFieldValue(field);
  }
  return base;
}

function buildConnectorOAuthConfig(connectorKey: string | null, form: Record<string, string>): Record<string, string> {
  if (connectorKey === 'hubspot') {
    const objectType = form.object_type?.trim();
    return objectType ? { object_type: objectType } : {};
  }
  return {};
}

function prettyConnectorLabel(connector: ConnectorCatalogItem | string | null | undefined): string {
  if (!connector) {
    return 'Connector';
  }
  if (typeof connector === 'string') {
    return connector.replace(/_/g, ' ').replace(/\b\w/g, (char) => char.toUpperCase());
  }
  return connector.label || connector.key.replace(/_/g, ' ').replace(/\b\w/g, (char) => char.toUpperCase());
}

function buildConnectorMappings(template?: ConnectorTemplate | null): string[] {
  return Object.keys(template?.mapping || {}).slice(0, 6);
}

function connectorLifecycleToneClass(state?: string | null): string {
  switch ((state || '').toUpperCase()) {
    case 'SYNC_COMPLETE':
    case 'COMPLETED':
    case 'ACTIVE':
      return 'border-emerald-500/40 bg-emerald-500/10 text-emerald-100';
    case 'SYNC_FAILED':
    case 'DISCONNECTED':
    case 'FAILED':
    case 'CANCELLED':
      return 'border-rose-500/40 bg-rose-500/10 text-rose-100';
    case 'SYNCING':
    case 'RETRYING':
    case 'VALIDATING':
    case 'RUNNING':
    case 'QUEUED':
      return 'border-teal-500/40 bg-teal-500/10 text-teal-100';
    default:
      return 'border-slate-700 bg-slate-950/60 text-slate-300';
  }
}

function connectorErrorToneClass(code?: string | null): string {
  switch ((code || '').toUpperCase()) {
    case 'CONNECTOR_AUTH_FAILED':
    case 'CONNECTOR_PERMISSION_DENIED':
      return 'border-rose-500/40 bg-rose-500/10 text-rose-100';
    case 'CONNECTOR_RATE_LIMITED':
      return 'border-amber-500/40 bg-amber-500/10 text-amber-100';
    case 'CONNECTOR_SOURCE_UNREACHABLE':
      return 'border-amber-500/40 bg-amber-500/10 text-amber-100';
    default:
      return 'border-slate-700 bg-slate-950/50 text-slate-200';
  }
}

function connectorAuthToneClass(
  connectionState?: string | null,
  tokenStatus?: string | null,
  reauthRequired?: boolean | null,
): string {
  if (reauthRequired || (tokenStatus || '').toLowerCase() === 'expired') {
    return 'border-rose-500/30 bg-rose-500/10 text-rose-100';
  }
  if ((tokenStatus || '').toLowerCase() === 'expiring_soon' || (connectionState || '').toLowerCase() === 'pending_authorization') {
    return 'border-amber-500/30 bg-amber-500/10 text-amber-100';
  }
  return 'border-emerald-500/30 bg-emerald-500/10 text-emerald-100';
}

function formatConnectorMetricLabel(value?: string | null): string {
  if (!value) {
    return '-';
  }
  return value.replace(/_/g, ' ');
}

function formatDateTime(value?: string | null): string {
  if (!value) {
    return 'Not yet available';
  }
  const parsed = new Date(value);
  if (Number.isNaN(parsed.getTime())) {
    return value;
  }
  return parsed.toLocaleString();
}

function formatCount(value?: number | null): string {
  if (value === null || value === undefined) {
    return '-';
  }
  return value.toLocaleString();
}

function workspaceStatusToneClass(state?: string | null): string {
  switch ((state || '').toLowerCase()) {
    case 'live_data':
      return 'border-emerald-500/30 bg-emerald-500/10 text-emerald-100';
    case 'sample_data':
      return 'border-sky-500/30 bg-sky-500/10 text-sky-100';
    case 'insufficient_data':
    case 'stale_data':
      return 'border-amber-500/30 bg-amber-500/10 text-amber-100';
    default:
      return 'border-slate-700 bg-slate-950/40 text-slate-200';
  }
}

function workspaceStatusHeadline(status: WorkspaceStatus, replaceLiveMode: boolean): string {
  if (replaceLiveMode && status.data_state === 'sample_data') {
    return 'Sample intelligence is active until you replace it with company data.';
  }

  switch (status.data_state) {
    case 'no_data':
      return 'No business dataset is active yet.';
    case 'sample_data':
      return 'This tenant is currently in clearly labeled sample mode.';
    case 'insufficient_data':
      return 'Live data is loaded, but coverage is still limited.';
    case 'stale_data':
      return 'Live data exists, but freshness should be reviewed before acting.';
    case 'live_data':
      return 'A live company dataset is already active for this workspace.';
    default:
      return status.has_data ? 'A dataset is active for this workspace.' : 'Choose a source to begin onboarding.';
  }
}

function hasAllowedExtension(fileName: string): boolean {
  const lower = fileName.toLowerCase();
  return ['.csv', '.xlsx', '.xls'].some((extension) => lower.endsWith(extension));
}

function readCandidateValue(spec: unknown): string {
  if (Array.isArray(spec) && spec.length > 0) {
    return String(spec[0] ?? '');
  }
  if (spec && typeof spec === 'object') {
    const mappingSpec = spec as {
      candidates?: unknown;
      columns?: unknown;
      source_columns?: unknown;
    };
    for (const candidateKey of ['candidates', 'columns', 'source_columns'] as const) {
      const maybeCandidates = mappingSpec[candidateKey];
      if (Array.isArray(maybeCandidates) && maybeCandidates.length > 0) {
        return String(maybeCandidates[0] ?? '');
      }
    }
  }
  return '';
}

function buildMappingSelection(payload: UploadWorkflowResponse): Record<string, string> {
  return CANONICAL_FIELDS.reduce<Record<string, string>>((acc, field) => {
    acc[field] = readCandidateValue(payload.applied_mapping?.[field]);
    return acc;
  }, {});
}

function buildMappingPayload(selection: Record<string, string>): Record<string, unknown> {
  return Object.entries(selection).reduce<Record<string, unknown>>((acc, [field, value]) => {
    const normalized = value.trim();
    acc[field] = normalized ? { candidates: [normalized] } : null;
    return acc;
  }, {});
}

function issueToneClass(severity?: string | null): string {
  switch ((severity || '').toLowerCase()) {
    case 'critical':
    case 'error':
      return 'border-rose-500/40 bg-rose-500/10 text-rose-100';
    case 'warning':
      return 'border-amber-500/40 bg-amber-500/10 text-amber-100';
    default:
      return 'border-slate-700 bg-slate-950/40 text-slate-200';
  }
}

function mappingConfidenceToneClass(confidence: number, requiresReview: boolean): string {
  if (requiresReview || confidence < 0.5) {
    return 'border-rose-500/30 bg-rose-500/10 text-rose-100';
  }
  if (confidence < 0.8) {
    return 'border-amber-500/30 bg-amber-500/10 text-amber-100';
  }
  return 'border-emerald-500/30 bg-emerald-500/10 text-emerald-100';
}

function completenessTone(nullRatio: number): string {
  if (nullRatio >= 0.4) {
    return 'text-rose-200';
  }
  if (nullRatio >= 0.15) {
    return 'text-amber-200';
  }
  return 'text-emerald-200';
}

function resolveWorkflowErrorMessage(error: unknown, fallback: string): string {
  if (isApiError(error)) {
    if (String(error.message || '').trim().toLowerCase() === 'network error') {
      return 'The request did not complete. Verify the backend API is running and retry the onboarding workflow.';
    }
    return error.message;
  }
  return fallback;
}

function summarizeValidationState(validationData: UploadWorkflowResponse | null): {
  title: string;
  description: string;
  toneClass: string;
} | null {
  if (!validationData) {
    return null;
  }

  const nullRatios = validationData.validation.null_ratio_by_required_field || {};
  const fullyMissingRequiredFields = REQUIRED_ANALYSIS_FIELDS.filter((field) => (nullRatios[field] ?? 0) >= 1);
  const highRawQuality = validationData.quality_score >= 80;

  if (validationData.validation_ready) {
    return {
      title: 'Raw file quality and canonical mapping are aligned.',
      description:
        'The uploaded file parsed cleanly and produced canonical business rows, so analysis can run on a trustworthy sample.',
      toneClass: 'border-emerald-500/30 bg-emerald-500/10 text-emerald-100',
    };
  }

  if (validationData.mapped_rows === 0 && highRawQuality) {
    const missingFieldList = fullyMissingRequiredFields.map((field) => FIELD_LABELS[field] || field).join(', ');
    return {
      title: 'Raw file quality is healthy, but canonical mapping failed.',
      description: missingFieldList
        ? `The file itself parsed cleanly, but required business fields are still unmapped: ${missingFieldList}. Review mappings before analysis.`
        : 'The file itself parsed cleanly, but Resilytics could not produce canonical business rows from the current mapping.',
      toneClass: 'border-amber-500/30 bg-amber-500/10 text-amber-100',
    };
  }

  return {
    title: 'The file loaded, but canonical readiness still needs attention.',
    description:
      'Use the diagnostics below to separate raw data cleanup issues from mapping issues, then re-run validation before analysis.',
    toneClass: 'border-amber-500/30 bg-amber-500/10 text-amber-100',
  };
}

function bytesLabel(value?: number | null): string {
  if (!value || value <= 0) {
    return '-';
  }
  const units = ['B', 'KB', 'MB', 'GB'];
  let current = value;
  let unitIndex = 0;
  while (current >= 1024 && unitIndex < units.length - 1) {
    current /= 1024;
    unitIndex += 1;
  }
  return `${current.toFixed(unitIndex === 0 ? 0 : 1)} ${units[unitIndex]}`;
}

function uploadWorkflowErrorFromApiError(error: unknown): UploadWorkflowErrorDetail | null {
  if (!isApiError(error) || !error.detail) {
    return null;
  }
  return error.detail as UploadWorkflowErrorDetail;
}

function connectorStatusFromApiError(error: unknown): ConnectorOnboardingStatusResponse | null {
  if (!isApiError(error) || !error.detail) {
    return null;
  }
  const payload = error.detail as Record<string, unknown>;
  const connectorStatus = payload.connector_status;
  if (!connectorStatus || typeof connectorStatus !== 'object') {
    return null;
  }
  return connectorStatus as ConnectorOnboardingStatusResponse;
}

async function downloadTemplate(format: 'csv' | 'xlsx') {
  const token = getAccessToken();
  if (!token) {
    throw new Error('Session expired. Please login again.');
  }

  const response = await fetch(`${getApiBaseUrl()}/api/v1/kpi/warehouse/upload-template?format=${format}`, {
    method: 'GET',
    headers: {
      Authorization: `Bearer ${token}`,
    },
  });

  if (!response.ok) {
    throw new Error((await response.text()) || `Template download failed (${response.status}).`);
  }

  const blob = await response.blob();
  downloadBlob(blob, format === 'csv' ? 'resilytics_upload_template.csv' : 'resilytics_upload_template.xlsx');
}

function StepHeader({ currentStep }: { currentStep: number }) {
  return (
    <div className="grid gap-2 md:grid-cols-7">
      {FILE_STEPS.map((label, index) => {
        const stepNumber = index + 1;
        const isComplete = stepNumber < currentStep;
        const isActive = stepNumber === currentStep;
        return (
          <div
            key={label}
            className={`rounded-2xl border px-3 py-3 text-xs ${
              isActive
                ? 'progress-sheen border-teal-400/40 bg-teal-500/10 text-teal-100'
                : isComplete
                  ? 'border-emerald-500/40 bg-emerald-500/10 text-emerald-100'
                  : 'border-slate-700 bg-slate-950/50 text-slate-400'
            }`}
          >
            <div className="mb-1 flex items-center gap-2">
              <span className="inline-flex h-6 w-6 items-center justify-center rounded-full border border-current/30 text-[11px] font-semibold">
                {isComplete ? <CheckCircle2 size={12} /> : stepNumber}
              </span>
              <span className="font-semibold uppercase tracking-[0.08em]">Step {stepNumber}</span>
            </div>
            <p className="text-[11px] leading-5">{label}</p>
          </div>
        );
      })}
    </div>
  );
}

export function UploadWorkflowWizard({
  status,
  connectorCatalog,
  isAdmin,
  replaceLiveMode = false,
  allowSampleChoice = true,
}: UploadWorkflowWizardProps) {
  const navigate = useNavigate();
  const [searchParams, setSearchParams] = useSearchParams();
  const queryClient = useQueryClient();
  const previewMutation = useUploadWorkflowPreview();
  const validateMutation = useUploadWorkflowValidate();
  const uploadMutation = useWorkspaceUpload();
  const sampleMutation = useLoadSampleDataset();
  const connectorMutation = useConnectorAutoOnboard();
  const connectorRetryMutation = useConnectorRetryOnboard();
  const connectorOAuthMutation = useConnectorOAuthStart();

  const [sourceChoice, setSourceChoice] = useState<SourceChoice>('file');
  const [currentStep, setCurrentStep] = useState(1);
  const [file, setFile] = useState<File | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [connectorNotice, setConnectorNotice] = useState<string | null>(null);
  const [errorDetail, setErrorDetail] = useState<UploadWorkflowErrorDetail | null>(null);
  const [downloadingTemplate, setDownloadingTemplate] = useState<null | 'csv' | 'xlsx'>(null);
  const [mappingSelection, setMappingSelection] = useState<Record<string, string>>({});
  const [previewData, setPreviewData] = useState<UploadWorkflowResponse | null>(null);
  const [validationData, setValidationData] = useState<UploadWorkflowResponse | null>(null);
  const [uploadResult, setUploadResult] = useState<OnboardingUploadResponse | null>(null);
  const [processingStageIndex, setProcessingStageIndex] = useState(0);
  const [expandedSchemaColumns, setExpandedSchemaColumns] = useState<Record<string, boolean>>({});
  const [expandedCanonicalRows, setExpandedCanonicalRows] = useState<Record<number, boolean>>({});
  const [showAllSchemaColumns, setShowAllSchemaColumns] = useState(false);
  const [showAllQualityIssues, setShowAllQualityIssues] = useState(false);
  const [showAllCanonicalRows, setShowAllCanonicalRows] = useState(false);
  const [selectedConnector, setSelectedConnector] = useState<string | null>(null);
  const [connectorForm, setConnectorForm] = useState<Record<string, string>>({});
  const [connectorResult, setConnectorResult] = useState<ConnectorAutoOnboardResponse | null>(null);
  const [connectorSession, setConnectorSession] = useState(() => readConnectorOnboardingState());

  const connectorItems = useMemo(() => connectorCatalog?.connectors || [], [connectorCatalog]);
  const connectorTemplates = useMemo(() => connectorCatalog?.templates || {}, [connectorCatalog]);
  const selectedConnectorMeta = connectorItems.find((item) => item.key === selectedConnector) || null;
  const selectedConnectorTemplate = selectedConnector ? connectorTemplates[selectedConnector] || null : null;
  const selectedConnectorDefinition = selectedConnector ? CONNECTOR_ONBOARDING_DEFINITIONS[selectedConnector] : undefined;
  const selectedConnectorMappingFields = useMemo(
    () => buildConnectorMappings(selectedConnectorTemplate),
    [selectedConnectorTemplate],
  );
  const connectorStatusQuery = useConnectorOnboardingStatus(
    connectorSession?.connectorId,
    sourceChoice === 'connector' || Boolean(connectorSession),
  );
  const connectorStatus = (connectorStatusQuery.data || connectorResult?.connector_status || null) as ConnectorOnboardingStatusResponse | null;
  const connectorError = connectorStatus?.source_health?.error || null;
  const connectorRecoveryActions = (connectorStatus?.source_health?.recovery_actions || connectorError?.actions || []) as ConnectorRecoveryAction[];
  const oauthQueryStatus = searchParams.get('connector_oauth');
  const selectedOauthStrategy = selectedConnectorDefinition?.oauthStrategy || null;
  const onboardingDestination = useMemo(
    () => resolveWorkspaceRoute(status.onboarding_destination, '/dashboard/onboarding'),
    [status.onboarding_destination],
  );
  const decisionDestination = useMemo(
    () =>
      resolveWorkspaceRoute(
        status.recommended_route || status.decision_os_destination,
        status.has_data ? '/dashboard/business-health' : onboardingDestination,
      ),
    [onboardingDestination, status.decision_os_destination, status.has_data, status.recommended_route],
  );
  const oauthConnectorReadyForSync =
    Boolean(selectedOauthStrategy) &&
    connectorStatus?.auth_status?.connection_state === 'connected' &&
    !connectorStatus?.ingestion_job?.job_id &&
    !['SYNC_COMPLETE', 'SYNCING', 'RETRYING'].includes(String(connectorStatus?.lifecycle_state || '').toUpperCase());

  useEffect(() => {
    if (!uploadMutation.isPending) {
      setProcessingStageIndex(0);
      return;
    }
    const interval = window.setInterval(() => {
      setProcessingStageIndex((previous) => Math.min(previous + 1, PROCESSING_STAGES.length - 1));
    }, 1100);
    return () => window.clearInterval(interval);
  }, [uploadMutation.isPending]);

  useEffect(() => {
    if (!previewData) {
      return;
    }
    setMappingSelection(buildMappingSelection(previewData));
  }, [previewData]);

  useEffect(() => {
    setShowAllSchemaColumns(false);
  }, [previewData]);

  useEffect(() => {
    setShowAllQualityIssues(false);
    setShowAllCanonicalRows(false);
  }, [validationData]);

  useEffect(() => {
    if (!oauthQueryStatus) {
      return;
    }
    const connectorIdParam = Number(searchParams.get('connector_id') || 0);
    const connectorTypeParam = searchParams.get('connector_type');
    const oauthMessage = searchParams.get('message');
    if (connectorIdParam > 0 && connectorTypeParam) {
      const nextState = {
        connectorId: connectorIdParam,
        connectorType: connectorTypeParam,
      };
      setConnectorSession(nextState);
      saveConnectorOnboardingState(nextState.connectorId, nextState.connectorType);
      setSelectedConnector(connectorTypeParam);
      setSourceChoice('connector');
      setCurrentStep(2);
    }
    if (oauthQueryStatus === 'success') {
      setConnectorNotice(oauthMessage || 'Connector authorization connected. Review the status card, then queue the first sync.');
      setError(null);
    } else if (oauthQueryStatus === 'error') {
      setConnectorNotice(null);
      setError(oauthMessage || 'Connector authorization failed.');
    }
    const nextParams = new URLSearchParams(searchParams);
    nextParams.delete('connector_oauth');
    nextParams.delete('connector_id');
    nextParams.delete('connector_type');
    nextParams.delete('message');
    setSearchParams(nextParams, { replace: true });
  }, [oauthQueryStatus, searchParams, setSearchParams]);

  useEffect(() => {
    if (sourceChoice !== 'connector') {
      return;
    }
    if (connectorSession?.connectorType) {
      return;
    }
    const defaultConnector = connectorItems.find((item) => Boolean(CONNECTOR_ONBOARDING_DEFINITIONS[item.key])) || connectorItems[0];
    if (!defaultConnector) {
      return;
    }
    setSelectedConnector((previous) => previous || defaultConnector.key);
  }, [connectorItems, connectorSession?.connectorType, sourceChoice]);

  useEffect(() => {
    if (!connectorSession || status.has_data) {
      return;
    }
    setSourceChoice('connector');
    setCurrentStep(2);
    if (connectorSession.connectorType) {
      setSelectedConnector(connectorSession.connectorType);
    }
  }, [connectorSession, status.has_data]);

  useEffect(() => {
    if (!selectedConnector) {
      return;
    }
    setConnectorForm(buildConnectorForm(CONNECTOR_ONBOARDING_DEFINITIONS[selectedConnector]));
    setConnectorResult(null);
  }, [selectedConnector]);

  useEffect(() => {
    const lifecycle = connectorStatus?.lifecycle_state;
    if (lifecycle && ['SYNC_COMPLETE', 'SYNC_FAILED', 'RETRYING', 'SYNCING'].includes(lifecycle)) {
      void queryClient.invalidateQueries({ queryKey: ['workspace-status'] });
    }
  }, [connectorStatus?.lifecycle_state, queryClient]);

  useEffect(() => {
    if (connectorStatus?.connector?.connector_type) {
      setSelectedConnector((previous) => previous || connectorStatus.connector?.connector_type || null);
    }
    if (connectorStatus?.connector?.id && connectorStatus.connector.connector_type) {
      const nextState = {
        connectorId: connectorStatus.connector.id,
        connectorType: connectorStatus.connector.connector_type,
      };
      setConnectorSession(nextState);
      saveConnectorOnboardingState(nextState.connectorId, nextState.connectorType);
    }
  }, [connectorStatus?.connector?.connector_type, connectorStatus?.connector?.id]);

  useEffect(() => {
    if (connectorStatus?.activation_payload) {
      saveActivationPayload(connectorStatus.activation_payload);
      clearConnectorOnboardingState();
      setConnectorSession(null);
      navigate('/dashboard/activation', { replace: true });
      return;
    }
    if (connectorStatus?.lifecycle_state === 'SYNC_COMPLETE' && status.has_data) {
      clearConnectorOnboardingState();
      setConnectorSession(null);
      navigate(decisionDestination, { replace: true });
    }
  }, [connectorStatus?.activation_payload, connectorStatus?.lifecycle_state, decisionDestination, navigate, status.has_data]);

  const availableColumns = useMemo(() => previewData?.schema_preview.columns.map((column) => column.name) ?? [], [previewData]);
  const mappingPayload = useMemo(() => buildMappingPayload(mappingSelection), [mappingSelection]);
  const visibleSchemaColumns = useMemo(
    () =>
      previewData?.schema_preview.columns.slice(
        0,
        showAllSchemaColumns ? previewData.schema_preview.columns.length : SCHEMA_PREVIEW_VISIBLE_COUNT,
      ) ?? [],
    [previewData, showAllSchemaColumns],
  );
  const hiddenSchemaColumnCount = Math.max((previewData?.schema_preview.columns.length ?? 0) - visibleSchemaColumns.length, 0);
  const visibleQualityIssues = useMemo(
    () =>
      validationData?.quality_issues.slice(
        0,
        showAllQualityIssues ? validationData.quality_issues.length : QUALITY_ISSUES_VISIBLE_COUNT,
      ) ?? [],
    [showAllQualityIssues, validationData],
  );
  const hiddenQualityIssueCount = Math.max((validationData?.quality_issues.length ?? 0) - visibleQualityIssues.length, 0);
  const visibleCanonicalPreviewRows = useMemo(
    () =>
      validationData?.canonical_preview_rows.slice(
        0,
        showAllCanonicalRows ? validationData.canonical_preview_rows.length : CANONICAL_PREVIEW_VISIBLE_COUNT,
      ) ?? [],
    [showAllCanonicalRows, validationData],
  );
  const hiddenCanonicalPreviewCount = Math.max(
    (validationData?.canonical_preview_rows.length ?? 0) - visibleCanonicalPreviewRows.length,
    0,
  );
  const validationStateSummary = useMemo(() => summarizeValidationState(validationData), [validationData]);
  const pipelineStages = PROCESSING_STAGES.map((label, index) => ({
    label,
    description: PROCESSING_STAGE_DETAILS[index],
    status: (
      uploadMutation.isSuccess || uploadResult
        ? 'done'
        : uploadMutation.isPending && index <= processingStageIndex
          ? index === processingStageIndex
            ? 'active'
            : 'done'
          : 'pending'
    ) as 'pending' | 'active' | 'done',
  }));

  const resetFileFlow = () => {
    setCurrentStep(1);
    setFile(null);
    setError(null);
    setErrorDetail(null);
    setPreviewData(null);
    setValidationData(null);
    setUploadResult(null);
    setMappingSelection({});
    setExpandedSchemaColumns({});
    setExpandedCanonicalRows({});
    setShowAllSchemaColumns(false);
    setShowAllQualityIssues(false);
    setShowAllCanonicalRows(false);
  };

  const resetConnectorFlow = () => {
    setCurrentStep(1);
    setError(null);
    setConnectorNotice(null);
    setErrorDetail(null);
    setConnectorResult(null);
  };

  const handleDownloadTemplate = async (format: 'csv' | 'xlsx') => {
    if (downloadingTemplate) {
      return;
    }
    setError(null);
    setErrorDetail(null);
    setDownloadingTemplate(format);
    try {
      await downloadTemplate(format);
    } catch (templateError) {
      setError(templateError instanceof Error ? templateError.message : 'Template download failed.');
    } finally {
      setDownloadingTemplate(null);
    }
  };

  const handlePreview = async () => {
    if (!file || previewMutation.isPending) {
      return;
    }
    if (!hasAllowedExtension(file.name)) {
      setError('Unsupported file. Upload .csv, .xlsx, or .xls.');
      setErrorDetail(null);
      return;
    }
    if (file.size > MAX_UPLOAD_FILE_BYTES) {
      setError(`This file is too large for browser upload (${bytesLabel(file.size)}). Split the file or use connector ingestion.`);
      setErrorDetail({
        title: 'File exceeds the supported upload size',
        message: 'Use a smaller file, split the dataset, or connect the source system directly.',
        file_diagnostics: {
          file_name: file.name,
          file_size_bytes: file.size,
          max_size_bytes: MAX_UPLOAD_FILE_BYTES,
        },
        remediation_hints: [
          'Split the dataset into smaller files and upload sequentially.',
          'Use connector onboarding for large operational data sources.',
        ],
        recovery_actions: [
          { kind: 'reupload_file', label: 'Choose another file' },
          { kind: 'switch_to_connector_onboarding', label: 'Connect a data source' },
          { kind: 'load_sample_dataset', label: 'Explore sample dataset' },
        ],
      });
      return;
    }

    setError(null);
    setErrorDetail(null);
    setValidationData(null);
    setUploadResult(null);
    try {
      const payload = await previewMutation.mutateAsync({ file });
      setPreviewData(payload);
      setExpandedSchemaColumns({});
      setCurrentStep(3);
    } catch (previewError) {
      setErrorDetail(uploadWorkflowErrorFromApiError(previewError));
      setError(resolveWorkflowErrorMessage(previewError, 'Schema preview failed.'));
    }
  };

  const handleValidate = async () => {
    if (!file || validateMutation.isPending) {
      return;
    }

    setError(null);
    setErrorDetail(null);
    try {
      const payload = await validateMutation.mutateAsync({ file, mapping: mappingPayload });
      setValidationData(payload);
      setExpandedCanonicalRows({});
      setCurrentStep(5);
    } catch (validationError) {
      setErrorDetail(uploadWorkflowErrorFromApiError(validationError));
      setError(resolveWorkflowErrorMessage(validationError, 'Validation failed.'));
    }
  };

  const handleRunAnalysis = async () => {
    if (!file || uploadMutation.isPending) {
      return;
    }

    setError(null);
    setErrorDetail(null);
    setCurrentStep(6);
    try {
      const payload = await uploadMutation.mutateAsync({ file, mapping: mappingPayload });
      saveActivationPayload(payload);
      setUploadResult(payload);
      setCurrentStep(7);
      navigate('/dashboard/activation', { replace: true });
    } catch (uploadError) {
      setErrorDetail(uploadWorkflowErrorFromApiError(uploadError));
      setError(resolveWorkflowErrorMessage(uploadError, 'Upload failed.'));
      setCurrentStep(5);
    }
  };

  const handleLoadSample = async () => {
    if (sampleMutation.isPending) {
      return;
    }
    setError(null);
    setConnectorNotice(null);
    setErrorDetail(null);
    try {
      const response = await sampleMutation.mutateAsync();
      navigate(
        resolveWorkspaceRoute(
          response.destination || response.workspace_status?.recommended_route || response.workspace_status?.decision_os_destination,
          decisionDestination,
        ),
        { replace: true },
      );
    } catch (sampleError) {
      setError(resolveWorkflowErrorMessage(sampleError, 'Sample dataset load failed.'));
    }
  };

  const handleConnectorSubmit = async () => {
    if (!selectedConnector || connectorMutation.isPending) {
      return;
    }

    const definition = CONNECTOR_ONBOARDING_DEFINITIONS[selectedConnector];
    if (!definition) {
      navigate(`/dashboard/data-upload?mode=connector&connector=${encodeURIComponent(selectedConnector)}`);
      return;
    }

    const missingField = definition.fields.find((field) => field.required && !String(connectorForm[field.key] || '').trim());
    if (missingField) {
      setError(`${missingField.label} is required before the connector can be tested.`);
      return;
    }

    const config = definition.fields.reduce<Record<string, string>>((acc, field) => {
      const value = String(connectorForm[field.key] || '').trim();
      if (value) {
        acc[field.key] = value;
      }
      return acc;
    }, {});

    setError(null);
    setConnectorNotice(null);
    setErrorDetail(null);
    try {
      const payload = await connectorMutation.mutateAsync({
        connector_type: selectedConnector,
        display_name: connectorForm.display_name?.trim() || prettyConnectorLabel(selectedConnectorMeta),
        source_name: connectorForm.source_name?.trim() || `${selectedConnector}_source`,
        config,
        refresh_warehouse: true,
      });
      setConnectorResult(payload);
      if (payload.connector?.id && payload.connector.connector_type) {
        const nextState = {
          connectorId: payload.connector.id,
          connectorType: payload.connector.connector_type,
        };
        setConnectorSession(nextState);
        saveConnectorOnboardingState(nextState.connectorId, nextState.connectorType);
      }
    } catch (connectorError) {
      const failedStatus = connectorStatusFromApiError(connectorError);
      if (failedStatus?.connector?.id && failedStatus.connector.connector_type) {
        const nextState = {
          connectorId: failedStatus.connector.id,
          connectorType: failedStatus.connector.connector_type,
        };
        setConnectorSession(nextState);
        saveConnectorOnboardingState(nextState.connectorId, nextState.connectorType);
        setConnectorResult({
          company_id: status.company_id,
          connector: failedStatus.connector,
          onboarding_status: 'failed',
          connector_status: failedStatus,
          ingestion_job: failedStatus.ingestion_job,
        });
      }
      setErrorDetail(null);
      setError(resolveWorkflowErrorMessage(connectorError, 'Connector onboarding failed.'));
    }
  };

  const handleConnectorOAuthStart = async () => {
    if (!selectedConnector || !selectedOauthStrategy || connectorOAuthMutation.isPending) {
      return;
    }

    setError(null);
    setConnectorNotice(null);
    setErrorDetail(null);
    try {
      const payload = await connectorOAuthMutation.mutateAsync({
        provider: selectedOauthStrategy,
        connector_id:
          connectorSession?.connectorType === selectedOauthStrategy
            ? connectorSession.connectorId
            : connectorStatus?.connector?.connector_type === selectedOauthStrategy
              ? connectorStatus.connector.id
              : null,
        display_name: connectorForm.display_name?.trim() || prettyConnectorLabel(selectedConnectorMeta),
        source_name: connectorForm.source_name?.trim() || `${selectedConnector}_source`,
        frontend_return_path: '/dashboard/onboarding',
        config: buildConnectorOAuthConfig(selectedConnector, connectorForm),
        login_base_url: connectorForm.login_base_url?.trim() || null,
      });
      if (payload.connector?.id && payload.connector.connector_type) {
        const nextState = {
          connectorId: payload.connector.id,
          connectorType: payload.connector.connector_type,
        };
        setConnectorSession(nextState);
        saveConnectorOnboardingState(nextState.connectorId, nextState.connectorType);
      }
      window.location.assign(payload.authorization_url);
    } catch (oauthError) {
      setError(
        resolveWorkflowErrorMessage(
          oauthError,
          `${prettyConnectorLabel(selectedConnectorMeta)} authorization could not be started.`,
        ),
      );
    }
  };

  const handleConnectorRetry = async () => {
    const connectorId = connectorStatus?.connector?.id;
    if (!connectorId || connectorRetryMutation.isPending) {
      return;
    }
    setError(null);
    setConnectorNotice(null);
    setErrorDetail(null);
    try {
      const payload = await connectorRetryMutation.mutateAsync(connectorId);
      setConnectorResult(payload);
      if (payload.connector?.id && payload.connector.connector_type) {
        const nextState = {
          connectorId: payload.connector.id,
          connectorType: payload.connector.connector_type,
        };
        setConnectorSession(nextState);
        saveConnectorOnboardingState(nextState.connectorId, nextState.connectorType);
      }
      void queryClient.invalidateQueries({ queryKey: ['connector-onboarding-status', connectorId] });
    } catch (retryError) {
      const failedStatus = connectorStatusFromApiError(retryError);
      if (failedStatus?.connector?.id && failedStatus.connector.connector_type) {
        setConnectorResult({
          company_id: status.company_id,
          connector: failedStatus.connector,
          onboarding_status: 'failed',
          connector_status: failedStatus,
          ingestion_job: failedStatus.ingestion_job,
        });
      }
      setErrorDetail(null);
      setError(resolveWorkflowErrorMessage(retryError, 'Connector retry failed.'));
    }
  };

  const handleUploadRecoveryAction = async (action: UploadWorkflowRecoveryAction) => {
    switch (action.kind) {
      case 'reupload_file':
        document.querySelector('[data-upload-file-input]')?.scrollIntoView({ behavior: 'smooth', block: 'center' });
        return;
      case 'download_template_csv':
        await handleDownloadTemplate('csv');
        return;
      case 'switch_to_connector_onboarding':
        resetFileFlow();
        setSourceChoice('connector');
        setCurrentStep(2);
        return;
      case 'load_sample_dataset':
        await handleLoadSample();
        return;
      default:
        return;
    }
  };

  const handleConnectorRecoveryAction = (action: ConnectorRecoveryAction) => {
    switch (action.kind) {
      case 'retry_sync':
      case 'retry_validation':
        void handleConnectorRetry();
        return;
      case 'edit_credentials':
        document.querySelector('[data-connector-config]')?.scrollIntoView({ behavior: 'smooth', block: 'start' });
        return;
      case 'switch_to_file_upload':
        clearConnectorOnboardingState();
        setConnectorSession(null);
        setConnectorResult(null);
        setSelectedConnector(null);
        setSourceChoice('file');
        setCurrentStep(2);
        return;
      case 'open_advanced_workspace':
        if (selectedConnector) {
          navigate(`/dashboard/data-upload?mode=connector&connector=${encodeURIComponent(selectedConnector)}`);
        }
        return;
      default:
        return;
    }
  };

  return (
    <div className="space-y-6">
      {error ? <StateBlock title="Onboarding action failed" description={error} tone="danger" /> : null}
      {connectorNotice ? <StateBlock title="Connector authorization updated" description={connectorNotice} tone="success" /> : null}
      {errorDetail ? (
        <Panel
          title={errorDetail.title || 'Upload diagnostics'}
          subtitle="The file could not be processed safely. Review the diagnostics below and use one of the recovery actions."
        >
          <div className="space-y-4 text-sm text-slate-300">
            {errorDetail.file_diagnostics ? (
              <div className="grid gap-3 rounded-2xl border border-slate-700 bg-slate-950/40 p-4 md:grid-cols-2 xl:grid-cols-3">
                <div>
                  <p className="text-[11px] uppercase tracking-[0.24em] text-slate-500">Format</p>
                  <p className="mt-1 font-medium text-slate-100">
                    {(errorDetail.file_diagnostics.detected_format || file?.name?.split('.').pop() || '-').toUpperCase()}
                  </p>
                </div>
                <div>
                  <p className="text-[11px] uppercase tracking-[0.24em] text-slate-500">Encoding</p>
                  <p className="mt-1 font-medium text-slate-100">{errorDetail.file_diagnostics.encoding || '-'}</p>
                </div>
                <div>
                  <p className="text-[11px] uppercase tracking-[0.24em] text-slate-500">Delimiter</p>
                  <p className="mt-1 font-medium text-slate-100">{errorDetail.file_diagnostics.delimiter || '-'}</p>
                </div>
                <div>
                  <p className="text-[11px] uppercase tracking-[0.24em] text-slate-500">Header row</p>
                  <p className="mt-1 font-medium text-slate-100">
                    {errorDetail.file_diagnostics.header_detected === undefined
                      ? '-'
                      : errorDetail.file_diagnostics.header_detected
                        ? 'Detected'
                        : 'Missing'}
                  </p>
                </div>
                <div>
                  <p className="text-[11px] uppercase tracking-[0.24em] text-slate-500">File size</p>
                  <p className="mt-1 font-medium text-slate-100">{bytesLabel(errorDetail.file_diagnostics.file_size_bytes)}</p>
                </div>
                <div>
                  <p className="text-[11px] uppercase tracking-[0.24em] text-slate-500">Max safe upload</p>
                  <p className="mt-1 font-medium text-slate-100">{bytesLabel(errorDetail.file_diagnostics.max_size_bytes)}</p>
                </div>
              </div>
            ) : null}

            {errorDetail.duplicate_columns?.length ? (
              <div className="rounded-2xl border border-amber-500/30 bg-amber-500/10 p-4">
                <p className="font-semibold text-amber-100">Duplicate columns</p>
                <p className="mt-2 text-amber-50">{errorDetail.duplicate_columns.join(', ')}</p>
              </div>
            ) : null}

            {errorDetail.date_diagnostics?.length ? (
              <div className="space-y-3 rounded-2xl border border-amber-500/30 bg-amber-500/10 p-4">
                <div>
                  <p className="font-semibold text-amber-100">Ambiguous date formats were blocked</p>
                  <p className="mt-2 text-sm text-amber-50">
                    Resilytics will not guess whether values like 03/04/2026 mean March 4 or April 3. Use an explicit
                    format such as YYYY-MM-DD before retrying.
                  </p>
                </div>
                {errorDetail.date_diagnostics.map((diagnostic, index) => (
                  <div key={`${diagnostic.field_name || 'date'}-${index}`} className="rounded-xl border border-amber-400/20 bg-slate-950/30 p-3">
                    <p className="text-sm font-semibold text-slate-100">{diagnostic.field_name || 'Date field'}</p>
                    <p className="mt-2 text-xs text-slate-300">
                      {formatCount(diagnostic.affected_rows)} ambiguous rows
                      {diagnostic.sample_rows?.length ? ` | Sample rows ${diagnostic.sample_rows.join(', ')}` : ''}
                    </p>
                    {diagnostic.sample_values?.length ? (
                      <p className="mt-2 text-xs text-slate-300">Sample values: {diagnostic.sample_values.map((value) => String(value)).join(', ')}</p>
                    ) : null}
                  </div>
                ))}
              </div>
            ) : null}

            {errorDetail.row_samples?.length ? (
              <div className="space-y-3 rounded-2xl border border-slate-700 bg-slate-950/40 p-4">
                <div>
                  <p className="text-sm font-semibold text-slate-100">Problematic row samples</p>
                  <p className="mt-1 text-xs text-slate-400">Use these examples to locate and fix issues in the source file.</p>
                </div>
                <div className="space-y-3">
                  {errorDetail.row_samples.slice(0, 5).map((sample, index) => (
                    <div key={`${sample.row_number || index}-${sample.issue || 'issue'}`} className="rounded-xl border border-slate-700 bg-slate-950/70 p-3">
                      <div className="flex flex-wrap items-center gap-2 text-xs text-slate-400">
                        <span className="font-semibold text-slate-100">Row {sample.row_number || '-'}</span>
                        <span className="rounded-full border border-slate-600 px-2 py-0.5 uppercase tracking-[0.18em] text-[10px]">
                          {sample.issue?.replace(/_/g, ' ') || 'issue'}
                        </span>
                      </div>
                      {sample.message ? <p className="mt-2 text-sm text-slate-200">{sample.message}</p> : null}
                      {sample.values ? (
                        <pre className="mt-3 overflow-x-auto rounded-lg border border-slate-800 bg-slate-950/80 p-3 text-[11px] leading-5 text-slate-300">
                          {JSON.stringify(sample.values, null, 2)}
                        </pre>
                      ) : null}
                    </div>
                  ))}
                </div>
              </div>
            ) : null}

            {errorDetail.remediation_hints?.length ? (
              <div className="rounded-2xl border border-slate-700 bg-slate-950/40 p-4">
                <p className="text-sm font-semibold text-slate-100">How to fix it</p>
                <ul className="mt-3 space-y-2 text-sm text-slate-300">
                  {errorDetail.remediation_hints.map((hint) => (
                    <li key={hint} className="flex gap-2">
                      <span className="mt-1 h-1.5 w-1.5 rounded-full bg-teal-300" />
                      <span>{hint}</span>
                    </li>
                  ))}
                </ul>
              </div>
            ) : null}

            {errorDetail.recovery_actions?.length ? (
              <div className="flex flex-wrap gap-2">
                {errorDetail.recovery_actions.map((action) => (
                  <button
                    key={action.kind}
                    type="button"
                    onClick={() => void handleUploadRecoveryAction(action)}
                    className="rounded-lg border border-slate-700 px-3 py-2 text-xs font-semibold text-slate-100 hover:border-slate-500"
                  >
                    {action.label}
                  </button>
                ))}
              </div>
            ) : null}
          </div>
        </Panel>
      ) : null}

      <Panel
        title="Guided data onboarding"
        subtitle={
          replaceLiveMode && status.data_state === 'sample_data'
            ? 'Replace the sample workspace with your company dataset. Resilytics will preserve the guided workflow, but future insights will be based on your uploaded data.'
            : 'Resilytics converts uploaded operational data into a canonical model, validates quality, and then computes decision intelligence.'
        }
      >
        <div className="space-y-6">
          {replaceLiveMode && status.data_state === 'sample_data' ? (
            <div className="rounded-2xl border border-teal-500/30 bg-teal-500/10 p-4 text-sm text-slate-100">
              <p className="font-semibold">Sample workspace detected</p>
              <p className="mt-2 leading-6 text-slate-200">
                Upload or connect company data to replace the sample dataset. Once modeling completes, Resilytics will
                confirm the trust upgrade before opening the live Decision OS.
              </p>
            </div>
          ) : null}
          <div className={`rounded-2xl border p-4 ${workspaceStatusToneClass(status.data_state)}`}>
            <p className="text-[11px] uppercase tracking-[0.24em] text-current/70">Workspace status</p>
            <p className="mt-2 text-sm font-semibold text-slate-100">{workspaceStatusHeadline(status, replaceLiveMode)}</p>
            <p className="mt-2 text-sm leading-6 text-slate-300">
              {status.data_state_reason || 'Choose a source, validate the dataset, and Resilytics will unlock the Decision OS only after the workspace is safe to use.'}
            </p>
            {status.data_state_next_action ? (
              <p className="mt-2 text-xs font-medium text-slate-200">Next action: {status.data_state_next_action}</p>
            ) : null}
          </div>
          <StepHeader currentStep={currentStep} />

          <section className="grid gap-4 xl:grid-cols-[1.15fr_0.85fr]">
            <div className="space-y-4">
              <div className="grid gap-4 md:grid-cols-3">
                {[
                  {
                    key: 'file',
                    title: 'Upload file',
                    description: 'Best for first-run onboarding with CSV or Excel.',
                    icon: FileSpreadsheet,
                  },
                  {
                    key: 'connector',
                    title: 'Connect source',
                    description: 'Use recurring connectors for production syncs.',
                    icon: PlugZap,
                  },
                  allowSampleChoice
                    ? {
                        key: 'sample',
                        title: 'Explore sample',
                        description: 'See the Decision OS with bundled demo data.',
                        icon: Sparkles,
                      }
                    : null,
                ]
                  .filter(
                    (
                      choice,
                    ): choice is {
                      key: string;
                      title: string;
                      description: string;
                      icon: typeof FileSpreadsheet;
                    } => Boolean(choice),
                  )
                  .map((choice) => {
                  const Icon = choice.icon;
                  const active = sourceChoice === choice.key;
                  return (
                    <button
                      key={choice.key}
                      type="button"
                      onClick={() => {
                        resetFileFlow();
                        resetConnectorFlow();
                        setSourceChoice(choice.key as SourceChoice);
                        setCurrentStep(2);
                      }}
                      className={`rounded-2xl border p-4 text-left transition ${
                        active ? 'border-teal-400/40 bg-teal-500/10' : 'border-slate-700 bg-slate-950/40 hover:border-slate-500'
                      }`}
                    >
                      <div className="mb-3 inline-flex h-10 w-10 items-center justify-center rounded-full border border-current/20 text-teal-200">
                        <Icon size={18} />
                      </div>
                      <h3 className="text-sm font-semibold text-slate-100">{choice.title}</h3>
                      <p className="mt-2 text-xs leading-6 text-slate-400">{choice.description}</p>
                    </button>
                  );
                  })}
              </div>

              {sourceChoice === 'file' ? (
                <div className="space-y-4 rounded-2xl border border-slate-700 bg-slate-950/40 p-5">
                  <div className="flex flex-wrap gap-2">
                    <button
                      type="button"
                      onClick={() => handleDownloadTemplate('csv')}
                      disabled={Boolean(downloadingTemplate)}
                      className="rounded-lg border border-slate-700 px-3 py-2 text-xs font-semibold text-slate-100 hover:border-slate-500 disabled:opacity-60"
                    >
                      {downloadingTemplate === 'csv' ? 'Downloading CSV...' : 'Download CSV template'}
                    </button>
                    <button
                      type="button"
                      onClick={() => handleDownloadTemplate('xlsx')}
                      disabled={Boolean(downloadingTemplate)}
                      className="rounded-lg border border-slate-700 px-3 py-2 text-xs font-semibold text-slate-100 hover:border-slate-500 disabled:opacity-60"
                    >
                      {downloadingTemplate === 'xlsx' ? 'Downloading Excel...' : 'Download Excel template'}
                    </button>
                  </div>

                  <div className="rounded-xl border border-slate-700 bg-slate-950/70 p-4">
                    <p className="text-sm font-semibold text-slate-100">Step 2. Upload file</p>
                    <p className="mt-2 text-sm text-slate-400">
                      Supported formats: CSV, XLSX, XLS. Upload dated sales or transaction data to unlock Business Health,
                      Risk Drivers, simulations, and decision recommendations. Use explicit dates like YYYY-MM-DD so the
                      platform never has to guess month and day ordering.
                    </p>
                    <label className="mt-4 block space-y-2">
                      <span className="text-sm font-medium text-slate-200">Select dataset</span>
                      <input
                        data-upload-file-input
                        type="file"
                        accept=".csv,.xlsx,.xls,text/csv,application/vnd.ms-excel,application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
                        onChange={(event) => {
                          const nextFile = event.target.files?.[0] ?? null;
                          setFile(nextFile);
                          setError(null);
                          setErrorDetail(null);
                          setPreviewData(null);
                          setValidationData(null);
                          setUploadResult(null);
                          setCurrentStep(2);
                          if (nextFile && nextFile.size > MAX_UPLOAD_FILE_BYTES) {
                            setError(`This file is too large for browser upload (${bytesLabel(nextFile.size)}).`);
                            setErrorDetail({
                              title: 'File exceeds the supported upload size',
                              message: 'Large operational datasets should be split or connected directly from the source system.',
                              file_diagnostics: {
                                file_name: nextFile.name,
                                file_size_bytes: nextFile.size,
                                max_size_bytes: MAX_UPLOAD_FILE_BYTES,
                              },
                              remediation_hints: [
                                'Split the file into smaller date ranges and upload sequentially.',
                                'Use connector onboarding for large recurring data sources.',
                              ],
                              recovery_actions: [
                                { kind: 'switch_to_connector_onboarding', label: 'Connect a data source' },
                                { kind: 'load_sample_dataset', label: 'Explore sample dataset' },
                              ],
                            });
                          }
                        }}
                        className="block w-full rounded-lg border border-slate-700 bg-slate-950/70 px-3 py-2 text-sm text-slate-200 file:mr-3 file:rounded-md file:border-0 file:bg-teal-600 file:px-3 file:py-1.5 file:text-sm file:font-semibold file:text-white hover:file:bg-teal-500"
                      />
                    </label>
                    {file ? <p className="mt-3 text-xs text-slate-400">Selected: {file.name} ({Math.max(1, Math.round(file.size / 1024))} KB)</p> : null}
                    <div className="mt-4 flex flex-wrap gap-2">
                        <button
                          type="button"
                          onClick={handlePreview}
                          disabled={!file || !isAdmin || previewMutation.isPending}
                        className="inline-flex items-center gap-2 rounded-lg bg-teal-600 px-4 py-2.5 text-sm font-semibold text-white hover:bg-teal-500 disabled:opacity-60"
                      >
                        {previewMutation.isPending ? <Loader2 size={16} className="animate-spin" /> : <UploadCloud size={16} />}
                        {previewMutation.isPending ? 'Generating preview...' : 'Preview schema'}
                      </button>
                      {!isAdmin ? <span className="text-xs text-amber-300">Admin access is required to upload or replace tenant data.</span> : null}
                    </div>
                  </div>
                  {previewData ? (
                    <div className="animate-stage-enter space-y-4 rounded-xl border border-slate-700 bg-slate-950/70 p-4">
                      <div className="flex items-center justify-between gap-3">
                        <div>
                          <p className="text-sm font-semibold text-slate-100">Step 3. Preview detected schema</p>
                          <p className="mt-1 text-sm text-slate-400">Review how Resilytics interprets the uploaded columns before data enters the intelligence pipeline.</p>
                        </div>
                        <span className="rounded-full border border-slate-700 bg-slate-950/50 px-3 py-1 text-xs text-slate-300">
                          {previewData.rows_received} rows · {previewData.detected_format.toUpperCase()}
                        </span>
                      </div>
                      <div className="grid gap-3">
                        {visibleSchemaColumns.map((column) => {
                          const isExpanded = expandedSchemaColumns[column.name] ?? false;
                          return (
                            <div key={column.name} className="rounded-xl border border-slate-700 bg-slate-950/40 p-4">
                              <div className="flex flex-wrap items-start justify-between gap-3">
                                <div className="min-w-0 flex-1">
                                  <div className="flex flex-wrap items-center gap-2">
                                    <p className="text-sm font-semibold text-slate-100">{column.name}</p>
                                    <span className="rounded-full border border-slate-700 bg-slate-950/60 px-2.5 py-1 text-[11px] uppercase tracking-wide text-slate-300">
                                      {column.detected_type}
                                    </span>
                                  </div>
                                  <div className="mt-3 grid gap-2 sm:grid-cols-3">
                                    <div className="rounded-lg border border-slate-700 bg-slate-950/50 px-3 py-2">
                                      <p className="text-[11px] uppercase tracking-wide text-slate-400">Missing</p>
                                      <p className={`mt-1 text-sm font-semibold ${completenessTone(column.null_ratio)}`}>
                                        {(column.null_ratio * 100).toFixed(1)}%
                                      </p>
                                    </div>
                                    <div className="rounded-lg border border-slate-700 bg-slate-950/50 px-3 py-2">
                                      <p className="text-[11px] uppercase tracking-wide text-slate-400">Non-null rows</p>
                                      <p className="mt-1 text-sm font-semibold text-slate-100">{column.non_null_count}</p>
                                    </div>
                                    <div className="rounded-lg border border-slate-700 bg-slate-950/50 px-3 py-2">
                                      <p className="text-[11px] uppercase tracking-wide text-slate-400">Row count</p>
                                      <p className="mt-1 text-sm font-semibold text-slate-100">{column.row_count}</p>
                                    </div>
                                  </div>
                                </div>
                                <button
                                  type="button"
                                  onClick={() =>
                                    setExpandedSchemaColumns((previous) => ({
                                      ...previous,
                                      [column.name]: !isExpanded,
                                    }))
                                  }
                                  className="inline-flex items-center gap-2 rounded-lg border border-slate-700 px-3 py-2 text-xs font-semibold text-slate-200 hover:border-slate-500"
                                >
                                  {isExpanded ? 'Hide details' : 'View details'}
                                  {isExpanded ? <ChevronUp size={14} /> : <ChevronDown size={14} />}
                                </button>
                              </div>
                              {isExpanded ? (
                                <div className="mt-4 grid gap-3 border-t border-slate-800 pt-4 lg:grid-cols-[1.2fr_0.8fr]">
                                  <div className="rounded-xl border border-slate-700 bg-slate-950/50 p-3">
                                    <p className="text-xs uppercase tracking-wide text-slate-400">Sample values</p>
                                    <div className="mt-3 flex flex-wrap gap-2">
                                      {column.sample_values.length ? (
                                        column.sample_values.map((value, index) => (
                                          <span
                                            key={`${column.name}-sample-${index}`}
                                            className="rounded-full border border-slate-700 bg-slate-950/60 px-3 py-1 text-xs text-slate-300"
                                          >
                                            {String(value ?? 'null')}
                                          </span>
                                        ))
                                      ) : (
                                        <span className="text-sm text-slate-400">No sample values available.</span>
                                      )}
                                    </div>
                                  </div>
                                  <div className="rounded-xl border border-slate-700 bg-slate-950/50 p-3">
                                    <p className="text-xs uppercase tracking-wide text-slate-400">Column readiness</p>
                                    <p className="mt-3 text-sm text-slate-300">
                                      {column.null_ratio >= 0.4
                                        ? 'High null rate. Review whether this field should drive canonical mapping.'
                                        : column.null_ratio >= 0.15
                                          ? 'Usable, but some records may require cleanup before analysis.'
                                          : 'Healthy coverage for the onboarding workflow.'}
                                    </p>
                                  </div>
                                </div>
                              ) : null}
                            </div>
                          );
                        })}
                      </div>
                      {hiddenSchemaColumnCount > 0 ? (
                        <button
                          type="button"
                          onClick={() => setShowAllSchemaColumns((previous) => !previous)}
                          className="inline-flex items-center gap-2 rounded-lg border border-slate-700 px-4 py-2 text-sm font-semibold text-slate-100 hover:border-slate-500"
                        >
                          {showAllSchemaColumns ? 'Show fewer columns' : `Show ${hiddenSchemaColumnCount} more columns`}
                          {showAllSchemaColumns ? <ChevronUp size={16} /> : <ChevronDown size={16} />}
                        </button>
                      ) : null}
                      <button type="button" onClick={() => setCurrentStep(4)} className="inline-flex items-center gap-2 rounded-lg border border-slate-700 px-4 py-2 text-sm font-semibold text-slate-100 hover:border-slate-500">
                        Continue to mapping
                        <ArrowRight size={16} />
                      </button>
                    </div>
                  ) : null}

                  {previewData && currentStep >= 4 ? (
                    <div className="animate-stage-enter space-y-4 rounded-xl border border-slate-700 bg-slate-950/70 p-4">
                      <div>
                        <p className="text-sm font-semibold text-slate-100">Step 4. Confirm or edit mappings</p>
                        <p className="mt-1 text-sm text-slate-400">Adjust how detected columns map into the Resilytics canonical model before validation.</p>
                      </div>
                      <div className="grid gap-3">
                        {CANONICAL_FIELDS.map((field) => (
                          <div key={field} className="grid gap-3 rounded-xl border border-slate-700 bg-slate-950/40 p-3 lg:grid-cols-[0.9fr_1.1fr]">
                            <div className="space-y-2">
                              <div className="flex flex-wrap items-center gap-2">
                                <p className="text-sm font-medium text-slate-100">{FIELD_LABELS[field] || field}</p>
                                <span
                                  className={`rounded-full border px-2.5 py-1 text-[11px] font-semibold ${mappingConfidenceToneClass(
                                    previewData.mapping_confidence?.[field] || 0,
                                    previewData.review_required.includes(field),
                                  )}`}
                                >
                                  {((previewData.mapping_confidence?.[field] || 0) * 100).toFixed(0)}% confidence
                                </span>
                              </div>
                              <p className="text-xs text-slate-400">
                                {previewData.review_required.includes(field)
                                  ? 'Needs review before validation.'
                                  : 'Auto-mapped from detected schema.'}
                              </p>
                            </div>
                            <div className="flex flex-col gap-2 sm:flex-row sm:items-center">
                              <select
                                value={mappingSelection[field] || ''}
                                onChange={(event) => setMappingSelection((previous) => ({ ...previous, [field]: event.target.value }))}
                                className="min-w-0 flex-1 rounded-lg border border-slate-700 bg-slate-950/70 px-3 py-2 text-sm text-slate-100"
                              >
                                <option value="">Leave unmapped</option>
                                {availableColumns.map((column) => (
                                  <option key={`${field}-${column}`} value={column}>{column}</option>
                                ))}
                              </select>
                              <span className={`inline-flex h-fit items-center rounded-full border px-3 py-1 text-xs font-semibold ${
                                previewData.review_required.includes(field)
                                  ? 'border-amber-500/40 bg-amber-500/10 text-amber-200'
                                  : 'border-emerald-500/30 bg-emerald-500/10 text-emerald-200'
                              }`}>
                                {previewData.review_required.includes(field) ? 'Review' : 'Auto'}
                              </span>
                            </div>
                          </div>
                        ))}
                      </div>
                      <div className="flex flex-wrap gap-2">
                        <button type="button" onClick={() => setCurrentStep(3)} className="inline-flex items-center gap-2 rounded-lg border border-slate-700 px-4 py-2 text-sm font-semibold text-slate-100 hover:border-slate-500">
                          <ChevronLeft size={16} />
                          Back to preview
                        </button>
                          <button type="button" onClick={handleValidate} disabled={!file || !isAdmin || validateMutation.isPending} className="inline-flex items-center gap-2 rounded-lg bg-teal-600 px-4 py-2 text-sm font-semibold text-white hover:bg-teal-500 disabled:opacity-60">
                            {validateMutation.isPending ? <Loader2 size={16} className="animate-spin" /> : <CheckCircle2 size={16} />}
                            {validateMutation.isPending ? 'Validating...' : 'Validate dataset'}
                          </button>
                      </div>
                    </div>
                  ) : null}

                  {validationData && currentStep >= 5 ? (
                    <div className="animate-stage-enter space-y-4 rounded-xl border border-slate-700 bg-slate-950/70 p-4">
                      <div className="flex items-center justify-between gap-3">
                        <div>
                          <p className="text-sm font-semibold text-slate-100">Step 5. Validation diagnostics</p>
                          <p className="mt-1 text-sm text-slate-400">Validate schema coverage, data quality, and canonical readiness before analysis starts.</p>
                        </div>
                        <span className={`rounded-full border px-3 py-1 text-xs font-semibold ${validationData.validation_ready ? 'border-emerald-500/40 bg-emerald-500/10 text-emerald-200' : 'border-amber-500/40 bg-amber-500/10 text-amber-200'}`}>
                          {validationData.validation_ready ? 'Ready for analysis' : 'Needs attention'}
                        </span>
                      </div>

                      <div className="grid gap-3 md:grid-cols-3">
                        <div className="rounded-xl border border-slate-700 bg-slate-950/40 p-3">
                          <p className="text-xs uppercase tracking-wide text-slate-400">Raw file quality</p>
                          <p className="mt-2 text-xl font-semibold text-slate-100">{validationData.quality_score.toFixed(2)}</p>
                          <p className="mt-2 text-xs text-slate-400">Measures file cleanliness before canonical business mapping is applied.</p>
                        </div>
                        <div className="rounded-xl border border-slate-700 bg-slate-950/40 p-3">
                          <p className="text-xs uppercase tracking-wide text-slate-400">Canonical sample rows</p>
                          <p className="mt-2 text-xl font-semibold text-slate-100">{validationData.mapped_rows}</p>
                          <p className="mt-2 text-xs text-slate-400">Rows from the validation sample that successfully mapped into the Resilytics business model.</p>
                        </div>
                        <div className="rounded-xl border border-slate-700 bg-slate-950/40 p-3">
                          <p className="text-xs uppercase tracking-wide text-slate-400">Canonical readiness</p>
                          <p className="mt-2 text-xl font-semibold text-slate-100">{validationData.validation.is_valid ? 'Valid' : 'Review required'}</p>
                          <p className="mt-2 text-xs text-slate-400">Analysis only runs when required business fields survive mapping and validation.</p>
                        </div>
                      </div>

                      {validationStateSummary ? (
                        <div className={`rounded-xl border p-3 text-sm ${validationStateSummary.toneClass}`}>
                          <p className="font-semibold">{validationStateSummary.title}</p>
                          <p className="mt-2 text-sm opacity-90">{validationStateSummary.description}</p>
                        </div>
                      ) : null}

                      <div className="space-y-2">
                        {validationData.validation.errors?.length ? (
                          <div className="rounded-xl border border-rose-500/30 bg-rose-500/10 p-3 text-sm text-rose-100">
                            <p className="font-semibold">Validation errors</p>
                            <ul className="mt-2 space-y-1 text-sm text-rose-100/90">
                              {validationData.validation.errors.map((errorMessage, index) => (
                                <li key={`validation-error-${index}`}>• {errorMessage}</li>
                              ))}
                            </ul>
                          </div>
                        ) : null}
                        {validationData.validation.warnings?.length ? (
                          <div className="rounded-xl border border-amber-500/30 bg-amber-500/10 p-3 text-sm text-amber-100">
                            <p className="font-semibold">Warnings</p>
                            <ul className="mt-2 space-y-1 text-sm text-amber-100/90">
                              {validationData.validation.warnings.map((warningMessage, index) => (
                                <li key={`validation-warning-${index}`}>• {warningMessage}</li>
                              ))}
                            </ul>
                          </div>
                        ) : null}
                        {validationData.quality_issues.length ? (
                          visibleQualityIssues.map((issue, index) => (
                            <div key={`${issue.issue_type || 'issue'}-${index}`} className={`rounded-xl border p-3 text-sm ${issueToneClass(issue.severity)}`}>
                              <p className="font-semibold">{issue.message || issue.issue_type || 'Dataset issue detected'}</p>
                              <div className="mt-2 flex flex-wrap gap-3 text-xs opacity-90">
                                {issue.field_name ? <span>Field: {issue.field_name}</span> : null}
                                {issue.affected_rows ? <span>Affected rows: {issue.affected_rows}</span> : null}
                                {issue.sample_rows?.length ? <span>Sample rows: {issue.sample_rows.join(', ')}</span> : null}
                              </div>
                            </div>
                          ))
                        ) : (
                          <StateBlock title="No blocking issues found" description="The uploaded dataset passed mapping and validation checks." />
                        )}
                      </div>
                      {hiddenQualityIssueCount > 0 ? (
                        <button
                          type="button"
                          onClick={() => setShowAllQualityIssues((previous) => !previous)}
                          className="inline-flex items-center gap-2 rounded-lg border border-slate-700 px-4 py-2 text-sm font-semibold text-slate-100 hover:border-slate-500"
                        >
                          {showAllQualityIssues ? 'Show fewer issues' : `Show ${hiddenQualityIssueCount} more issues`}
                          {showAllQualityIssues ? <ChevronUp size={16} /> : <ChevronDown size={16} />}
                        </button>
                      ) : null}

                      {validationData.canonical_preview_rows.length ? (
                        <div className="space-y-3">
                          {visibleCanonicalPreviewRows.map((row, rowIndex) => {
                            const isExpanded = expandedCanonicalRows[rowIndex] ?? false;
                            const rowEntries = Object.entries(row);
                            const primaryEntries = rowEntries.slice(0, 3);
                            const secondaryEntries = rowEntries.slice(3);
                            return (
                              <div key={`canonical-${rowIndex}`} className="rounded-xl border border-slate-700 bg-slate-950/40 p-4">
                                <div className="flex flex-wrap items-start justify-between gap-3">
                                  <div className="min-w-0 flex-1">
                                    <div className="flex flex-wrap items-center gap-2">
                                      <p className="text-sm font-semibold text-slate-100">Canonical row {rowIndex + 1}</p>
                                      <span className="rounded-full border border-slate-700 bg-slate-950/60 px-2.5 py-1 text-[11px] uppercase tracking-wide text-slate-300">
                                        Ready for analysis
                                      </span>
                                    </div>
                                    <div className="mt-3 grid gap-2 sm:grid-cols-2 xl:grid-cols-3">
                                      {primaryEntries.map(([key, value]) => (
                                        <div key={`${rowIndex}-${key}`} className="rounded-lg border border-slate-700 bg-slate-950/50 px-3 py-2">
                                          <p className="text-[11px] uppercase tracking-wide text-slate-400">{key}</p>
                                          <p className="mt-1 truncate text-sm font-semibold text-slate-100">
                                            {String(value ?? '-')}
                                          </p>
                                        </div>
                                      ))}
                                    </div>
                                  </div>
                                  {secondaryEntries.length ? (
                                    <button
                                      type="button"
                                      onClick={() =>
                                        setExpandedCanonicalRows((previous) => ({
                                          ...previous,
                                          [rowIndex]: !isExpanded,
                                        }))
                                      }
                                      className="inline-flex items-center gap-2 rounded-lg border border-slate-700 px-3 py-2 text-xs font-semibold text-slate-200 hover:border-slate-500"
                                    >
                                      {isExpanded ? 'Hide full row' : 'View full row'}
                                      {isExpanded ? <ChevronUp size={14} /> : <ChevronDown size={14} />}
                                    </button>
                                  ) : null}
                                </div>
                                {isExpanded && secondaryEntries.length ? (
                                  <div className="mt-4 grid gap-2 border-t border-slate-800 pt-4 sm:grid-cols-2 xl:grid-cols-3">
                                    {secondaryEntries.map(([key, value]) => (
                                      <div key={`${rowIndex}-${key}`} className="rounded-lg border border-slate-700 bg-slate-950/50 px-3 py-2">
                                        <p className="text-[11px] uppercase tracking-wide text-slate-400">{key}</p>
                                        <p className="mt-1 break-words text-sm text-slate-200">{String(value ?? '-')}</p>
                                      </div>
                                    ))}
                                  </div>
                                ) : null}
                              </div>
                            );
                          })}
                        </div>
                      ) : null}
                      {hiddenCanonicalPreviewCount > 0 ? (
                        <button
                          type="button"
                          onClick={() => setShowAllCanonicalRows((previous) => !previous)}
                          className="inline-flex items-center gap-2 rounded-lg border border-slate-700 px-4 py-2 text-sm font-semibold text-slate-100 hover:border-slate-500"
                        >
                          {showAllCanonicalRows ? 'Show fewer canonical rows' : `Show ${hiddenCanonicalPreviewCount} more canonical rows`}
                          {showAllCanonicalRows ? <ChevronUp size={16} /> : <ChevronDown size={16} />}
                        </button>
                      ) : null}

                      <div className="flex flex-wrap gap-2">
                        <button type="button" onClick={() => setCurrentStep(4)} className="inline-flex items-center gap-2 rounded-lg border border-slate-700 px-4 py-2 text-sm font-semibold text-slate-100 hover:border-slate-500"><ChevronLeft size={16} />Revise mappings</button>
                          <button type="button" onClick={handleRunAnalysis} disabled={!validationData.validation_ready || !isAdmin || uploadMutation.isPending} className="inline-flex items-center gap-2 rounded-lg bg-teal-600 px-4 py-2 text-sm font-semibold text-white hover:bg-teal-500 disabled:opacity-60">
                            {uploadMutation.isPending ? <Loader2 size={16} className="animate-spin" /> : <ArrowRight size={16} />}
                            {uploadMutation.isPending ? 'Running analysis...' : 'Run analysis and enter Decision OS'}
                          </button>
                      </div>
                    </div>
                  ) : null}
                  {currentStep >= 6 ? (
                    <div className="animate-stage-enter space-y-4 rounded-xl border border-slate-700 bg-slate-950/70 p-4">
                      <StateBlock
                        title={uploadMutation.isPending ? 'Analysis running' : 'Analysis complete'}
                        description={
                          uploadMutation.isPending
                            ? 'Resilytics is converting the uploaded dataset into a modeled company workspace. You will be taken to the activation milestone as soon as processing completes.'
                            : 'The intelligence pipeline is complete. Preparing the activation milestone now.'
                        }
                        tone={uploadMutation.isPending ? 'loading' : 'success'}
                      />
                      <WorkflowStageRail
                        title="Step 6. Intelligence pipeline"
                        subtitle="Follow how the uploaded data becomes canonical business intelligence before the Decision OS opens."
                        steps={pipelineStages}
                      />
                    </div>
                  ) : null}

                </div>
              ) : sourceChoice === 'connector' ? (
                <div className="space-y-4 rounded-2xl border border-slate-700 bg-slate-950/40 p-5">
                  <div>
                    <p className="text-sm font-semibold text-slate-100">Connector onboarding</p>
                    <p className="mt-2 text-sm text-slate-400">
                      Use recurring connectors when the source system should keep feeding Resilytics over time. Choose
                      a connector, review the canonical mapping profile, then queue the first sync.
                    </p>
                  </div>

                  <div className="grid gap-3 md:grid-cols-2 xl:grid-cols-3">
                    {connectorItems.map((connector) => {
                      const active = selectedConnector === connector.key;
                      const selfServe = Boolean(CONNECTOR_ONBOARDING_DEFINITIONS[connector.key]);
                      return (
                        <button
                          key={connector.key}
                          type="button"
                          onClick={() => {
                            if (connectorSession?.connectorType && connectorSession.connectorType !== connector.key) {
                              clearConnectorOnboardingState();
                              setConnectorSession(null);
                            }
                            setSelectedConnector(connector.key);
                            setConnectorResult(null);
                          }}
                          className={`rounded-2xl border p-4 text-left transition ${
                            active
                              ? 'border-teal-400/40 bg-teal-500/10'
                              : 'border-slate-700 bg-slate-950/60 hover:border-slate-500'
                          }`}
                        >
                          <div className="flex items-center justify-between gap-3">
                            <p className="text-sm font-semibold text-slate-100">{prettyConnectorLabel(connector)}</p>
                            <span
                              className={`rounded-full border px-2.5 py-1 text-[11px] font-semibold ${
                                selfServe
                                  ? 'border-emerald-500/40 bg-emerald-500/10 text-emerald-200'
                                  : 'border-slate-600 bg-slate-900/60 text-slate-300'
                              }`}
                            >
                              {selfServe ? 'Self-serve' : 'Advanced'}
                            </span>
                          </div>
                          <p className="mt-2 text-xs leading-6 text-slate-400">
                            {CONNECTOR_ONBOARDING_DEFINITIONS[connector.key]?.summary ||
                              'Available in the data workspace for advanced setup and recurring syncs.'}
                          </p>
                        </button>
                      );
                    })}
                  </div>

                  {selectedConnector ? (
                    <div className="space-y-4 rounded-xl border border-slate-700 bg-slate-950/70 p-4">
                      <div className="flex flex-wrap items-start justify-between gap-3">
                        <div>
                          <p className="text-sm font-semibold text-slate-100">{prettyConnectorLabel(selectedConnectorMeta)}</p>
                          <p className="mt-1 text-sm text-slate-400">
                            {selectedConnectorDefinition?.summary ||
                              'This connector is available through the advanced data workspace.'}
                          </p>
                        </div>
                        <div className="flex flex-wrap gap-2">
                          <span className="rounded-full border border-slate-700 bg-slate-950/60 px-3 py-1 text-xs text-slate-300">
                            {selectedConnectorDefinition?.cadence || 'Advanced connector workflow'}
                          </span>
                          {connectorStatus?.connector ? (
                            <span className={`rounded-full border px-3 py-1 text-xs font-semibold ${connectorLifecycleToneClass(connectorStatus.lifecycle_state)}`}>
                              {connectorStatus.lifecycle_label}
                            </span>
                          ) : null}
                        </div>
                      </div>

                      <div className="grid gap-3 md:grid-cols-3">
                        <div className="rounded-xl border border-slate-700 bg-slate-950/40 p-3">
                          <p className="text-xs uppercase tracking-wide text-slate-400">Source object</p>
                          <p className="mt-2 text-sm font-semibold text-slate-100">
                            {selectedConnectorTemplate?.source_object || 'Configured in workspace'}
                          </p>
                        </div>
                        <div className="rounded-xl border border-slate-700 bg-slate-950/40 p-3">
                          <p className="text-xs uppercase tracking-wide text-slate-400">Entities synced</p>
                          <p className="mt-2 text-sm font-semibold text-slate-100">
                            {selectedConnectorDefinition?.entities?.join(', ') || 'Connector-defined entities'}
                          </p>
                        </div>
                        <div className="rounded-xl border border-slate-700 bg-slate-950/40 p-3">
                          <p className="text-xs uppercase tracking-wide text-slate-400">Onboarding state</p>
                          <p className="mt-2 text-sm font-semibold text-slate-100">
                            {connectorStatus?.lifecycle_label || 'Ready to validate and sync'}
                          </p>
                        </div>
                      </div>

                      {selectedConnectorDefinition ? (
                        <div className="grid gap-3 lg:grid-cols-2">
                          <div className="rounded-xl border border-slate-700 bg-slate-950/40 p-4">
                            <p className="text-xs uppercase tracking-wide text-slate-400">Permissions required</p>
                            <ul className="mt-3 space-y-2 text-sm text-slate-300">
                              {selectedConnectorDefinition.permissions.map((item) => (
                                <li key={item} className="flex items-start gap-2">
                                  <CheckCircle2 size={14} className="mt-0.5 text-teal-300" />
                                  <span>{item}</span>
                                </li>
                              ))}
                            </ul>
                          </div>
                          <div className="rounded-xl border border-slate-700 bg-slate-950/40 p-4">
                            <p className="text-xs uppercase tracking-wide text-slate-400">Before you connect</p>
                            <ul className="mt-3 space-y-2 text-sm text-slate-300">
                              {selectedConnectorDefinition.prerequisites.map((item) => (
                                <li key={item} className="flex items-start gap-2">
                                  <CheckCircle2 size={14} className="mt-0.5 text-teal-300" />
                                  <span>{item}</span>
                                </li>
                              ))}
                            </ul>
                          </div>
                        </div>
                      ) : null}

                      {selectedConnectorMappingFields.length ? (
                        <div className="space-y-2">
                          <p className="text-xs uppercase tracking-wide text-slate-400">Canonical mapping preview</p>
                          <div className="flex flex-wrap gap-2">
                            {selectedConnectorMappingFields.map((field) => (
                              <span
                                key={field}
                                className="rounded-full border border-slate-700 bg-slate-950/60 px-3 py-1 text-xs text-slate-300"
                              >
                                {FIELD_LABELS[field] || field}
                              </span>
                            ))}
                          </div>
                        </div>
                      ) : null}

                      {selectedConnectorDefinition ? (
                        <div data-connector-config className="space-y-4">
                          {selectedConnectorDefinition.oauthStrategy ? (
                            <div className="rounded-xl border border-teal-500/25 bg-teal-500/10 p-4">
                              <div className="flex flex-wrap items-start justify-between gap-3">
                                <div>
                                  <p className="text-xs uppercase tracking-wide text-teal-100/80">Recommended path</p>
                                  <p className="mt-2 text-sm font-semibold text-teal-50">
                                    Authorize directly with {prettyConnectorLabel(selectedConnectorMeta)} OAuth
                                  </p>
                                  <p className="mt-2 max-w-2xl text-sm leading-6 text-teal-50/80">
                                    Resilytics will open the provider consent screen, exchange the authorization code server-side,
                                    and return here with the connector lifecycle ready for the first sync.
                                  </p>
                                </div>
                                <button
                                  type="button"
                                  onClick={handleConnectorOAuthStart}
                                  disabled={!isAdmin || connectorOAuthMutation.isPending}
                                  className="inline-flex items-center gap-2 rounded-lg border border-teal-400/40 bg-slate-950/40 px-4 py-2.5 text-sm font-semibold text-teal-50 hover:border-teal-300 disabled:opacity-60"
                                >
                                  {connectorOAuthMutation.isPending ? <Loader2 size={16} className="animate-spin" /> : <ArrowRight size={16} />}
                                  {connectorOAuthMutation.isPending
                                    ? `Opening ${prettyConnectorLabel(selectedConnectorMeta)}...`
                                    : `Authorize with ${prettyConnectorLabel(selectedConnectorMeta)}`}
                                </button>
                              </div>
                            </div>
                          ) : null}

                          <div className="grid gap-3 md:grid-cols-2">
                            <label className="space-y-2">
                              <span className="text-sm font-medium text-slate-200">Display name</span>
                              <input
                                type="text"
                                value={connectorForm.display_name || ''}
                                onChange={(event) =>
                                  setConnectorForm((previous) => ({ ...previous, display_name: event.target.value }))
                                }
                                placeholder={prettyConnectorLabel(selectedConnectorMeta)}
                                className="block w-full rounded-lg border border-slate-700 bg-slate-950/70 px-3 py-2 text-sm text-slate-200"
                              />
                            </label>
                            <label className="space-y-2">
                              <span className="text-sm font-medium text-slate-200">Source label</span>
                              <input
                                type="text"
                                value={connectorForm.source_name || ''}
                                onChange={(event) =>
                                  setConnectorForm((previous) => ({ ...previous, source_name: event.target.value }))
                                }
                                placeholder={`${selectedConnector}_source`}
                                className="block w-full rounded-lg border border-slate-700 bg-slate-950/70 px-3 py-2 text-sm text-slate-200"
                              />
                            </label>
                          </div>

                          <div className="grid gap-3 md:grid-cols-2">
                            {selectedConnectorDefinition.fields.map((field) => (
                              <label key={field.key} className={`space-y-2 ${field.type === 'textarea' ? 'md:col-span-2' : ''}`}>
                                <span className="text-sm font-medium text-slate-200">
                                  {field.label}
                                  {field.required ? <span className="ml-1 text-rose-300">*</span> : null}
                                </span>
                                {field.type === 'textarea' ? (
                                  <textarea
                                    value={connectorForm[field.key] || ''}
                                    onChange={(event) =>
                                      setConnectorForm((previous) => ({ ...previous, [field.key]: event.target.value }))
                                    }
                                    placeholder={field.placeholder}
                                    rows={4}
                                    className="block w-full rounded-lg border border-slate-700 bg-slate-950/70 px-3 py-2 text-sm text-slate-200"
                                  />
                                ) : (
                                  <input
                                    type={field.type === 'password' ? 'password' : field.type === 'url' ? 'url' : 'text'}
                                    value={connectorForm[field.key] || ''}
                                    onChange={(event) =>
                                      setConnectorForm((previous) => ({ ...previous, [field.key]: event.target.value }))
                                    }
                                    placeholder={field.placeholder}
                                    className="block w-full rounded-lg border border-slate-700 bg-slate-950/70 px-3 py-2 text-sm text-slate-200"
                                  />
                                )}
                              </label>
                            ))}
                          </div>

                          <div className="flex flex-wrap gap-2">
                            {oauthConnectorReadyForSync ? (
                              <button
                                type="button"
                                onClick={handleConnectorRetry}
                                disabled={!isAdmin || connectorRetryMutation.isPending}
                                className="inline-flex items-center gap-2 rounded-lg bg-emerald-600 px-4 py-2.5 text-sm font-semibold text-white hover:bg-emerald-500 disabled:opacity-60"
                              >
                                {connectorRetryMutation.isPending ? <Loader2 size={16} className="animate-spin" /> : <PlugZap size={16} />}
                                {connectorRetryMutation.isPending ? 'Queueing sync...' : 'Queue first sync'}
                              </button>
                            ) : null}
                            <button
                              type="button"
                              onClick={handleConnectorSubmit}
                              disabled={!isAdmin || connectorMutation.isPending}
                              className="inline-flex items-center gap-2 rounded-lg bg-teal-600 px-4 py-2.5 text-sm font-semibold text-white hover:bg-teal-500 disabled:opacity-60"
                            >
                              {connectorMutation.isPending ? <Loader2 size={16} className="animate-spin" /> : <PlugZap size={16} />}
                              {connectorMutation.isPending
                                ? 'Starting connector sync...'
                                : selectedConnectorDefinition.oauthStrategy
                                  ? 'Use manual credentials'
                                  : 'Queue first sync'}
                            </button>
                            {!isAdmin ? (
                              <span className="text-xs text-amber-300">
                                Admin access is required to start a connector sync for this tenant.
                              </span>
                            ) : null}
                          </div>
                        </div>
                      ) : (
                        <div className="rounded-xl border border-slate-700 bg-slate-950/40 p-4">
                          <p className="text-sm text-slate-300">
                            This connector uses the advanced data workspace. Continue there to configure headers, custom
                            queries, or non-standard authentication.
                          </p>
                          <button
                            type="button"
                            onClick={() =>
                              navigate(
                                `/dashboard/data-upload?mode=connector&connector=${encodeURIComponent(selectedConnector)}`,
                              )
                            }
                            className="mt-3 inline-flex items-center gap-2 rounded-lg border border-slate-700 px-4 py-2.5 text-sm font-semibold text-slate-100 hover:border-slate-500"
                          >
                            <Database size={16} />
                            Open advanced connector workspace
                          </button>
                        </div>
                      )}

                      {connectorStatus?.connector ? (
                        <div className="space-y-4 rounded-xl border border-teal-500/30 bg-teal-500/10 p-4">
                          <div className="flex items-center gap-3">
                            <CheckCircle2 size={18} className="text-teal-200" />
                            <div>
                              <p className="text-sm font-semibold text-teal-100">{connectorStatus.lifecycle_label}</p>
                              <p className="text-xs text-teal-100/80">
                                Resilytics is preserving connector state for this tenant. Refreshing the page will restore this onboarding view and sync progress.
                              </p>
                            </div>
                          </div>

                          <WorkflowStageRail
                            compact
                            title="Connector sync progress"
                            subtitle="Follow how the source is validated, synced, and translated into the company model."
                            steps={(connectorStatus.sync_progress?.stages || []).map((step) => ({
                              label: step.label,
                              description: step.description,
                              status: (step.status === 'failed' ? 'failed' : step.status === 'done' ? 'done' : step.status === 'active' ? 'active' : 'pending') as 'pending' | 'active' | 'done' | 'failed',
                            }))}
                          />

                          <div className="grid gap-3 md:grid-cols-2 xl:grid-cols-4">
                            <div className="rounded-xl border border-teal-500/20 bg-slate-950/30 p-3">
                              <p className="text-xs uppercase tracking-wide text-teal-100/70">Connection status</p>
                              <p className="mt-2 text-sm font-semibold text-slate-100">{connectorStatus.source_health?.connection_status || 'Pending'}</p>
                            </div>
                            <div className="rounded-xl border border-teal-500/20 bg-slate-950/30 p-3">
                              <p className="text-xs uppercase tracking-wide text-teal-100/70">Last successful sync</p>
                              <p className="mt-2 text-sm font-semibold text-slate-100">
                                {formatDateTime(connectorStatus.source_health?.last_successful_sync_at)}
                              </p>
                            </div>
                            <div className="rounded-xl border border-teal-500/20 bg-slate-950/30 p-3">
                              <p className="text-xs uppercase tracking-wide text-teal-100/70">Last sync result</p>
                              <p className="mt-2 text-sm font-semibold text-slate-100">
                                {connectorStatus.source_health?.last_sync_attempt_result || 'Pending'}
                              </p>
                            </div>
                            <div className="rounded-xl border border-teal-500/20 bg-slate-950/30 p-3">
                              <p className="text-xs uppercase tracking-wide text-teal-100/70">Rows processed</p>
                              <p className="mt-2 text-sm font-semibold text-slate-100">
                                {formatCount(connectorStatus.source_health?.rows_processed_24h)}
                              </p>
                            </div>
                          </div>

                          {connectorStatus.auth_status ? (
                            <div className="grid gap-3 xl:grid-cols-[1.2fr_0.8fr]">
                              <div className="rounded-xl border border-slate-700 bg-slate-950/30 p-4">
                                <div className="flex flex-wrap items-start justify-between gap-3">
                                  <div>
                                    <p className="text-xs uppercase tracking-wide text-slate-400">Authorization proof</p>
                                    <p className="mt-2 text-sm font-semibold text-slate-100">
                                      {connectorStatus.auth_status.label || 'Connector authorization'}
                                    </p>
                                    <p className="mt-2 text-sm leading-6 text-slate-300">
                                      {connectorStatus.auth_status.proof_summary || 'Authorization lifecycle is being tracked for this connector.'}
                                    </p>
                                  </div>
                                  <span
                                    className={`rounded-full border px-3 py-1 text-[11px] font-semibold ${connectorAuthToneClass(
                                      connectorStatus.auth_status.connection_state,
                                      connectorStatus.auth_status.token_status,
                                      connectorStatus.auth_status.reauth_required,
                                    )}`}
                                  >
                                    {formatConnectorMetricLabel(
                                      connectorStatus.auth_status.token_status || connectorStatus.auth_status.connection_state || 'tracked',
                                    )}
                                  </span>
                                </div>

                                <div className="mt-4 grid gap-3 md:grid-cols-2 xl:grid-cols-4">
                                  <div className="rounded-lg border border-slate-700 bg-slate-950/50 p-3">
                                    <p className="text-[11px] uppercase tracking-wide text-slate-500">Auth mode</p>
                                    <p className="mt-2 text-sm font-semibold text-slate-100">
                                      {formatConnectorMetricLabel(connectorStatus.auth_status.mode)}
                                    </p>
                                  </div>
                                  <div className="rounded-lg border border-slate-700 bg-slate-950/50 p-3">
                                    <p className="text-[11px] uppercase tracking-wide text-slate-500">Connection state</p>
                                    <p className="mt-2 text-sm font-semibold text-slate-100">
                                      {formatConnectorMetricLabel(connectorStatus.auth_status.connection_state)}
                                    </p>
                                  </div>
                                  <div className="rounded-lg border border-slate-700 bg-slate-950/50 p-3">
                                    <p className="text-[11px] uppercase tracking-wide text-slate-500">Token expires</p>
                                    <p className="mt-2 text-sm font-semibold text-slate-100">
                                      {formatDateTime(connectorStatus.auth_status.token_expires_at)}
                                    </p>
                                  </div>
                                  <div className="rounded-lg border border-slate-700 bg-slate-950/50 p-3">
                                    <p className="text-[11px] uppercase tracking-wide text-slate-500">Refresh path</p>
                                    <p className="mt-2 text-sm font-semibold text-slate-100">
                                      {connectorStatus.auth_status.refresh_available ? 'Refresh token available' : 'Manual reconnect'}
                                    </p>
                                  </div>
                                </div>

                                <div className="mt-4 grid gap-3 md:grid-cols-2">
                                  <div className="rounded-lg border border-slate-700 bg-slate-950/50 p-3">
                                    <p className="text-[11px] uppercase tracking-wide text-slate-500">Granted scopes</p>
                                    <p className="mt-2 text-sm text-slate-200">
                                      {(connectorStatus.auth_status.granted_scopes || []).length
                                        ? (connectorStatus.auth_status.granted_scopes || []).join(', ')
                                        : 'Not provided'}
                                    </p>
                                  </div>
                                  <div className="rounded-lg border border-slate-700 bg-slate-950/50 p-3">
                                    <p className="text-[11px] uppercase tracking-wide text-slate-500">Required scopes</p>
                                    <p className="mt-2 text-sm text-slate-200">
                                      {(connectorStatus.auth_status.required_scopes || []).length
                                        ? (connectorStatus.auth_status.required_scopes || []).join(', ')
                                        : 'No explicit scope requirement'}
                                    </p>
                                    {(connectorStatus.auth_status.missing_scopes || []).length ? (
                                      <p className="mt-2 text-xs text-amber-200">
                                        Missing: {(connectorStatus.auth_status.missing_scopes || []).join(', ')}
                                      </p>
                                    ) : null}
                                  </div>
                                </div>

                                {connectorStatus.auth_status.next_action ? (
                                  <div className="mt-4 rounded-lg border border-teal-500/20 bg-teal-500/10 p-3 text-sm text-teal-50">
                                    Next action: {connectorStatus.auth_status.next_action}
                                  </div>
                                ) : null}
                              </div>

                              <div className="rounded-xl border border-slate-700 bg-slate-950/30 p-4">
                                <p className="text-xs uppercase tracking-wide text-slate-400">Sync history</p>
                                {(connectorStatus.sync_history || []).length ? (
                                  <div className="mt-3 space-y-3">
                                    {(connectorStatus.sync_history || []).slice(0, 4).map((syncRun) => (
                                      <div key={syncRun.job_id || syncRun.created_at} className="rounded-lg border border-slate-700 bg-slate-950/50 p-3">
                                        <div className="flex flex-wrap items-center justify-between gap-2">
                                          <p className="text-sm font-semibold text-slate-100">
                                            {syncRun.job_id || 'Connector sync'}
                                          </p>
                                          <span className={`rounded-full border px-2.5 py-1 text-[11px] font-semibold ${connectorLifecycleToneClass(syncRun.status)}`}>
                                            {formatConnectorMetricLabel(syncRun.status || 'queued')}
                                          </span>
                                        </div>
                                        <p className="mt-2 text-xs text-slate-400">
                                          Started {formatDateTime(syncRun.started_at || syncRun.created_at)}
                                        </p>
                                        <p className="mt-1 text-xs text-slate-400">
                                          Rows {formatCount(syncRun.rows_received)} received / {formatCount(syncRun.rows_inserted)} inserted
                                        </p>
                                        {syncRun.error_message ? (
                                          <p className="mt-2 text-xs text-rose-200">{syncRun.error_message}</p>
                                        ) : null}
                                      </div>
                                    ))}
                                  </div>
                                ) : (
                                  <p className="mt-3 text-sm text-slate-400">
                                    No completed or queued sync attempts have been recorded yet.
                                  </p>
                                )}
                              </div>
                            </div>
                          ) : null}

                          {connectorStatus.ingestion_job?.job_id ? (
                            <div className="rounded-xl border border-slate-700 bg-slate-950/30 p-3">
                              <p className="text-xs uppercase tracking-wide text-slate-400">Async sync job</p>
                              <div className="mt-2 flex flex-wrap items-center gap-3 text-sm text-slate-200">
                                <span className="font-semibold">{connectorStatus.ingestion_job.job_id}</span>
                                <span className={`rounded-full border px-2.5 py-1 text-[11px] font-semibold ${connectorLifecycleToneClass(connectorStatus.lifecycle_state)}`}>
                                  {connectorStatus.ingestion_job.status || connectorStatus.lifecycle_label}
                                </span>
                                {connectorStatus.ingestion_job.attempts ? (
                                  <span className="text-xs text-slate-400">
                                    Attempt {connectorStatus.ingestion_job.attempts}
                                  </span>
                                ) : null}
                              </div>
                            </div>
                          ) : null}

                          {connectorStatus.source_health?.last_error_message ? (
                            <div className={`space-y-4 rounded-xl border p-4 ${connectorErrorToneClass(connectorError?.code)}`}>
                              <div className="flex flex-wrap items-start justify-between gap-3">
                                <div>
                                  <p className="text-sm font-semibold">
                                    {connectorError?.title || 'Connector requires attention'}
                                  </p>
                                  <p className="mt-2 text-sm leading-6">
                                    {connectorError?.message || connectorStatus.source_health.last_error_message}
                                  </p>
                                </div>
                                <div className="flex flex-wrap gap-2 text-[11px] uppercase tracking-wide">
                                  {connectorError?.stage_label ? (
                                    <span className="rounded-full border border-current/20 px-2.5 py-1">
                                      {connectorError.stage_label}
                                    </span>
                                  ) : null}
                                  {connectorError?.code ? (
                                    <span className="rounded-full border border-current/20 px-2.5 py-1">
                                      {connectorError.code}
                                    </span>
                                  ) : null}
                                </div>
                              </div>

                              <div className="grid gap-3 md:grid-cols-3">
                                <div className="rounded-lg border border-current/15 bg-slate-950/30 p-3">
                                  <p className="text-[11px] uppercase tracking-wide opacity-70">Last failure</p>
                                  <p className="mt-2 text-sm font-semibold text-slate-100">
                                    {formatDateTime(connectorStatus.source_health?.last_failure_at)}
                                  </p>
                                </div>
                                <div className="rounded-lg border border-current/15 bg-slate-950/30 p-3">
                                  <p className="text-[11px] uppercase tracking-wide opacity-70">Recovery mode</p>
                                  <p className="mt-2 text-sm font-semibold text-slate-100">
                                    {connectorError?.auto_retrying
                                      ? `Automatic retry queued (${connectorError.retries_remaining || 0} left)`
                                      : connectorError?.recoverable
                                        ? 'Manual recovery available'
                                        : 'Operator review required'}
                                  </p>
                                </div>
                                <div className="rounded-lg border border-current/15 bg-slate-950/30 p-3">
                                  <p className="text-[11px] uppercase tracking-wide opacity-70">Trace ID</p>
                                  <p className="mt-2 break-all text-sm font-semibold text-slate-100">
                                    {connectorStatus.source_health?.trace_id || connectorError?.trace_id || 'Not available'}
                                  </p>
                                </div>
                              </div>

                              {connectorRecoveryActions.length ? (
                                <div className="flex flex-wrap gap-2">
                                  {connectorRecoveryActions.map((action) => (
                                    <button
                                      key={action.kind}
                                      type="button"
                                      onClick={() => handleConnectorRecoveryAction(action)}
                                      disabled={action.kind === 'wait_for_retry'}
                                      className="inline-flex items-center gap-2 rounded-lg border border-current/20 px-4 py-2 text-sm font-semibold hover:border-current/40 disabled:cursor-default disabled:opacity-70"
                                    >
                                      {action.label}
                                    </button>
                                  ))}
                                </div>
                              ) : null}
                            </div>
                          ) : null}

                          {connectorStatus.lifecycle_state === 'SYNC_FAILED' && !connectorRecoveryActions.length ? (
                            <div className="flex flex-wrap gap-2">
                              <button
                                type="button"
                                onClick={handleConnectorRetry}
                                disabled={!isAdmin || connectorRetryMutation.isPending}
                                className="inline-flex items-center gap-2 rounded-lg bg-rose-600 px-4 py-2.5 text-sm font-semibold text-white hover:bg-rose-500 disabled:opacity-60"
                              >
                                {connectorRetryMutation.isPending ? <Loader2 size={16} className="animate-spin" /> : <PlugZap size={16} />}
                                {connectorRetryMutation.isPending ? 'Retrying sync...' : 'Retry sync'}
                              </button>
                              <button
                                type="button"
                                onClick={() =>
                                  navigate(
                                    `/dashboard/data-upload?mode=connector&connector=${encodeURIComponent(selectedConnector)}`,
                                  )
                                }
                                className="inline-flex items-center gap-2 rounded-lg border border-slate-700 px-4 py-2.5 text-sm font-semibold text-slate-100 hover:border-slate-500"
                              >
                                <Database size={16} />
                                Open advanced connector workspace
                              </button>
                            </div>
                          ) : null}

                          {connectorStatus.lifecycle_state === 'SYNC_COMPLETE' && !status.has_data ? (
                            <div className="rounded-xl border border-slate-700 bg-slate-950/30 p-3 text-sm text-slate-200">
                              Sync completed. Resilytics is finalizing the company model and will open the activation milestone as soon as the workspace state refreshes.
                            </div>
                          ) : null}
                        </div>
                      ) : null}
                    </div>
                  ) : null}
                </div>
              ) : (
                <div className="space-y-4 rounded-2xl border border-slate-700 bg-slate-950/40 p-5">
                  <div>
                    <p className="text-sm font-semibold text-slate-100">Sample dataset exploration</p>
                    <p className="mt-2 text-sm text-slate-400">Load the bundled sample tenant dataset to review Business Health, Risk Drivers, simulations, and reports before connecting live company data.</p>
                  </div>
                  <div className="rounded-xl border border-slate-700 bg-slate-950/60 p-3 text-xs text-slate-400">The sample path uses demo intelligence only. It is clearly labeled and never presented as live company insight.</div>
                  <button type="button" onClick={handleLoadSample} disabled={!isAdmin || !status.sample_dataset_available || sampleMutation.isPending} className="inline-flex items-center gap-2 rounded-lg border border-emerald-500/40 bg-emerald-500/10 px-4 py-2.5 text-sm font-semibold text-emerald-100 hover:border-emerald-400 hover:bg-emerald-500/20 disabled:opacity-60">
                    {sampleMutation.isPending ? <Loader2 size={16} className="animate-spin" /> : <Sparkles size={16} />}
                    {sampleMutation.isPending ? 'Loading sample environment...' : 'Load sample dataset'}
                  </button>
                </div>
              )}
            </div>

            <div className="space-y-4">
              <Panel title="How upload becomes intelligence" subtitle="The onboarding workflow behind the Decision OS">
                <div className="space-y-3 text-sm text-slate-300">
                  <p>1. Choose whether to upload a file, connect a source, or try the sample tenant.</p>
                  <p>2. Preview schema, sample rows, and data quality before any business score is shown.</p>
                  <p>3. Confirm canonical mappings so raw columns become standardized business fields.</p>
                  <p>4. Validate the dataset, then compute Business Health and structural risk signals.</p>
                  <p>5. Enter the Decision OS with real or clearly labeled sample data.</p>
                </div>
              </Panel>

              <Panel title="Data expectations" subtitle="What a strong onboarding file usually contains">
                <div className="space-y-3 text-sm text-slate-300">
                  <p>Recommended fields: order date, product or SKU, quantity, price, revenue, and location.</p>
                  <p>Date format: prefer ISO-style values such as 2026-03-30 or 2026-03-30 14:30:00. Ambiguous dates like 03/04/2026 are blocked.</p>
                  <p>Historical coverage: at least 30 dated observations unlocks more reliable intelligence.</p>
                  <p>Formats: CSV, XLSX, XLS. Connectors are available for recurring syncs.</p>
                </div>
              </Panel>
            </div>
          </section>
        </div>
      </Panel>
    </div>
  );
}

