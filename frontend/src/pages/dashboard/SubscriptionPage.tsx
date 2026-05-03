import { useState } from 'react';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';

import { buildDashboardScopeKey, useDashboardScopeParams } from '../../app/dashboardScope';
import { buildAccessPolicy } from '../../auth/access';
import { useAuth } from '../../auth/AuthContext';
import { Panel } from '../../components/common/Panel';
import { StateBlock } from '../../components/common/StateBlock';
import { getDashboardSection, isApiError, postDashboardSubscription } from '../../lib/api';

const PLAN_OPTIONS = ['starter', 'professional', 'advanced', 'enterprise'] as const;
const STATUS_OPTIONS = ['active', 'trial', 'paused', 'cancelled'] as const;

function normalizeEnumValue(value: unknown, allowed: readonly string[], fallback: string): string {
  const normalized = String(value || '').trim().toLowerCase();
  return allowed.includes(normalized) ? normalized : fallback;
}

function titleCase(value: string): string {
  return value.slice(0, 1).toUpperCase() + value.slice(1);
}

export function SubscriptionPage() {
  const { user } = useAuth();
  const accessPolicy = buildAccessPolicy(user?.role);
  const queryClient = useQueryClient();
  const scopeParams = useDashboardScopeParams();
  const scopeKey = buildDashboardScopeKey(scopeParams);
  const subscriptionQuery = useQuery({
    queryKey: ['dashboard', 'subscription', scopeKey],
    queryFn: () => getDashboardSection<Record<string, unknown>>('subscription', scopeParams),
  });

  const [plan, setPlan] = useState<string | null>(null);
  const [status, setStatus] = useState<string | null>(null);
  const [internalKey, setInternalKey] = useState<string>('');
  const [message, setMessage] = useState<string>('');

  const defaultPlan = normalizeEnumValue(subscriptionQuery.data?.subscription_plan, PLAN_OPTIONS, 'starter');
  const defaultStatus = normalizeEnumValue(subscriptionQuery.data?.subscription_status, STATUS_OPTIONS, 'active');
  const currentPlan = normalizeEnumValue(plan ?? defaultPlan, PLAN_OPTIONS, 'starter');
  const currentStatus = normalizeEnumValue(status ?? defaultStatus, STATUS_OPTIONS, 'active');

  const mutation = useMutation({
    mutationFn: () =>
      postDashboardSubscription(
        {
          subscription_plan: currentPlan,
          subscription_status: currentStatus,
        },
        internalKey,
      ),
    onSuccess: async () => {
      setMessage('Subscription updated successfully.');
      await queryClient.invalidateQueries({ queryKey: ['dashboard', 'subscription'] });
    },
    onError: (error) => {
      setMessage(isApiError(error) ? error.message : 'Failed to update subscription.');
    },
  });

  if (!accessPolicy.canAccessAdministration) {
    return (
      <StateBlock
        title="Admin console restricted"
        description="Subscription management is available only to platform administrators and is hidden from the executive demo path."
      />
    );
  }

  if (subscriptionQuery.isLoading) {
    return <StateBlock title="Loading subscription" description="Fetching billing profile." />;
  }

  if (subscriptionQuery.isError || !subscriptionQuery.data) {
    return (
      <StateBlock
        title="Failed to load subscription"
        description="The subscription endpoint is unavailable for this tenant."
        tone="danger"
      />
    );
  }

  return (
    <div className="page-grid">
      <Panel title="Subscription Profile" subtitle="Manage plan and contract status">
        <div className="subscription-grid">
          <article>
            <p>Company</p>
            <strong>{String(subscriptionQuery.data.company_name || '-')}</strong>
          </article>
          <article>
            <p>Current Plan</p>
            <strong>{titleCase(defaultPlan)}</strong>
          </article>
          <article>
            <p>Status</p>
            <strong>{titleCase(defaultStatus)}</strong>
          </article>
        </div>
      </Panel>

      <Panel title="Admin Update" subtitle="Requires admin role and x-internal-api-key">
        <div className="form-grid">
          <label>
            Plan
            <select value={currentPlan} onChange={(event) => setPlan(event.target.value)}>
              {PLAN_OPTIONS.map((option) => (
                <option key={option} value={option}>
                  {titleCase(option)}
                </option>
              ))}
            </select>
          </label>

          <label>
            Status
            <select value={currentStatus} onChange={(event) => setStatus(event.target.value)}>
              {STATUS_OPTIONS.map((option) => (
                <option key={option} value={option}>
                  {titleCase(option)}
                </option>
              ))}
            </select>
          </label>

          <label className="full-width">
            Internal API Key
            <input
              type="password"
              value={internalKey}
              onChange={(event) => setInternalKey(event.target.value)}
              placeholder="Enter x-internal-api-key"
            />
          </label>

          <button
            type="button"
            className="action-button wide"
            onClick={() => mutation.mutate()}
            disabled={mutation.isPending}
          >
            {mutation.isPending ? 'Updating...' : 'Update Subscription'}
          </button>
        </div>

        {message && <p className="inline-message">{message}</p>}
      </Panel>
    </div>
  );
}
