import { formatPercent, monthLabel, titleCase } from '../../../lib/format';
import type {
  AskResilyticsResponse,
  DashboardDataStateMeta,
  ForecastPayload,
  ScenarioRunResult,
  ShockResult,
  StructuredDecisionPayload,
} from '../../../features/decisionos/types';

export function asNumber(value: unknown, fallback = 0): number {
  if (typeof value === 'number') {
    return Number.isFinite(value) ? value : fallback;
  }
  if (typeof value === 'string') {
    const parsed = Number(value);
    return Number.isFinite(parsed) ? parsed : fallback;
  }
  return fallback;
}

export function asNullableNumber(value: unknown): number | null {
  if (typeof value === 'number') {
    return Number.isFinite(value) ? value : null;
  }
  if (typeof value === 'string') {
    const parsed = Number(value);
    return Number.isFinite(parsed) ? parsed : null;
  }
  return null;
}

export function isForecastHeadlineAuditable(forecast: ForecastPayload | null | undefined): boolean {
  if (!forecast) {
    return false;
  }
  if (typeof forecast.headline_metrics_ready === 'boolean') {
    return forecast.headline_metrics_ready;
  }
  return Boolean(forecast.confidence_gate?.passed);
}

export interface ForecastDownsideDisplay {
  probability: number | null;
  formattedProbability: string | null;
  displayValue: string;
  isDirectionalOnly: boolean;
}

export function resolveForecastDownsideDisplay(
  forecast: ForecastPayload | null | undefined,
  digits = 1,
): ForecastDownsideDisplay {
  const auditable = isForecastHeadlineAuditable(forecast);
  const rawProbability = auditable
    ? forecast?.downside_probability_3m
    : forecast?.directional_downside_probability_3m ?? forecast?.downside_probability_3m;
  const probability = asNullableNumber(rawProbability);

  if (probability === null) {
    return {
      probability: null,
      formattedProbability: null,
      displayValue: 'N/A',
      isDirectionalOnly: !auditable,
    };
  }

  const formattedProbability = formatPercent(probability * 100, digits);
  return {
    probability,
    formattedProbability,
    displayValue: auditable ? formattedProbability : 'Directional signal',
    isDirectionalOnly: !auditable,
  };
}

export function formatDateTimeLabel(value?: string | null): string | null {
  if (!value) {
    return null;
  }
  const parsed = new Date(value);
  if (Number.isNaN(parsed.valueOf())) {
    return value;
  }
  return parsed.toLocaleString();
}

export function resolveMetadataLastRecalculated(
  payload: DashboardDataStateMeta | null | undefined,
  fallback?: string | null,
): string {
  return (
    formatDateTimeLabel(payload?.provenance?.last_calculated_at) ||
    formatDateTimeLabel(payload?.latest_snapshot_date) ||
    formatDateTimeLabel(payload?.latest_daily_revenue_date) ||
    formatDateTimeLabel(fallback) ||
    'Awaiting refresh'
  );
}

export function resolveMetadataCoverageWindow(
  payload: DashboardDataStateMeta | null | undefined,
  fallback: string,
): string {
  const coverageDays = payload?.provenance?.data_coverage_days ?? payload?.data_coverage_days;
  if (typeof coverageDays === 'number' && Number.isFinite(coverageDays) && coverageDays > 0) {
    return `${coverageDays} days of data`;
  }
  return fallback;
}

export function resolveMetadataModelVersion(
  payload: DashboardDataStateMeta | null | undefined,
  fallback: string,
): string {
  return String(payload?.provenance?.model_version || fallback);
}

export function historyWindowSize(selectedTimeRange: string): number {
  if (selectedTimeRange === 'Last 12 months') {
    return 12;
  }
  if (selectedTimeRange === 'Last 6 months') {
    return 6;
  }
  return 4;
}

export type LayoutDensityMode = 'empty' | 'sparse' | 'full';

