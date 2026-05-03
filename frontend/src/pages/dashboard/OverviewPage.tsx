import { useMemo } from 'react';
import { useQuery } from '@tanstack/react-query';
import { Activity, DollarSign, ShoppingCart, Users } from 'lucide-react';
import {
  Area,
  AreaChart,
  Bar,
  BarChart,
  CartesianGrid,
  ResponsiveContainer,
  Tooltip,
  XAxis,
  YAxis,
} from 'recharts';

import { buildDashboardScopeKey, useDashboardScopeParams } from '../../app/dashboardScope';
import { Panel } from '../../components/common/Panel';
import { StateBlock } from '../../components/common/StateBlock';
import { StatCard } from '../../components/common/StatCard';
import { getDashboardSection } from '../../lib/api';
import { formatAxisCurrency, formatCurrency, formatNumber, formatPercent, monthLabel } from '../../lib/format';

interface MonthlyPoint {
  month?: number;
  revenue?: number;
  orders?: number;
}

function readNumber(source: Record<string, unknown>, key: string): number {
  const value = source[key];
  if (typeof value === 'number') {
    return value;
  }
  if (typeof value === 'string') {
    return Number(value) || 0;
  }
  return 0;
}

function readText(source: Record<string, unknown>, key: string): string {
  const value = source[key];
  return typeof value === 'string' ? value : '-';
}

