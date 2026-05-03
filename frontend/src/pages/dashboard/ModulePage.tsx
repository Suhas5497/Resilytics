import { useMemo, useState } from 'react';
import { useNavigate } from 'react-router-dom';
import { useQuery } from '@tanstack/react-query';

import { useDashboardScopeParams, buildDashboardScopeKey } from '../../app/dashboardScope';
import { useAuth } from '../../auth/AuthContext';
import { KeyValueGrid } from '../../components/common/KeyValueGrid';
import { Panel } from '../../components/common/Panel';
import { StateBlock } from '../../components/common/StateBlock';
import { getDashboardSection } from '../../lib/api';
import { titleCase } from '../../lib/format';

interface ModulePageProps {
  title: string;
  subtitle: string;
  endpoint: string;
  executiveInterpretation?: string;
  includeKeys?: string[];
}

interface MetricCard {
  key: string;
  label: string;
  value: string;
  note: string;
}

const ROWS_PER_PAGE = 15;

function asObject(value: unknown): Record<string, unknown> {
  if (value && typeof value === 'object' && !Array.isArray(value)) {
    return value as Record<string, unknown>;
  }
  return {};
}

function isScalar(value: unknown): boolean {
  return !Array.isArray(value) && (typeof value !== 'object' || value === null);
}

function filteredPayload(data: Record<string, unknown>, includeKeys?: string[]): Record<string, unknown> {
  const withoutContractMeta = Object.fromEntries(
    Object.entries(data).filter(([key]) => key !== 'contract_version' && key !== 'scope_echo'),
  );

  if (!includeKeys || includeKeys.length === 0) {
    return withoutContractMeta;
  }
  const includeSet = new Set(includeKeys);
  return Object.fromEntries(Object.entries(withoutContractMeta).filter(([key]) => includeSet.has(key)));
}

function formatMetricValue(metricKey: string, value: unknown): string {
  if (value === null || value === undefined) {
    return '-';
  }

  if (typeof value === 'boolean') {
    return value ? 'Yes' : 'No';
  }

  if (typeof value === 'number') {
    if (!Number.isFinite(value)) {
      return '-';
    }

    const normalizedKey = metricKey.toLowerCase();
    const percentLike =
      normalizedKey.includes('percent') ||
      normalizedKey.includes('probability') ||
      normalizedKey.includes('confidence') ||
      normalizedKey.includes('ratio');

    if (percentLike) {
      const normalizedPercent =
        Math.abs(value) <= 1 && !normalizedKey.includes('percent') ? value * 100 : value;
      return `${normalizedPercent.toFixed(2)}%`;
    }

    if (Number.isInteger(value)) {
      return new Intl.NumberFormat('en-US').format(value);
    }

    return new Intl.NumberFormat('en-US', {
      minimumFractionDigits: 2,
      maximumFractionDigits: 2,
    }).format(value);
  }

  if (typeof value === 'string') {
    const numeric = Number(value);
    if (Number.isFinite(numeric)) {
      return formatMetricValue(metricKey, numeric);
    }
  }

  return String(value);
}

function driverNote(title: string, label: string): string {
  return `${label} provides a structural signal for ${title.toLowerCase()} and informs executive interpretation.`;
}

