import { useEffect, useMemo, useRef, useState } from 'react';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { Bot, Loader2, MessageSquarePlus, SendHorizonal, Sparkles, User } from 'lucide-react';
import {
  Area,
  AreaChart,
  Bar,
  BarChart,
  CartesianGrid,
  Cell,
  Line,
  LineChart,
  Pie,
  PieChart,
  ResponsiveContainer,
  Scatter,
  ScatterChart,
  Tooltip,
  XAxis,
  YAxis,
} from 'recharts';

import { Panel } from '../../components/common/Panel';
import { StateBlock } from '../../components/common/StateBlock';
import { request } from '../../lib/api';
import { useAuth } from '../../auth/AuthContext';

interface AssistantCapabilities {
  llm?: {
    enabled?: boolean;
    provider?: string;
    model?: string;
  };
}

interface ConversationSummary {
  conversation_id: string;
  last_message_at: string | null;
  message_count: number;
}

interface ConversationListResponse {
  items: ConversationSummary[];
}

interface VisualizationSeries {
  key: string;
  label?: string;
  color?: string;
}

interface HeatmapCell {
  x?: string;
  y?: string;
  value?: number;
}

interface AssistantVisualization {
  id?: string;
  chart_type?: string;
  title?: string;
  description?: string;
  x_key?: string;
  y_key?: string;
  series?: VisualizationSeries[];
  data?: Array<Record<string, unknown>>;
  x_labels?: string[];
  y_labels?: string[];
  cells?: HeatmapCell[];
  min_value?: number;
  max_value?: number;
}

interface ConversationMessage {
  id: number;
  role: 'user' | 'assistant' | string;
  content: string;
  created_at?: string;
  metadata?: {
    visualizations?: AssistantVisualization[];
  };
}

interface ConversationMessagesResponse {
  conversation_id: string;
  items: ConversationMessage[];
}

interface AssistantChatResponse {
  conversation_id: string;
  answer: string;
  visualizations?: AssistantVisualization[];
}

function conversationLabel(item: ConversationSummary): string {
  const short = item.conversation_id.slice(0, 8);
  return `Chat ${short}`;
}

function conversationTime(timestamp: string | null): string {
  if (!timestamp) {
    return 'No activity';
  }
  const parsed = new Date(timestamp);
  if (Number.isNaN(parsed.valueOf())) {
    return 'Recently';
  }
  return parsed.toLocaleString();
}

const VISUALIZATION_PALETTE = ['#2dd4bf', '#38bdf8', '#818cf8', '#f59e0b', '#22c55e', '#f43f5e'];

function asNumber(value: unknown, fallback = 0): number {
  if (typeof value === 'number') {
    return Number.isFinite(value) ? value : fallback;
  }
  if (typeof value === 'string') {
    const parsed = Number(value);
    return Number.isFinite(parsed) ? parsed : fallback;
  }
  return fallback;
}

function extractVisualizations(metadata: ConversationMessage['metadata'] | undefined): AssistantVisualization[] {
  const raw = metadata?.visualizations;
  if (!Array.isArray(raw)) {
    return [];
  }
  return raw.filter((item) => item && typeof item === 'object');
}

function heatmapColor(value: number, min: number, max: number): string {
  const span = max - min;
  const normalized = span <= 0 ? 0.5 : Math.max(0, Math.min(1, (value - min) / span));
  const alpha = 0.12 + normalized * 0.72;
  return `rgba(45, 212, 191, ${alpha.toFixed(3)})`;
}

