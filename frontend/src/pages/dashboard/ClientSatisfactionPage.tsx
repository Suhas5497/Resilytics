import { useMemo } from 'react';
import { useQuery } from '@tanstack/react-query';
import { MessageCircle, Star, ThumbsUp, Trophy } from 'lucide-react';
import {
  Bar,
  BarChart,
  CartesianGrid,
  ResponsiveContainer,
  Tooltip,
  XAxis,
  YAxis,
} from 'recharts';

import { Panel } from '../../components/common/Panel';
import { StateBlock } from '../../components/common/StateBlock';
import { StatCard } from '../../components/common/StatCard';
import { request } from '../../lib/api';
import { formatNumber } from '../../lib/format';

interface TopRatedApp {
  title: string;
  rating: number;
  reviews_count: number;
}

interface MarketplaceOverview {
  company_id: number;
  apps: number;
  categories: number;
  reviews: number;
  pricing_plans: number;
  top_rated_apps: TopRatedApp[];
}

export function ClientSatisfactionPage() {
  const overviewQuery = useQuery({
    queryKey: ['shopify', 'apps-overview'],
    queryFn: () => request<MarketplaceOverview>('/api/v1/shopify/apps/overview'),
  });

  const topRated = useMemo(() => {
    return (overviewQuery.data?.top_rated_apps ?? []).map((item) => ({
      name: item.title,
      rating: Number(item.rating || 0),
      reviews: Number(item.reviews_count || 0),
    }));
  }, [overviewQuery.data?.top_rated_apps]);

  const averageRating = useMemo(() => {
    if (!topRated.length) {
      return 0;
    }
    return topRated.reduce((sum, row) => sum + row.rating, 0) / topRated.length;
  }, [topRated]);

  if (overviewQuery.isLoading) {
    return (
      <StateBlock
        title="Loading client satisfaction"
        description="Collecting marketplace trust and sentiment indicators."
      />
    );
  }

  if (overviewQuery.isError || !overviewQuery.data) {
    return (
      <StateBlock
        title="Client satisfaction data unavailable"
        description="Ingest Shopify marketplace dataset to unlock this panel."
        tone="danger"
      />
    );
  }

  return (
    <div className="page-grid">
      <section className="stats-grid">
        <StatCard
          label="Total Reviews"
          value={formatNumber(overviewQuery.data.reviews)}
          delta="All captured customer reviews"
          trend="up"
          icon={MessageCircle}
        />
        <StatCard
          label="Rated Apps"
          value={formatNumber(overviewQuery.data.apps)}
          delta={`${formatNumber(overviewQuery.data.categories)} categories covered`}
          trend="neutral"
          icon={ThumbsUp}
        />
        <StatCard
          label="Avg. Top Rating"
          value={averageRating.toFixed(2)}
          delta="Computed from top rated sample"
          trend={averageRating >= 4 ? 'up' : 'down'}
          icon={Star}
        />
        <StatCard
          label="Pricing Plans"
          value={formatNumber(overviewQuery.data.pricing_plans)}
          delta="Monitored for value perception"
          trend="up"
          icon={Trophy}
        />
      </section>

      <section className="charts-grid">
        <Panel title="Top Rated Apps" subtitle="Client satisfaction leaders by rating">
          {topRated.length ? (
            <div className="chart-wrap">
              <ResponsiveContainer width="100%" height="100%">
                <BarChart data={topRated} margin={{ top: 8, right: 12, bottom: 8, left: 0 }}>
                  <CartesianGrid vertical={false} strokeDasharray="3 3" />
                  <XAxis dataKey="name" interval={0} angle={-15} height={60} textAnchor="end" />
                  <YAxis domain={[0, 5]} />
                  <Tooltip />
                  <Bar dataKey="rating" fill="#3657e5" radius={[6, 6, 0, 0]} />
                </BarChart>
              </ResponsiveContainer>
            </div>
          ) : (
            <StateBlock title="No rating data" description="Ingest reviews to generate satisfaction analytics." />
          )}
        </Panel>

        <Panel title="Review Volume" subtitle="Trust strength by app">
          {topRated.length ? (
            <div className="table-wrap">
              <table>
                <thead>
                  <tr>
                    <th>App</th>
                    <th>Rating</th>
                    <th>Reviews</th>
                  </tr>
                </thead>
                <tbody>
                  {topRated.map((row) => (
                    <tr key={`${row.name}-${row.rating}`}>
                      <td>{row.name}</td>
                      <td>{row.rating.toFixed(2)}</td>
                      <td>{formatNumber(row.reviews)}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          ) : (
            <StateBlock title="No review sample" description="No top rated apps available yet." />
          )}
        </Panel>
      </section>
    </div>
  );
}
