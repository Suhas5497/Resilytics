import { Play, RefreshCcw, UploadCloud, Waves } from 'lucide-react';
import { useMemo, useState } from 'react';

import { buildAccessPolicy } from '../../auth/access';
import { useAuth } from '../../auth/AuthContext';
import { Panel } from '../../components/common/Panel';
import { StateBlock } from '../../components/common/StateBlock';
import { buildInternalHeaders, isApiError, request } from '../../lib/api';
import type { OperationAction } from '../../types/models';

interface ActionResult {
  status: 'idle' | 'running' | 'success' | 'error';
  message?: string;
  payload?: unknown;
}

const ACTION_SECTIONS: Array<{ title: string; actions: OperationAction[] }> = [
  {
    title: 'Testing',
    actions: [
      {
        key: 'run-tests',
        label: 'Run Tests',
        description: 'Run backend readiness check and return service status.',
        method: 'GET',
        endpoint: '/health/ready',
      },
    ],
  },
  {
    title: 'Data Ingestion',
    actions: [
      {
        key: 'ingest-shopify-7-csv',
        label: 'Ingest Shopify 7 CSV',
        description: 'Start asynchronous Shopify marketplace ingestion job.',
        method: 'POST',
        endpoint: '/api/v1/shopify/apps/jobs/ingest-marketplace?dataset=shopify_apps&include_reviews=false',
        requiresInternalKey: true,
      },
      {
        key: 'recompute-daily',
        label: 'Recompute Daily',
        description: 'Rebuild daily revenue aggregations from fact sales.',
        method: 'POST',
        endpoint: '/api/v1/kpi/warehouse/recompute-daily',
        requiresInternalKey: true,
      },
    ],
  },
  {
    title: 'Snapshots',
    actions: [
      {
        key: 'generate-snapshot',
        label: 'Generate Snapshot',
        description: 'Create a new KPI warehouse snapshot.',
        method: 'POST',
        endpoint: '/api/v1/kpi/warehouse/generate-snapshot',
        requiresInternalKey: true,
      },
      {
        key: 'get-kpi-snapshot',
        label: 'Get KPI Snapshot',
        description: 'Fetch latest KPI snapshot values for current company.',
        method: 'GET',
        endpoint: '/api/v1/kpi/snapshot',
      },
    ],
  },
  {
    title: 'Analytics',
    actions: [
      {
        key: 'monthly-trend',
        label: 'Monthly Trend',
        description: 'Get month-by-month revenue trend.',
        method: 'GET',
        endpoint: '/api/v1/kpi/monthly-trend',
      },
      {
        key: 'top-products',
        label: 'Top Products',
        description: 'Analyze product concentration and top performers.',
        method: 'GET',
        endpoint: '/api/v1/kpi/top-products',
      },
      {
        key: 'hourly-distribution',
        label: 'Hourly Distribution',
        description: 'Inspect intraday order and revenue distribution.',
        method: 'GET',
        endpoint: '/api/v1/kpi/hourly-distribution',
      },
      {
        key: 'growth-metrics',
        label: 'Growth Metrics',
        description: 'Compute growth consistency and velocity metrics.',
        method: 'GET',
        endpoint: '/api/v1/kpi/growth-metrics',
      },
      {
        key: 'intelligence-controller',
        label: 'Intelligence Controller',
        description: 'Run intelligence controller with persistence enabled.',
        method: 'POST',
        endpoint: '/api/v1/intelligence/controller/run',
        requiresInternalKey: true,
        body: { persist_drift: true },
      },
      {
        key: 'policy-preview',
        label: 'Policy Preview',
        description: 'Preview strategy ranking without persisting changes.',
        method: 'GET',
        endpoint: '/api/v1/intelligence/policy/preview',
      },
      {
        key: 'run-full-pipeline',
        label: 'Run Full Pipeline',
        description: 'Run ingestion, aggregation and snapshot asynchronously.',
        method: 'POST',
        endpoint: '/api/v1/kpi/warehouse/jobs/run-pipeline?include_ingestion=true&dataset=sales_batches&source_type=csv',
        requiresInternalKey: true,
      },
    ],
  },
];