export function OverviewPage() {
  const scopeParams = useDashboardScopeParams();
  const scopeKey = buildDashboardScopeKey(scopeParams);

  const overviewQuery = useQuery({
    queryKey: ['dashboard', 'overview', scopeKey],
    queryFn: () => getDashboardSection<Record<string, unknown>>('overview', scopeParams),
  });

  const growthQuery = useQuery({
    queryKey: ['dashboard', 'growth-engine', scopeKey],
    queryFn: () => getDashboardSection<Record<string, unknown>>('growth-engine', scopeParams),
  });

  const snapshot = useMemo<Record<string, unknown>>(
    () => (overviewQuery.data?.snapshot as Record<string, unknown> | undefined) ?? {},
    [overviewQuery.data?.snapshot],
  );
  const growthMetrics = useMemo<Record<string, unknown>>(
    () => (overviewQuery.data?.growth_metrics as Record<string, unknown> | undefined) ?? {},
    [overviewQuery.data?.growth_metrics],
  );
  const riskSummary = useMemo<Record<string, unknown>>(
    () => (overviewQuery.data?.risk_summary as Record<string, unknown> | undefined) ?? {},
    [overviewQuery.data?.risk_summary],
  );

  const monthlyTrend = useMemo<MonthlyPoint[]>(
    () => (growthQuery.data?.monthly_trend as MonthlyPoint[] | undefined) ?? [],
    [growthQuery.data?.monthly_trend],
  );

  const chartData = useMemo(() => {
    return monthlyTrend.map((row) => ({
      month: monthLabel(row.month),
      revenue: Number(row.revenue || 0),
      orders: Number(row.orders || 0),
    }));
  }, [monthlyTrend]);

  const alerts = useMemo(() => {
    const cards: Array<{ title: string; level: 'high' | 'medium' | 'low'; detail: string }> = [];

    const portfolioRisk = readNumber(riskSummary, 'portfolio_risk_index');
    if (portfolioRisk >= 60) {
      cards.push({
        title: 'Portfolio risk exceeds threshold',
        level: 'high',
        detail: `Risk index at ${portfolioRisk.toFixed(1)} indicates concentration pressure.`,
      });
    }

    const growth = readNumber(growthMetrics, 'average_monthly_growth');
    if (growth >= 0) {
      cards.push({
        title: 'Positive growth trajectory',
        level: 'medium',
        detail: `${formatPercent(growth, 2)} average monthly growth detected.`,
      });
    }

    cards.push({
      title: 'Monitoring pipeline healthy',
      level: 'low',
      detail: 'Dashboard data sync and baseline computations are operational.',
    });

    return cards;
  }, [growthMetrics, riskSummary]);

  if (overviewQuery.isLoading || growthQuery.isLoading) {
    return <StateBlock title="Loading dashboard" description="Fetching business intelligence modules." />;
  }

  if (overviewQuery.isError || growthQuery.isError) {
    return (
      <StateBlock
        title="Failed to load dashboard data"
        description="Verify backend connectivity and authentication session."
        tone="danger"
      />
    );
  }

  return (
    <div className="space-y-6 sm:space-y-8">
      <section className="grid gap-4 sm:grid-cols-2 xl:grid-cols-4">
        <StatCard
          label="Total Revenue"
          value={formatCurrency(readNumber(snapshot, 'total_revenue'))}
          delta={`${formatPercent(readNumber(growthMetrics, 'average_monthly_growth'), 2)} vs avg month`}
          trend={readNumber(growthMetrics, 'average_monthly_growth') >= 0 ? 'up' : 'down'}
          icon={DollarSign}
        />
        <StatCard
          label="Total Orders"
          value={formatNumber(readNumber(snapshot, 'total_orders'))}
          delta={`${formatNumber(readNumber(snapshot, 'valid_order_rows'))} valid rows`}
          trend="up"
          icon={ShoppingCart}
        />
        <StatCard
          label="Average Order Value"
          value={formatCurrency(readNumber(snapshot, 'average_order_value'))}
          delta={`Top product: ${readText(snapshot, 'top_product')}`}
          trend="neutral"
          icon={Users}
        />
        <StatCard
          label="Portfolio Risk"
          value={formatPercent(readNumber(riskSummary, 'portfolio_risk_index'), 1)}
          delta={`Top city: ${readText(snapshot, 'top_city')}`}
          trend={readNumber(riskSummary, 'portfolio_risk_index') > 55 ? 'down' : 'up'}
          icon={Activity}
        />
      </section>

      <section className="grid gap-4 lg:grid-cols-[minmax(0,2fr)_minmax(0,1.3fr)] xl:gap-6">
        <Panel title="Revenue Trend" subtitle="Monthly revenue performance">
          {chartData.length ? (
            <div className="h-64 sm:h-72 lg:h-80">
              <ResponsiveContainer width="100%" height="100%">
                <AreaChart data={chartData} margin={{ top: 8, right: 12, left: 4, bottom: 4 }}>
                  <defs>
                    <linearGradient id="revenueFill" x1="0" x2="0" y1="0" y2="1">
                      <stop offset="5%" stopColor="#2f58ff" stopOpacity={0.35} />
                      <stop offset="95%" stopColor="#2f58ff" stopOpacity={0.05} />
                    </linearGradient>
                  </defs>
                  <CartesianGrid vertical={false} strokeDasharray="3 3" />
                  <XAxis dataKey="month" tick={{ fontSize: 11 }} minTickGap={18} interval="preserveStartEnd" />
                  <YAxis tick={{ fontSize: 11 }} width={74} tickFormatter={(value) => formatAxisCurrency(Number(value || 0))} />
                  <Tooltip />
                  <Area type="monotone" dataKey="revenue" stroke="#2f58ff" fill="url(#revenueFill)" />
                </AreaChart>
              </ResponsiveContainer>
            </div>
          ) : (
            <StateBlock title="No trend data" description="Run ingestion and recompute operations." />
          )}
        </Panel>

        <Panel title="Order Volume" subtitle="Monthly order distribution">
          {chartData.length ? (
            <div className="h-64 sm:h-72 lg:h-80">
              <ResponsiveContainer width="100%" height="100%">
                <BarChart data={chartData} margin={{ top: 8, right: 12, left: 4, bottom: 4 }}>
                  <CartesianGrid vertical={false} strokeDasharray="3 3" />
                  <XAxis dataKey="month" tick={{ fontSize: 11 }} minTickGap={18} interval="preserveStartEnd" />
                  <YAxis tick={{ fontSize: 11 }} width={60} />
                  <Tooltip />
                  <Bar dataKey="orders" fill="#3a4fbf" radius={[6, 6, 0, 0]} />
                </BarChart>
              </ResponsiveContainer>
            </div>
          ) : (
            <StateBlock title="No order distribution" description="Awaiting monthly trend points." />
          )}
        </Panel>
      </section>

      <Panel title="Recent Alerts & Insights" subtitle="Automated intelligence signals">
        <div className="space-y-3">
          {alerts.map((alert) => (
            <article
              key={alert.title}
              className="flex items-start justify-between gap-4 rounded-2xl border border-slate-800/80 bg-slate-900/70 p-4 text-sm shadow-[0_18px_45px_rgba(15,23,42,0.65)] backdrop-blur-md"
            >
              <div className="space-y-1">
                <h3 className="text-[13px] font-semibold tracking-tight text-slate-50">
                  {alert.title}
                </h3>
                <p className="text-[13px] text-slate-300">{alert.detail}</p>
              </div>
              <span
                className={`inline-flex items-center rounded-full px-2.5 py-1 text-[11px] font-semibold uppercase tracking-wide ${
                  alert.level === 'high'
                    ? 'bg-rose-500/10 text-rose-300 ring-1 ring-rose-500/40'
                    : alert.level === 'medium'
                      ? 'bg-amber-500/10 text-amber-300 ring-1 ring-amber-500/40'
                      : 'bg-emerald-500/10 text-emerald-300 ring-1 ring-emerald-500/40'
                }`}
              >
                {alert.level === 'high' ? 'High risk' : alert.level === 'medium' ? 'Watch' : 'Healthy'}
              </span>
            </article>
          ))}
        </div>
      </Panel>
    </div>
  );
}