export function ModulePage({
  title,
  subtitle,
  endpoint,
  executiveInterpretation,
  includeKeys,
}: ModulePageProps) {
  const [tab, setTab] = useState<'overview' | 'evidence' | 'method'>('overview');
  const [tablePages, setTablePages] = useState<Record<string, number>>({});
  const navigate = useNavigate();
  const scopeParams = useDashboardScopeParams();
  const scopeKey = buildDashboardScopeKey(scopeParams);
  const { user } = useAuth();
  const normalizedRole = String(user?.role || '').trim().toLowerCase();
  const isPrivilegedUser = normalizedRole === 'admin' || normalizedRole === 'owner';

  const query = useQuery({
    queryKey: ['dashboard', endpoint, includeKeys?.join('|') || 'all', scopeKey],
    queryFn: () => getDashboardSection<Record<string, unknown>>(endpoint, scopeParams),
  });

  const data = useMemo<Record<string, unknown>>(
    () => filteredPayload(query.data ?? {}, includeKeys),
    [includeKeys, query.data],
  );

  const scalarEntries = useMemo<Record<string, unknown>>(() => {
    return Object.fromEntries(Object.entries(data).filter(([, value]) => isScalar(value)));
  }, [data]);

  const objectSections = useMemo(() => {
    return Object.entries(data).filter(([, value]) => value && typeof value === 'object' && !Array.isArray(value));
  }, [data]);

  const arraySections = useMemo(() => {
    return Object.entries(data).filter(([, value]) => Array.isArray(value));
  }, [data]);

  const summaryEntries = useMemo<Record<string, unknown>>(() => {
    if (Object.keys(scalarEntries).length > 0) {
      return scalarEntries;
    }

    const flattened: Record<string, unknown> = {};
    for (const [sectionKey, sectionValue] of objectSections) {
      const nested = asObject(sectionValue);
      for (const [nestedKey, nestedValue] of Object.entries(nested)) {
        if (!isScalar(nestedValue)) {
          continue;
        }
        const key = objectSections.length > 1 ? `${sectionKey}_${nestedKey}` : nestedKey;
        flattened[key] = nestedValue;
        if (Object.keys(flattened).length >= 12) {
          return flattened;
        }
      }
    }
    return flattened;
  }, [objectSections, scalarEntries]);

  const metricStream = useMemo(() => {
    return Object.entries(summaryEntries).map(([key, value]) => ({
      key,
      label: titleCase(key),
      value: formatMetricValue(key, value),
    }));
  }, [summaryEntries]);

  const heroMetrics = useMemo<MetricCard[]>(
    () =>
      metricStream.slice(0, 4).map((metric) => ({
        ...metric,
        note: 'Current snapshot',
      })),
    [metricStream],
  );

  const driverMetrics = useMemo<MetricCard[]>(() => {
    const heroKeys = new Set(heroMetrics.map((metric) => metric.key));
    const candidates: MetricCard[] = [];

    for (const [sectionKey, sectionValue] of objectSections) {
      const nested = asObject(sectionValue);
      const firstScalar = Object.entries(nested).find(([, nestedValue]) => isScalar(nestedValue));
      if (!firstScalar) {
        continue;
      }

      const [nestedKey, nestedValue] = firstScalar;
      const combinedKey = `${sectionKey}_${nestedKey}`;
      if (heroKeys.has(combinedKey) || heroKeys.has(nestedKey)) {
        continue;
      }

      const label = `${titleCase(sectionKey)} ${titleCase(nestedKey)}`.trim();
      candidates.push({
        key: combinedKey,
        label,
        value: formatMetricValue(nestedKey, nestedValue),
        note: driverNote(title, label),
      });
    }

    if (candidates.length < 4) {
      for (const metric of metricStream) {
        if (candidates.length >= 4) {
          break;
        }
        if (heroKeys.has(metric.key) || candidates.some((item) => item.key === metric.key)) {
          continue;
        }
        candidates.push({
          key: metric.key,
          label: metric.label,
          value: metric.value,
          note: driverNote(title, metric.label),
        });
      }
    }

    return candidates.slice(0, 4);
  }, [heroMetrics, metricStream, objectSections, title]);

  const setTablePage = (sectionKey: string, page: number, totalPages: number) => {
    const nextPage = Math.max(1, Math.min(totalPages, page));
    setTablePages((previous) => ({
      ...previous,
      [sectionKey]: nextPage,
    }));
  };

  if (query.isLoading) {
    return <StateBlock title={`Loading ${title}`} description="Retrieving intelligence module data." />;
  }

  if (query.isError) {
    return (
      <StateBlock
        title={`Failed to load ${title}`}
        description="Backend request failed. Verify ingestion and auth session."
        tone="danger"
      />
    );
  }

  if (!Object.keys(data).length) {
    return <StateBlock title={`No ${title} data`} description="Endpoint returned an empty payload." />;
  }

  return (
    <div className="space-y-8">
      <section className="institutional-card p-6">
        <p className="text-xs uppercase tracking-[0.12em] text-slate-400">Layer 1 - Executive Verdict</p>
        <div className="mt-3 grid gap-5 lg:grid-cols-[1.3fr_1fr]">
          <div>
            <h2 className="text-3xl font-semibold text-slate-50">{title}</h2>
            <p className="mt-3 text-sm leading-7 text-slate-300">
              {executiveInterpretation ||
                `${title} converts analytical signals into executive-grade decision posture. Conclusions are presented before evidence.`}
            </p>
          </div>
          <div className="grid gap-2 sm:grid-cols-2">
            {heroMetrics.map((metric) => (
              <article key={metric.key} className="metric-tile">
                <p>{metric.label}</p>
                <strong>{metric.value}</strong>
                <span>{metric.note}</span>
              </article>
            ))}
          </div>
        </div>
      </section>

      <section className="space-y-3">
        <p className="text-xs uppercase tracking-[0.12em] text-slate-400">Layer 2 - Structural Driver Overview</p>
        <div className="grid gap-4 lg:grid-cols-4">
          {driverMetrics.map((metric) => (
            <article key={`driver-${metric.key}`} className="institutional-card p-4">
              <p className="text-xs uppercase tracking-[0.1em] text-slate-400">{metric.label}</p>
              <p className="mt-2 text-2xl font-semibold text-slate-100">{metric.value}</p>
              <p className="mt-2 text-xs text-slate-400">{metric.note}</p>
            </article>
          ))}
        </div>
      </section>

      <section className="grid gap-6 lg:grid-cols-[320px_1fr]">
        <aside className="institutional-card h-fit p-4">
          <p className="text-xs uppercase tracking-[0.12em] text-slate-400">Layer 3 - Interpretation Rail</p>
          <h3 className="mt-2 text-lg font-semibold text-slate-100">Executive interpretation</h3>
          <p className="mt-2 text-sm leading-7 text-slate-300">
            This module preserves full analytical depth and reorganizes it into conclusion-supported evidence clusters.
          </p>
          <div className="mt-4 rounded-lg border border-slate-800 bg-slate-950/60 p-3 text-xs text-slate-400">
            <p className="font-semibold uppercase tracking-[0.1em] text-slate-300">Contextual explanation</p>
            <p className="mt-1">
              Data points shown in tabs are grouped by decision relevance and support export-ready interpretation.
            </p>
          </div>
        </aside>

        <div className="space-y-4">
          <div className="flex flex-wrap gap-2">
            <button
              type="button"
              onClick={() => setTab('overview')}
              className={`rounded-lg border px-3 py-2 text-xs font-semibold transition ${
                tab === 'overview'
                  ? 'border-teal-400/70 bg-teal-500/10 text-teal-200'
                  : 'border-slate-700 text-slate-300 hover:border-slate-500'
              }`}
            >
              Driver Metrics
            </button>
            <button
              type="button"
              onClick={() => setTab('evidence')}
              className={`rounded-lg border px-3 py-2 text-xs font-semibold transition ${
                tab === 'evidence'
                  ? 'border-teal-400/70 bg-teal-500/10 text-teal-200'
                  : 'border-slate-700 text-slate-300 hover:border-slate-500'
              }`}
            >
              Analytical Evidence
            </button>
            <button
              type="button"
              onClick={() => setTab('method')}
              className={`rounded-lg border px-3 py-2 text-xs font-semibold transition ${
                tab === 'method'
                  ? 'border-teal-400/70 bg-teal-500/10 text-teal-200'
                  : 'border-slate-700 text-slate-300 hover:border-slate-500'
              }`}
            >
              Method + Governance
            </button>
          </div>

          {tab === 'overview' && (
            <div className="space-y-4">
              {Object.keys(summaryEntries).length > 0 && (
                <Panel title={title} subtitle={subtitle}>
                  <KeyValueGrid data={summaryEntries} />
                </Panel>
              )}

              {objectSections.length > 0 && (
                <div className="grid gap-4 xl:grid-cols-2">
                  {objectSections.map(([key, value]) => (
                    <Panel key={key} title={titleCase(key)} subtitle="Contextual explanation above every chart block">
                      <p className="mb-3 text-xs text-slate-400">
                        Micro-insight: {titleCase(key)} provides structural evidence supporting the executive verdict.
                      </p>
                      <KeyValueGrid data={asObject(value)} />
                    </Panel>
                  ))}
                </div>
              )}
            </div>
          )}

          {tab === 'evidence' && (
            <div className="space-y-4">
              {arraySections.map(([key, value]) => {
                const rows = (value as Array<Record<string, unknown>>).filter(
                  (row) => row && typeof row === 'object' && !Array.isArray(row),
                );
                if (!rows.length) {
                  return null;
                }
                const columns = Object.keys(rows[0]);
                const totalPages = Math.max(1, Math.ceil(rows.length / ROWS_PER_PAGE));
                const currentPage = Math.max(1, Math.min(tablePages[key] || 1, totalPages));
                const pageStart = (currentPage - 1) * ROWS_PER_PAGE;
                const visibleRows = rows.slice(pageStart, pageStart + ROWS_PER_PAGE);

                return (
                  <details key={key} className="institutional-card p-4" open>
                    <summary className="cursor-pointer text-sm font-semibold text-slate-100">{titleCase(key)}</summary>
                    <p className="mt-2 text-xs text-slate-400">
                      Micro-insight: this evidence cluster supports conclusions and preserves full analytical granularity.
                    </p>
                    <div className="mt-3 overflow-x-auto rounded-xl border border-slate-700/80">
                      <table className="min-w-full divide-y divide-slate-700 text-sm">
                        <thead className="bg-slate-950/70 text-xs uppercase tracking-wide text-slate-400">
                          <tr>
                            {columns.map((column) => (
                              <th key={column} className="px-3 py-2 text-left font-medium">
                                {titleCase(column)}
                              </th>
                            ))}
                          </tr>
                        </thead>
                        <tbody className="divide-y divide-slate-800 bg-slate-900/50 text-slate-200">
                          {visibleRows.map((row, rowIndex) => (
                            <tr key={`${key}-${pageStart + rowIndex}`}>
                              {columns.map((column) => (
                                <td key={`${key}-${pageStart + rowIndex}-${column}`} className="whitespace-nowrap px-3 py-2">
                                  {formatMetricValue(column, row[column])}
                                </td>
                              ))}
                            </tr>
                          ))}
                        </tbody>
                      </table>
                    </div>

                    <div className="mt-3 flex flex-wrap items-center justify-between gap-2 text-xs text-slate-400">
                      <p>
                        Showing {pageStart + 1}-{Math.min(pageStart + ROWS_PER_PAGE, rows.length)} of {rows.length}
                      </p>
                      {totalPages > 1 && (
                        <div className="flex items-center gap-2">
                          <button
                            type="button"
                            onClick={() => setTablePage(key, currentPage - 1, totalPages)}
                            disabled={currentPage === 1}
                            className="rounded-md border border-slate-700 px-2 py-1 text-xs text-slate-300 disabled:opacity-50"
                          >
                            Prev
                          </button>
                          <span>
                            Page {currentPage} / {totalPages}
                          </span>
                          <button
                            type="button"
                            onClick={() => setTablePage(key, currentPage + 1, totalPages)}
                            disabled={currentPage === totalPages}
                            className="rounded-md border border-slate-700 px-2 py-1 text-xs text-slate-300 disabled:opacity-50"
                          >
                            Next
                          </button>
                        </div>
                      )}
                    </div>
                  </details>
                );
              })}
            </div>
          )}

          {tab === 'method' && (
            <Panel title="Method and payload notes" subtitle="Governance-grade documentation and raw payload controls">
              <div className="space-y-3">
                <div className="rounded-lg border border-slate-700 bg-slate-950/60 p-3 text-xs text-slate-300">
                  <p className="font-semibold text-slate-100">Applied scope</p>
                  <p className="mt-1">
                    Company `{scopeParams.scope_company}` | Snapshot {scopeParams.scope_snapshot_index}% | Compare to
                    last snapshot {scopeParams.scope_compare_to_last_snapshot ? 'on' : 'off'} | Multi-quarter overlay{' '}
                    {scopeParams.scope_multi_quarter_overlay ? 'on' : 'off'}
                  </p>
                </div>

                {isPrivilegedUser ? (
                  <details className="rounded-lg border border-slate-700 bg-slate-950/60 p-3">
                    <summary className="cursor-pointer text-sm font-semibold text-slate-100">Raw endpoint payload</summary>
                    <pre className="mt-3 overflow-x-auto text-xs text-slate-300">{JSON.stringify(data, null, 2)}</pre>
                  </details>
                ) : (
                  <div className="rounded-lg border border-slate-700 bg-slate-950/60 p-3 text-xs text-slate-400">
                    Raw payload visibility is limited to admin and owner roles. Use governance/export workflows for
                    board-ready artifacts.
                  </div>
                )}
              </div>
            </Panel>
          )}
        </div>
      </section>

      <section className="institutional-card p-5">
        <p className="text-xs uppercase tracking-[0.12em] text-slate-400">Layer 4 - Strategic Simulation & Forward Intelligence</p>
        <p className="mt-2 text-sm text-slate-300">
          Decision quality increases when this module is evaluated alongside scenario rankings and confidence bands.
        </p>
        <button
          type="button"
          onClick={() => navigate('/dashboard/decision-scenarios')}
          className="mt-3 rounded-lg border border-teal-500/50 bg-teal-500/10 px-4 py-2 text-sm font-semibold text-teal-200 transition hover:border-teal-400"
        >
          Open Scenario Lab
        </button>
      </section>
    </div>
  );
}