function VisualizationCard({ spec }: { spec: AssistantVisualization }) {
  const chartType = String(spec.chart_type || '').toLowerCase();
  const title = spec.title || 'Generated chart';
  const description = spec.description || '';
  const data = Array.isArray(spec.data) ? spec.data : [];
  const xKey = spec.x_key || 'label';
  const yKey = spec.y_key || 'value';
  const series =
    spec.series && spec.series.length
      ? spec.series
      : [{ key: yKey, label: yKey, color: VISUALIZATION_PALETTE[0] }];

  const renderTimeSeries = (mode: 'line' | 'bar' | 'area') => {
    if (!data.length) {
      return <p className="text-xs text-slate-400">No chart data available.</p>;
    }
    if (mode === 'bar') {
      return (
        <ResponsiveContainer width="100%" height={220}>
          <BarChart data={data}>
            <CartesianGrid strokeDasharray="3 3" stroke="#334155" />
            <XAxis dataKey={xKey} tickLine={false} axisLine={false} stroke="#94a3b8" />
            <YAxis tickLine={false} axisLine={false} stroke="#94a3b8" />
            <Tooltip />
            {series.slice(0, 4).map((item, index) => (
              <Bar
                key={`${item.key}-${index}`}
                dataKey={item.key}
                fill={item.color || VISUALIZATION_PALETTE[index % VISUALIZATION_PALETTE.length]}
                name={item.label || item.key}
                radius={[4, 4, 0, 0]}
              />
            ))}
          </BarChart>
        </ResponsiveContainer>
      );
    }
    if (mode === 'area') {
      return (
        <ResponsiveContainer width="100%" height={220}>
          <AreaChart data={data}>
            <CartesianGrid strokeDasharray="3 3" stroke="#334155" />
            <XAxis dataKey={xKey} tickLine={false} axisLine={false} stroke="#94a3b8" />
            <YAxis tickLine={false} axisLine={false} stroke="#94a3b8" />
            <Tooltip />
            {series.slice(0, 3).map((item, index) => (
              <Area
                key={`${item.key}-${index}`}
                type="monotone"
                dataKey={item.key}
                stroke={item.color || VISUALIZATION_PALETTE[index % VISUALIZATION_PALETTE.length]}
                fill={item.color || VISUALIZATION_PALETTE[index % VISUALIZATION_PALETTE.length]}
                fillOpacity={0.24}
                name={item.label || item.key}
              />
            ))}
          </AreaChart>
        </ResponsiveContainer>
      );
    }
    return (
      <ResponsiveContainer width="100%" height={220}>
        <LineChart data={data}>
          <CartesianGrid strokeDasharray="3 3" stroke="#334155" />
          <XAxis dataKey={xKey} tickLine={false} axisLine={false} stroke="#94a3b8" />
          <YAxis tickLine={false} axisLine={false} stroke="#94a3b8" />
          <Tooltip />
          {series.slice(0, 4).map((item, index) => (
            <Line
              key={`${item.key}-${index}`}
              type="monotone"
              dataKey={item.key}
              stroke={item.color || VISUALIZATION_PALETTE[index % VISUALIZATION_PALETTE.length]}
              strokeWidth={2}
              dot={false}
              name={item.label || item.key}
            />
          ))}
        </LineChart>
      </ResponsiveContainer>
    );
  };

  const renderScatter = () => {
    if (!data.length) {
      return <p className="text-xs text-slate-400">No scatter data available.</p>;
    }
    return (
      <ResponsiveContainer width="100%" height={220}>
        <ScatterChart>
          <CartesianGrid strokeDasharray="3 3" stroke="#334155" />
          <XAxis dataKey={xKey} tickLine={false} axisLine={false} stroke="#94a3b8" />
          <YAxis dataKey={yKey} tickLine={false} axisLine={false} stroke="#94a3b8" />
          <Tooltip />
          <Scatter data={data} fill={VISUALIZATION_PALETTE[0]} />
        </ScatterChart>
      </ResponsiveContainer>
    );
  };

  const renderPie = () => {
    if (!data.length) {
      return <p className="text-xs text-slate-400">No pie data available.</p>;
    }
    return (
      <ResponsiveContainer width="100%" height={220}>
        <PieChart>
          <Tooltip />
          <Pie
            data={data}
            dataKey={yKey}
            nameKey={xKey}
            outerRadius={82}
            innerRadius={chartType === 'donut' ? 42 : 0}
          >
            {data.map((_, index) => (
              <Cell key={`pie-${index}`} fill={VISUALIZATION_PALETTE[index % VISUALIZATION_PALETTE.length]} />
            ))}
          </Pie>
        </PieChart>
      </ResponsiveContainer>
    );
  };

  const renderHeatmap = () => {
    const xLabels = Array.isArray(spec.x_labels) ? spec.x_labels : [];
    const yLabels = Array.isArray(spec.y_labels) ? spec.y_labels : [];
    const cells = Array.isArray(spec.cells) ? spec.cells : [];

    if (!xLabels.length || !yLabels.length || !cells.length) {
      return <p className="text-xs text-slate-400">No heatmap data available.</p>;
    }

    const lookup = new Map<string, number>();
    const values: number[] = [];
    cells.forEach((cell) => {
      const x = String(cell.x || '');
      const y = String(cell.y || '');
      const value = asNumber(cell.value, 0);
      lookup.set(`${y}::${x}`, value);
      values.push(value);
    });

    const min = asNumber(spec.min_value, values.length ? Math.min(...values) : 0);
    const max = asNumber(spec.max_value, values.length ? Math.max(...values) : 1);

    return (
      <div className="overflow-x-auto">
        <table className="min-w-full divide-y divide-slate-700 text-xs">
          <thead className="bg-slate-950/60 text-slate-400">
            <tr>
              <th className="px-2 py-2 text-left">Metric</th>
              {xLabels.map((xLabel) => (
                <th key={xLabel} className="px-2 py-2 text-left">
                  {xLabel}
                </th>
              ))}
            </tr>
          </thead>
          <tbody className="divide-y divide-slate-800">
            {yLabels.map((yLabel) => (
              <tr key={yLabel}>
                <td className="whitespace-nowrap px-2 py-2 text-slate-300">{yLabel}</td>
                {xLabels.map((xLabel) => {
                  const value = asNumber(lookup.get(`${yLabel}::${xLabel}`), 0);
                  return (
                    <td
                      key={`${yLabel}-${xLabel}`}
                      className="whitespace-nowrap px-2 py-2 text-slate-100"
                      style={{ backgroundColor: heatmapColor(value, min, max) }}
                    >
                      {value.toFixed(2)}
                    </td>
                  );
                })}
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    );
  };

  return (
    <div className="rounded-xl border border-slate-700 bg-slate-950/70 p-3">
      <p className="text-xs font-semibold uppercase tracking-wide text-slate-300">{title}</p>
      {description && <p className="mt-1 text-xs text-slate-400">{description}</p>}
      <div className="mt-2">
        {chartType === 'bar' && renderTimeSeries('bar')}
        {chartType === 'area' && renderTimeSeries('area')}
        {chartType === 'line' && renderTimeSeries('line')}
        {chartType === 'scatter' && renderScatter()}
        {(chartType === 'pie' || chartType === 'donut') && renderPie()}
        {chartType === 'heatmap' && renderHeatmap()}
        {!['bar', 'area', 'line', 'scatter', 'pie', 'donut', 'heatmap'].includes(chartType) &&
          renderTimeSeries('line')}
      </div>
    </div>
  );
}

export function AssistantPage() {
  const { user } = useAuth();
  const queryClient = useQueryClient();
  const [selectedConversationId, setSelectedConversationId] = useState<string | null>(null);
  const [isNewChatMode, setIsNewChatMode] = useState(false);
  const [draft, setDraft] = useState('');
  const [error, setError] = useState<string | null>(null);
  const [internalKey, setInternalKey] = useState('');
  const [confirmActions, setConfirmActions] = useState(false);
  const [showAdminControls, setShowAdminControls] = useState(false);
  const [pendingPrompt, setPendingPrompt] = useState<string | null>(null);
  const messageEndRef = useRef<HTMLDivElement | null>(null);
  const isPrivilegedUser = ['admin', 'owner'].includes(String(user?.role || '').toLowerCase());

  const capabilitiesQuery = useQuery({
    queryKey: ['assistant', 'capabilities'],
    queryFn: () => request<AssistantCapabilities>('/api/v1/assistant/capabilities'),
  });

  const conversationsQuery = useQuery({
    queryKey: ['assistant', 'conversations'],
    queryFn: () => request<ConversationListResponse>('/api/v1/assistant/conversations?limit=50'),
  });

  const activeConversationId = useMemo(() => {
    if (isNewChatMode) {
      return null;
    }
    if (selectedConversationId) {
      return selectedConversationId;
    }
    const first = conversationsQuery.data?.items?.[0]?.conversation_id;
    return first ?? null;
  }, [conversationsQuery.data?.items, isNewChatMode, selectedConversationId]);

  const messagesQuery = useQuery({
    queryKey: ['assistant', 'messages', activeConversationId],
    enabled: Boolean(activeConversationId),
    queryFn: () =>
      request<ConversationMessagesResponse>(
        `/api/v1/assistant/conversations/${activeConversationId}/messages?limit=100`,
      ),
  });

  const chatMutation = useMutation({
    mutationFn: async (message: string) => {
      const allowAdminActions = isPrivilegedUser && showAdminControls;
      return request<AssistantChatResponse>('/api/v1/assistant/chat', {
        method: 'POST',
        data: {
          message,
          response_style: 'balanced',
          conversation_id: activeConversationId ?? undefined,
          confirm_actions: allowAdminActions && confirmActions,
        },
        headers:
          allowAdminActions && internalKey.trim()
            ? { 'x-internal-api-key': internalKey.trim() }
            : undefined,
      });
    },
    onSuccess: async (response) => {
      setPendingPrompt(null);
      setError(null);
      setIsNewChatMode(false);
      setSelectedConversationId(response.conversation_id);
      await Promise.all([
        queryClient.invalidateQueries({ queryKey: ['assistant', 'conversations'] }),
        queryClient.invalidateQueries({ queryKey: ['assistant', 'messages', response.conversation_id] }),
      ]);
    },
    onError: (mutationError) => {
      setPendingPrompt(null);
      setError(mutationError instanceof Error ? mutationError.message : 'Failed to send message.');
    },
  });

  const messages = useMemo(() => {
    const fromServer = messagesQuery.data?.items ?? [];
    const pending: ConversationMessage[] = [];
    if (pendingPrompt) {
      pending.push({
        id: -1,
        role: 'user',
        content: pendingPrompt,
      });
      pending.push({
        id: -2,
        role: 'assistant',
        content: 'Thinking...',
      });
    }
    return [...fromServer, ...pending];
  }, [messagesQuery.data?.items, pendingPrompt]);

  useEffect(() => {
    messageEndRef.current?.scrollIntoView({ behavior: 'smooth' });
  }, [messages.length]);

  const sendMessage = () => {
    const message = draft.trim();
    if (!message || chatMutation.isPending) {
      return;
    }
    setError(null);
    setPendingPrompt(message);
    setDraft('');
    chatMutation.mutate(message);
  };

  const onComposerKeyDown: React.KeyboardEventHandler<HTMLTextAreaElement> = (event) => {
    if (event.key === 'Enter' && !event.shiftKey) {
      event.preventDefault();
      sendMessage();
    }
  };

  return (
    <div className="grid gap-6 lg:grid-cols-[280px_1fr]">
      <Panel
        title="AI Agent"
        subtitle="Personal assistant memory"
        action={
          <button
            type="button"
            onClick={() => {
              setIsNewChatMode(true);
              setSelectedConversationId(null);
              setPendingPrompt(null);
              setError(null);
            }}
            className="inline-flex items-center gap-1 rounded-lg border border-slate-600 px-2 py-1 text-xs text-slate-200 transition hover:border-teal-500/60 hover:text-teal-300"
          >
            <MessageSquarePlus size={13} />
            New Chat
          </button>
        }
      >
        <div className="space-y-4">
          <div className="rounded-xl border border-slate-700 bg-slate-950/70 p-3 text-xs text-slate-300">
            <p className="font-semibold text-slate-100">Model</p>
            <p className="mt-1">
              {(capabilitiesQuery.data?.llm?.enabled ? 'LLM enabled' : 'Deterministic mode') +
                ` | ${capabilitiesQuery.data?.llm?.provider || 'assistant'} | ${
                  capabilitiesQuery.data?.llm?.model || 'default'
                }`}
            </p>
          </div>

          <div className="max-h-[28rem] space-y-2 overflow-y-auto pr-1">
            {conversationsQuery.isLoading && (
              <p className="text-sm text-slate-400">Loading conversations...</p>
            )}

            {!conversationsQuery.isLoading && !(conversationsQuery.data?.items.length ?? 0) && (
              <p className="text-sm text-slate-400">No chat history yet. Start a new conversation.</p>
            )}

            {(conversationsQuery.data?.items ?? []).map((conversation) => {
              const isActive = activeConversationId === conversation.conversation_id;
              return (
                <button
                  key={conversation.conversation_id}
                  type="button"
                  onClick={() => {
                    setIsNewChatMode(false);
                    setError(null);
                    setPendingPrompt(null);
                    setSelectedConversationId(conversation.conversation_id);
                  }}
                  className={`w-full rounded-xl border p-3 text-left transition ${
                    isActive
                      ? 'border-teal-500/50 bg-teal-500/10'
                      : 'border-slate-700 bg-slate-950/50 hover:border-slate-500'
                  }`}
                >
                  <p className="text-sm font-semibold text-slate-100">
                    {conversationLabel(conversation)}
                  </p>
                  <p className="mt-1 text-xs text-slate-400">
                    {conversation.message_count} msgs | {conversationTime(conversation.last_message_at)}
                  </p>
                </button>
              );
            })}
          </div>
        </div>
      </Panel>

      <Panel title="Client Assistant" subtitle="Ask in natural language and get decision intelligence">
        <div className="flex h-[70vh] min-h-[520px] flex-col">
          <div className="flex-1 space-y-4 overflow-y-auto rounded-2xl border border-slate-700/80 bg-slate-950/50 p-4">
            {messagesQuery.isLoading && activeConversationId && (
              <StateBlock title="Loading chat" description="Fetching conversation history." />
            )}

            {!messages.length && !pendingPrompt && (
              <div className="flex h-full flex-col items-center justify-center text-center">
                <div className="rounded-2xl border border-slate-700 bg-slate-900/60 p-5">
                  <Sparkles className="mx-auto text-teal-300" size={20} />
                  <h3 className="mt-3 text-base font-semibold text-slate-100">Start with any business question</h3>
                  <p className="mt-2 max-w-xl text-sm text-slate-400">
                    Example: Why is portfolio risk elevated this week? Show forecast risk and key decision actions.
                  </p>
                </div>
              </div>
            )}

            {messages.map((message) => {
              const isUser = message.role === 'user';
              const isPendingAssistant = message.id === -2;
              const visualizations = isUser ? [] : extractVisualizations(message.metadata);
              return (
                <div
                  key={`${message.id}-${message.created_at || ''}-${message.content.slice(0, 20)}`}
                  className={`flex ${isUser ? 'justify-end' : 'justify-start'}`}
                >
                  <div
                    className={`max-w-[88%] rounded-2xl border px-4 py-3 ${
                      isUser
                        ? 'border-teal-500/50 bg-teal-500/10 text-teal-50'
                        : 'border-slate-700 bg-slate-900/80 text-slate-100'
                    }`}
                  >
                    <div className="mb-2 flex items-center gap-2 text-xs opacity-80">
                      {isUser ? <User size={12} /> : <Bot size={12} />}
                      <span>{isUser ? 'You' : 'Resilytics Agent'}</span>
                      {isPendingAssistant && chatMutation.isPending && <Loader2 size={12} className="animate-spin" />}
                    </div>
                    <p className="whitespace-pre-wrap text-sm leading-6">{message.content}</p>
                    {!!visualizations.length && (
                      <div className="mt-3 space-y-3">
                        {visualizations.map((spec, index) => (
                          <VisualizationCard
                            key={`${message.id}-viz-${index}-${spec.id || spec.title || spec.chart_type || 'chart'}`}
                            spec={spec}
                          />
                        ))}
                      </div>
                    )}
                  </div>
                </div>
              );
            })}
            <div ref={messageEndRef} />
          </div>

          <div className="mt-4 grid gap-3">
            <div className="flex gap-3">
              <textarea
                value={draft}
                onChange={(event) => setDraft(event.target.value)}
                onKeyDown={onComposerKeyDown}
                placeholder="Message Resilytics Agent..."
                className="h-24 flex-1 resize-none rounded-xl border border-slate-700 bg-slate-900/80 px-3 py-3 text-sm text-slate-100 outline-none transition focus:border-teal-500"
              />
              <button
                type="button"
                onClick={sendMessage}
                disabled={chatMutation.isPending || !draft.trim()}
                className="inline-flex w-28 items-center justify-center gap-2 rounded-xl bg-teal-600 px-4 py-3 text-sm font-semibold text-white transition hover:bg-teal-500 disabled:cursor-not-allowed disabled:opacity-70"
              >
                {chatMutation.isPending ? <Loader2 size={16} className="animate-spin" /> : <SendHorizonal size={16} />}
                Send
              </button>
            </div>

            {isPrivilegedUser && (
              <div className="rounded-xl border border-slate-700 bg-slate-950/60 px-3 py-2">
                <button
                  type="button"
                  onClick={() => setShowAdminControls((prev) => !prev)}
                  className="text-xs font-semibold text-slate-300 hover:text-teal-300"
                >
                  {showAdminControls ? 'Hide' : 'Show'} Advanced Admin Controls
                </button>

                {showAdminControls && (
                  <div className="mt-3 flex flex-wrap items-center gap-3">
                    <label className="inline-flex items-center gap-2 text-xs text-slate-300">
                      <input
                        type="checkbox"
                        checked={confirmActions}
                        onChange={(event) => setConfirmActions(event.target.checked)}
                        className="h-3.5 w-3.5 accent-teal-500"
                      />
                      Confirm write actions
                    </label>
                    <input
                      type="password"
                      value={internalKey}
                      onChange={(event) => setInternalKey(event.target.value)}
                      placeholder="Optional x-internal-api-key for admin actions"
                      className="min-w-[220px] flex-1 rounded-lg border border-slate-700 bg-slate-900 px-3 py-2 text-xs text-slate-200 outline-none focus:border-teal-500"
                    />
                  </div>
                )}
              </div>
            )}
          </div>

          {error && <p className="mt-3 text-sm text-rose-400">{error}</p>}
        </div>
      </Panel>
    </div>
  );
}