export function resolveLayoutDensityMode(signals: Array<unknown>): LayoutDensityMode {
  const activeSignals = signals.filter((value) => {
    if (Array.isArray(value)) {
      return value.length > 0;
    }
    if (typeof value === 'number') {
      return value > 0;
    }
    return Boolean(value);
  }).length;

  if (activeSignals <= 0) {
    return 'empty';
  }
  if (activeSignals === 1) {
    return 'sparse';
  }
  return 'full';
}

export function shortMonthYear(month?: number, year?: number): string {
  const monthToken = monthLabel(month);
  if (!year) {
    return monthToken;
  }
  return `${monthToken} '${String(year).slice(-2)}`;
}

export function shortDateLabel(dateValue?: string): string {
  if (!dateValue) {
    return '-';
  }
  const parsed = new Date(dateValue);
  if (Number.isNaN(parsed.valueOf())) {
    return dateValue;
  }
  return parsed.toLocaleDateString('en-US', { month: 'short', day: 'numeric' });
}

// Mirrors the backend's rdi_label() in hierarchical_risk_service.py — higher
// RDI = more durable = better. Keep these thresholds in sync with that source.
export function riskClass(score: number): string {
  if (score >= 75) return 'Strong';
  if (score >= 60) return 'Stable';
  if (score >= 45) return 'Guarded';
  if (score >= 30) return 'Fragile';
  return 'Critical';
}

export function readableKey(key: string): string {
  return titleCase(key.replace(/^delta_/, '').replace(/_pct$/, ''));
}

export function isBlockingDataState(payload: DashboardDataStateMeta | null | undefined): boolean {
  return Boolean(payload?.is_blocking_data_state);
}

export function isSampleDataState(payload: DashboardDataStateMeta | null | undefined): boolean {
  if (!payload) {
    return false;
  }
  const dataState = String(payload.data_state || payload.provenance?.data_state || '').trim().toLowerCase();
  const origin = String(payload.data_origin || payload.provenance?.data_origin || '').trim().toLowerCase();
  return dataState === 'sample_data' || origin === 'sample' || origin === 'demo';
}

export function resolveDataStateTitle(payload: DashboardDataStateMeta | null | undefined): string {
  switch (payload?.data_state) {
    case 'no_data':
      return 'No company dataset uploaded';
    case 'insufficient_data':
      return 'Insufficient historical data';
    case 'sample_data':
      return 'Sample Dataset';
    case 'stale_data':
      return 'Stale company data';
    default:
      return 'Data state';
  }
}

function formatValue(value: unknown): string {
  if (value === null || value === undefined) {
    return 'N/A';
  }
  if (typeof value === 'number') {
    return Number.isFinite(value) ? value.toFixed(2) : 'N/A';
  }
  if (typeof value === 'boolean') {
    return value ? 'Yes' : 'No';
  }
  if (typeof value === 'string') {
    return value;
  }
  return JSON.stringify(value);
}

function formatRecord(title: string, value: Record<string, unknown> | undefined): string | null {
  if (!value || !Object.keys(value).length) {
    return null;
  }

  const lines = Object.entries(value).map(([key, entryValue]) => `${readableKey(key)}: ${formatValue(entryValue)}`);
  return `${title}\n${lines.join('\n')}`;
}

function formatDecision(value: string | Record<string, unknown> | undefined): string | null {
  if (!value) {
    return null;
  }
  if (typeof value === 'string') {
    return `Recommended Decision\n${value}`;
  }
  return formatRecord('Recommended Decision', value);
}

export function buildStructuredMessage(
  payload: StructuredDecisionPayload | AskResilyticsResponse | ScenarioRunResult | ShockResult,
): string {
  const sections = [
    payload.problem ? `Problem\n${payload.problem}` : null,
    payload.cause ? `Cause\n${payload.cause}` : null,
    formatRecord('Impact', payload.impact),
    formatDecision(payload.recommended_decision),
    formatRecord('Expected Outcome', payload.expected_outcome),
  ].filter((section): section is string => Boolean(section));

  if (!sections.length) {
    return 'No structured decision response was returned.';
  }

  return sections.join('\n\n');
}