export function OperationsPage() {
  const { user } = useAuth();
  const accessPolicy = buildAccessPolicy(user?.role);
  const [internalApiKey, setInternalApiKey] = useState<string>('');
  const [resultMap, setResultMap] = useState<Record<string, ActionResult>>({});
  const [lastAction, setLastAction] = useState<string>('');

  const flattened = useMemo(() => ACTION_SECTIONS.flatMap((section) => section.actions), []);

  if (!accessPolicy.canAccessAdministration) {
    return (
      <StateBlock
        title="Admin console restricted"
        description="Operations tooling is available only to platform administrators and is hidden from the executive demo path."
      />
    );
  }

  const executeAction = async (action: OperationAction) => {
    if (action.requiresInternalKey && !internalApiKey.trim()) {
      setResultMap((prev) => ({
        ...prev,
        [action.key]: {
          status: 'error',
          message: 'Internal API key required for this action.',
        },
      }));
      setLastAction(action.key);
      return;
    }

    setResultMap((prev) => ({ ...prev, [action.key]: { status: 'running', message: 'Executing...' } }));
    setLastAction(action.key);

    try {
      const payload = await request<unknown>(action.endpoint, {
        method: action.method,
        data: action.body,
        headers: action.requiresInternalKey ? buildInternalHeaders(internalApiKey.trim()) : undefined,
      });

      setResultMap((prev) => ({
        ...prev,
        [action.key]: { status: 'success', message: 'Completed successfully.', payload },
      }));
    } catch (error) {
      setResultMap((prev) => ({
        ...prev,
        [action.key]: {
          status: 'error',
          message: isApiError(error) ? error.message : 'Operation failed.',
        },
      }));
    }
  };

  const activeResult = lastAction ? resultMap[lastAction] : null;

  return (
    <div className="page-grid">
      <Panel
        title="Operations Control Panel"
        subtitle="Execute system operations and monitor pipeline outcomes"
        action={<span className="muted-chip">{flattened.length} actions ready</span>}
      >
        <div className="internal-key-row">
          <label htmlFor="internal-key">Internal API Key (required for admin actions)</label>
          <input
            id="internal-key"
            type="password"
            value={internalApiKey}
            onChange={(event) => setInternalApiKey(event.target.value)}
            placeholder="Enter x-internal-api-key"
          />
        </div>
      </Panel>

      {ACTION_SECTIONS.map((section) => (
        <Panel key={section.title} title={section.title}>
          <div className="action-grid">
            {section.actions.map((action) => {
              const state = resultMap[action.key]?.status || 'idle';
              const running = state === 'running';

              return (
                <article key={action.key} className="action-card">
                  <header>
                    <div className="action-icon" aria-hidden="true">
                      {section.title === 'Testing' ? (
                        <Play size={16} />
                      ) : section.title === 'Data Ingestion' ? (
                        <UploadCloud size={16} />
                      ) : section.title === 'Snapshots' ? (
                        <RefreshCcw size={16} />
                      ) : (
                        <Waves size={16} />
                      )}
                    </div>
                    <div>
                      <h4>{action.label}</h4>
                      <p>{action.description}</p>
                    </div>
                  </header>

                  <button
                    type="button"
                    className="action-button"
                    onClick={() => executeAction(action)}
                    disabled={running}
                  >
                    {running ? 'Executing...' : 'Execute'}
                  </button>
                </article>
              );
            })}
          </div>
        </Panel>
      ))}

      <Panel title="Execution Result" subtitle={lastAction ? `Latest: ${lastAction}` : 'Run an action to inspect output'}>
        {!activeResult && (
          <StateBlock title="No operation executed" description="Select any action card to run backend operations." />
        )}

        {activeResult && (
          <div className="result-block">
            <p className={`result-status ${activeResult.status}`}>{activeResult.status.toUpperCase()}</p>
            <p>{activeResult.message}</p>
            {activeResult.payload !== undefined && activeResult.payload !== null && (
              <pre>{JSON.stringify(activeResult.payload, null, 2)}</pre>
            )}
          </div>
        )}
      </Panel>
    </div>
  );
}
