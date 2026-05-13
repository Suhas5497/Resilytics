import { useEffect, useMemo, useRef, useState } from 'react';
import { useNavigate } from 'react-router-dom';
import { Compass, Loader2, SendHorizonal } from 'lucide-react';

import { useIntelligenceContext } from '../../../app/IntelligenceContext';
import { StateBlock } from '../../../components/common/StateBlock';
import { CopilotResponseCard } from '../../../components/decisionos/CopilotResponseCard';
import { ExecutiveSection } from '../../../components/decisionos/ExecutiveSection';
import { InsightPanel } from '../../../components/decisionos/InsightPanel';
import { KpiCard } from '../../../components/decisionos/KpiCard';
import { StrategyRankingTable } from '../../../components/decisionos/StrategyRankingTable';
import { DecisionOSLayout } from '../../../components/layout/DecisionOSLayout';
import { useAssistantGuide } from '../../../features/assistantGuide/AssistantGuideContext';
import { prettifyAssistantText } from '../../../features/decisionos/copilotFormatting';
import type { AskResilyticsResponse, AssistantNavigationAction, ScenarioRunResult, ShockResult } from '../../../features/decisionos/types';
import { titleCase } from '../../../lib/format';
import { isSampleDataState } from './utils';

function hasRoute(action: AssistantNavigationAction): action is AssistantNavigationAction & { path: string } {
  return typeof action.path === 'string' && action.path.trim().length > 0;
}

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

function extractRankingRows(result: ScenarioRunResult | ShockResult | AskResilyticsResponse | null) {
  if (!result) {
    return [];
  }

  if ('ranked_strategies' in result && Array.isArray(result.ranked_strategies)) {
    return result.ranked_strategies.map((row, index) => ({
      rank: row.rank || index + 1,
      name: row.strategy_name || `Strategy ${index + 1}`,
      score: asNumber(row.strategy_score, 0),
      revenueDeltaPct: asNumber(row.expected_revenue_recovery_pct, 0),
      marginDeltaBps: asNumber(row.expected_margin_recovery_bps, 0),
      confidence: asNumber(row.confidence_score, 0) * 100,
      probabilityOfSuccess: asNumber(row.probability_of_success, 0) * 100,
    }));
  }

  if ('options' in result && Array.isArray(result.options)) {
    return result.options.map((row, index) => ({
      rank: row.rank || index + 1,
      name: row.option_name || `Option ${index + 1}`,
      score: asNumber(row.strategy_score, 0),
      revenueDeltaPct: asNumber(row.projected_revenue_delta_pct, 0),
      marginDeltaBps: asNumber(row.projected_margin_delta_bps, 0),
      downsideProbability: asNumber(row.risk_delta?.downside_probability, 0) * 100,
      confidence: asNumber(row.confidence, 0) * 100,
    }));
  }

  return [];
}

function renderResponse(
  copilotDecision: AskResilyticsResponse | null,
  latestDecision: AskResilyticsResponse | ScenarioRunResult | ShockResult | null,
  latestDecisionLabel: string,
  onFollowUp: (q: string) => void,
) {
  // New format: backend returned clean 4-field response
  if (copilotDecision?.message || copilotDecision?.data_table) {
    return <CopilotResponseCard response={copilotDecision} onFollowUp={onFollowUp} />;
  }

  // Old format fallback: map legacy fields to CopilotResponseCard shape
  if (copilotDecision || latestDecision) {
    const fallbackResponse = {
      ...(copilotDecision || {}),
      message:
        copilotDecision?.key_finding ||
        (typeof latestDecision?.problem === 'string' ? latestDecision.problem : null) ||
        'Analysis complete.',
      data_table: null as null,
      action:
        typeof latestDecision?.recommended_decision === 'string'
          ? latestDecision.recommended_decision
          : latestDecisionLabel,
      follow_up: Array.isArray(copilotDecision?.follow_up_questions) && copilotDecision.follow_up_questions.length
        ? copilotDecision.follow_up_questions[0]
        : null,
    };
    return <CopilotResponseCard response={fallbackResponse} onFollowUp={onFollowUp} />;
  }

  return (
    <InsightPanel
      problem="No assistant output yet."
      cause="Ask Resilytics will explain the current state and next best action."
    />
  );
}

export function AskResilyticsPage() {
  const navigate = useNavigate();
  const messageEndRef = useRef<HTMLDivElement | null>(null);
  const [draft, setDraft] = useState('');
  const {
    setMetadata,
    setActiveScenario,
  } = useIntelligenceContext();
  const {
    messages,
    latestDecision,
    assistantError,
    clearConversation,
    sendQuestion,
    isRunning,
    workspaceStatus,
    assistantMode,
    starterPrompts,
    navigationActions,
    greetingTitle,
    greetingDescription,
    pendingLabel,
    activeJobId,
  } = useAssistantGuide();
  const provenance = latestDecision?.provenance || null;
  const copilotDecision = latestDecision as AskResilyticsResponse | null;
  const routedNavigationActions = useMemo(
    () => navigationActions.filter(hasRoute),
    [navigationActions],
  );

  useEffect(() => {
    setMetadata({
      modelVersion: String(provenance?.model_version || 'ASK_RESILYTICS_v2'),
      lastRecalculated: provenance?.last_calculated_at
        ? new Date(provenance.last_calculated_at).toLocaleString()
        : 'Awaiting refresh',
      dataCoverageWindow:
        provenance?.data_coverage_days && provenance?.data_window_start && provenance?.data_window_end
          ? `${provenance.data_coverage_days} days | ${provenance.data_window_start} to ${provenance.data_window_end}`
          : workspaceStatus?.has_data
            ? 'Tenant-aware assistant workspace'
            : 'Guided onboarding workspace',
    });
    setActiveScenario('Ask Resilytics');
  }, [provenance, setActiveScenario, setMetadata, workspaceStatus?.has_data]);

  useEffect(() => {
    messageEndRef.current?.scrollIntoView({ behavior: 'smooth', block: 'end' });
  }, [messages, isRunning]);

  const rankingRows = useMemo(() => extractRankingRows(latestDecision), [latestDecision]);
  const hasConversationStarted = messages.length > 0 || Boolean(latestDecision);
  const suggestedPrompts = (() => {
    const followUps =
      Array.isArray(copilotDecision?.follow_up_questions) && copilotDecision.follow_up_questions.length
        ? copilotDecision.follow_up_questions
            .map((question) => String(question || '').trim())
            .filter(Boolean)
            .slice(0, 4)
            .map((question) => ({ label: question, prompt: question }))
        : [];
    if (followUps.length) {
      return followUps;
    }
    return starterPrompts.slice(0, 4);
  })();
  const railMessages = useMemo(() => messages.slice(-6), [messages]);
  const statusFromDecision = useMemo(() => {
    if (!latestDecision) {
      return 'idle';
    }
    if ('job_status' in latestDecision && latestDecision.job_status) {
      return latestDecision.job_status;
    }
    if ('status' in latestDecision && latestDecision.status) {
      return latestDecision.status;
    }
    return 'idle';
  }, [latestDecision]);
  const latestStatus = useMemo(() => {
    if (activeJobId && isRunning) {
      return 'running';
    }
    return String(statusFromDecision || 'idle');
  }, [activeJobId, isRunning, statusFromDecision]);
  const latestDecisionLabel = useMemo(() => {
    if (typeof latestDecision?.recommended_decision === 'string') {
      return prettifyAssistantText(latestDecision.recommended_decision);
    }
    if (latestDecision?.data_state === 'no_data') {
      return 'Complete onboarding';
    }
    if (latestDecision?.data_state === 'insufficient_data') {
      return 'Expand data coverage';
    }
    return 'Awaiting answer';
  }, [latestDecision]);
  const decisionPriority = useMemo(() => {
    const rawPriority = String(copilotDecision?.decision_priority || '').trim();
    if (!rawPriority) {
      return assistantMode === 'onboarding' ? 'Guided' : titleCase(latestStatus);
    }

    const normalizedPriority = prettifyAssistantText(rawPriority);
    return normalizedPriority.split(/\s(?:[\u2013\u2014-])\s/, 1)[0].trim() || normalizedPriority;
  }, [assistantMode, copilotDecision?.decision_priority, latestStatus]);
  const confidenceValue = useMemo(() => {
    const rawConfidence =
      copilotDecision?.confidence?.label ||
      (typeof copilotDecision?.confidence_level === 'string' ? copilotDecision.confidence_level : '');
    return rawConfidence ? titleCase(rawConfidence) : 'Guided';
  }, [copilotDecision?.confidence?.label, copilotDecision?.confidence_level]);
  const llmCircuitState = (() => {
    const circuit = copilotDecision?.llm?.circuit;
    if (!circuit || typeof circuit !== 'object') {
      return '';
    }
    return String((circuit as { state?: string }).state || '').trim().toLowerCase();
  })();
  const llmErrorText = (() => {
    const circuit = copilotDecision?.llm?.circuit;
    const lastError =
      circuit && typeof circuit === 'object' ? String((circuit as { last_error?: string }).last_error || '') : '';
    return String(lastError || copilotDecision?.llm?.error || '').trim().toLowerCase();
  })();
  const aiLayerValue = copilotDecision?.llm?.used
    ? [copilotDecision.llm.provider ? titleCase(String(copilotDecision.llm.provider)) : null, copilotDecision.llm.model || null]
        .filter(Boolean)
        .join(' ')
    : 'Deterministic only';
  const aiLayerNote = copilotDecision?.llm?.used
    ? 'Gemini interpreted or narrated this answer while the business truth still came from deterministic tools.'
    : llmErrorText.includes('insufficient_quota') || llmErrorText.includes('billing_hard_limit_reached') || llmErrorText.includes('quota') || llmErrorText.includes('RESOURCE_EXHAUSTED')
      ? 'Gemini API quota is exhausted, so this answer stayed fully deterministic. Update billing or replace the API key to restore hybrid copilot responses.'
    : llmErrorText.includes('incorrect api key') || llmErrorText.includes('invalid_api_key') || llmErrorText.includes('authentication') || llmErrorText.includes('401') || llmErrorText.includes('UNAUTHENTICATED') || llmErrorText.includes('API key not valid')
      ? 'Gemini authentication failed, so this answer stayed fully deterministic. Update GEMINI_API_KEY in the backend environment to restore hybrid copilot responses.'
    : llmCircuitState === 'open'
      ? 'Gemini fallback is temporarily unavailable, so this answer stayed fully deterministic.'
      : 'This answer stayed inside the deterministic Resilytics copilot path.';

  const submit = () => {
    const question = draft.trim();
    if (!question || isRunning) {
      return;
    }
    sendQuestion(question);
    setDraft('');
  };

  return (
    <DecisionOSLayout
      title="Ask Resilytics"
      subtitle="Use Ask Resilytics as the decision copilot that investigates the current workspace, explains what matters, and routes you into the next action."
      executiveQuestion="What decision should we make now?"
      keyVerdict={
        prettifyAssistantText(
          copilotDecision?.message ||
            copilotDecision?.key_finding ||
            latestDecision?.problem ||
            (assistantMode === 'onboarding'
              ? 'The tenant is still in onboarding, so the assistant is guiding setup instead of generating company-specific intelligence.'
              : 'Ask a strategic question to generate a decision narrative.'),
        )
      }
      whyItMatters={
        prettifyAssistantText(
          latestDecision?.cause ||
            workspaceStatus?.data_state_reason ||
            'The assistant should connect the current situation to the next best strategic action, not behave like a generic chat panel.',
        )
      }
      recommendedAction={
        (typeof latestDecision?.recommended_decision === 'string'
          ? prettifyAssistantText(latestDecision.recommended_decision)
          : null) ||
        latestDecisionLabel
      }
      provenance={provenance}
      showSampleMode={Boolean(workspaceStatus?.data_state === 'sample_data' || isSampleDataState(latestDecision))}
      sampleModeModule="ask-resilytics"
      workflowActions={
        routedNavigationActions.map((action, index) => ({
          ...action,
          tone: index === 0 ? 'primary' : 'secondary',
        }))
      }
    >
      <section className="grid gap-6 xl:grid-cols-[minmax(0,1.18fr)_minmax(340px,420px)] xl:items-start">
        <div className="space-y-6">
          {hasConversationStarted ? (
            <>
              {renderResponse(copilotDecision, latestDecision, latestDecisionLabel, sendQuestion)}
            </>
          ) : (
            <>
              <ExecutiveSection
                title="Start With A Sharp Business Question"
                subtitle="Ask for diagnosis, strategy, forecast trust, or downside scenarios. The left side will fill with a structured executive brief as soon as you ask."
              >
                <div className="space-y-4">
                  <StateBlock
                    title="No decision brief yet"
                    description="The space is intentionally reserved for the generated executive answer. Use one of the starter prompts or type a strategic question to populate the brief, impact analysis, and evidence panels."
                  />
                  <div className="grid gap-4 md:grid-cols-3">
                    <KpiCard
                      label="Ask About Risk"
                      value="Diagnosis"
                      note="Example: What is hurting revenue resilience most right now?"
                      compact
                    />
                    <KpiCard
                      label="Ask About Strategy"
                      value="Decision"
                      note="Example: What is the single most important decision leadership should take right now?"
                      compact
                    />
                    <KpiCard
                      label="Ask About Scenarios"
                      value="Simulation"
                      note="Example: What happens if customer churn rises 10%?"
                      compact
                    />
                  </div>
                </div>
              </ExecutiveSection>

              <ExecutiveSection
                title="Best First Questions"
                subtitle="Use one of these to generate a strong first brief instead of starting with a vague prompt."
                density="compact"
              >
                <div className="flex flex-wrap gap-2">
                  {starterPrompts.map((prompt) => (
                    <button
                      key={prompt.label}
                      type="button"
                      onClick={() => sendQuestion(prompt.prompt)}
                      className="rounded-full border border-slate-700 bg-slate-950/70 px-3 py-2 text-left text-sm text-slate-200 transition hover:border-teal-500/60 hover:text-white"
                    >
                      {prompt.label}
                    </button>
                  ))}
                </div>
              </ExecutiveSection>
            </>
          )}
        </div>

        <div className="order-first space-y-6 xl:order-none xl:sticky xl:top-24">
          <ExecutiveSection
            title="Ask The Copilot"
            subtitle="Frame the question, review the next route, and send the next executive prompt."
          >
            <div className="space-y-4">
              <div className="grid gap-3 sm:grid-cols-2">
                <div className="rounded-2xl border border-slate-800 bg-slate-950/60 p-4">
                  <p className="text-xs uppercase tracking-[0.14em] text-slate-500">What is happening</p>
                  <p className="mt-2 text-sm font-semibold text-slate-100">{decisionPriority}</p>
                  <p className="mt-2 text-sm leading-6 text-slate-400">
                    {prettifyAssistantText(
                      copilotDecision?.confidence_interpretation || `Latest execution status: ${titleCase(latestStatus)}`,
                    )}
                  </p>
                </div>
                <div className="rounded-2xl border border-slate-800 bg-slate-950/60 p-4">
                  <p className="text-xs uppercase tracking-[0.14em] text-slate-500">What to do next</p>
                  <p className="mt-2 text-sm font-semibold text-slate-100">
                    {navigationActions[0]?.label || 'Ask a question'}
                  </p>
                  <p className="mt-2 text-sm leading-6 text-slate-400">
                    {prettifyAssistantText(
                      navigationActions[0]?.reason || 'The assistant will recommend the next module to open.',
                    )}
                  </p>
                </div>
              </div>

              <div className="flex flex-wrap gap-2">
                {routedNavigationActions.map((action) => (
                  <button
                    key={`${action.path}-${action.label}`}
                    type="button"
                    onClick={() => navigate(action.path)}
                    className="inline-flex items-center gap-2 rounded-full border border-teal-500/35 bg-teal-500/10 px-3 py-2 text-xs font-semibold text-teal-100 transition hover:bg-teal-500/20"
                  >
                    <Compass size={12} />
                    {action.label}
                  </button>
                ))}
                {messages.length ? (
                  <button
                    type="button"
                    onClick={clearConversation}
                    className="rounded-full border border-slate-700 px-3 py-2 text-xs font-semibold text-slate-300 transition hover:border-slate-500 hover:text-white"
                  >
                    Clear conversation
                  </button>
                ) : null}
              </div>

              {!messages.length ? (
                <div className="space-y-4 rounded-2xl border border-slate-800 bg-slate-950/60 p-4">
                  <StateBlock title={greetingTitle} description={greetingDescription} />
                  <div className="flex flex-wrap gap-2">
                    {starterPrompts.map((prompt) => (
                      <button
                        key={prompt.label}
                        type="button"
                        onClick={() => sendQuestion(prompt.prompt)}
                        className="rounded-full border border-slate-700 bg-slate-950/65 px-3 py-2 text-left text-sm text-slate-200 transition hover:border-teal-500/60 hover:text-white"
                      >
                        {prompt.label}
                      </button>
                    ))}
                  </div>
                </div>
              ) : null}

              <div className="rounded-2xl border border-slate-800 bg-slate-950/60 p-4">
                <p className="text-xs uppercase tracking-[0.14em] text-slate-500">Ask a strategic question</p>
                <div className="mt-3 flex items-center gap-3">
                  <textarea
                    value={draft}
                    onChange={(event) => setDraft(event.target.value)}
                    placeholder="Ask a strategic question"
                    className="h-24 flex-1 resize-none rounded-2xl border border-slate-700 bg-slate-900/70 px-4 py-3 text-sm text-slate-100 outline-none transition focus:border-teal-500"
                    onKeyDown={(event) => {
                      if (event.key === 'Enter' && !event.shiftKey) {
                        event.preventDefault();
                        submit();
                      }
                    }}
                  />
                  <button
                    type="button"
                    onClick={submit}
                    disabled={isRunning || !draft.trim()}
                    className="inline-flex h-12 w-12 items-center justify-center rounded-2xl bg-teal-700 text-white transition hover:bg-teal-600 disabled:cursor-not-allowed disabled:opacity-60"
                    aria-label="Send question"
                  >
                    {isRunning ? <Loader2 size={16} className="animate-spin" /> : <SendHorizonal size={16} />}
                  </button>
                </div>
                <p className="mt-3 text-xs text-slate-500">
                  AI layer: {prettifyAssistantText(aiLayerValue)}. {prettifyAssistantText(aiLayerNote)}
                </p>
                {assistantError ? <p className="mt-3 text-sm text-rose-400">{assistantError}</p> : null}
              </div>
            </div>
          </ExecutiveSection>

          <section className="grid gap-4 sm:grid-cols-2">
            <KpiCard
              label="Assistant Mode"
              value={titleCase(assistantMode)}
              note={workspaceStatus?.data_state_reason || 'Interaction mode chosen from tenant data state.'}
              compact
            />
            <KpiCard
              label="Confidence View"
              value={confidenceValue}
              note={prettifyAssistantText(
                copilotDecision?.confidence_interpretation || `Latest execution status: ${titleCase(latestStatus)}`,
              )}
              compact
            />
            <KpiCard
              label="Primary Next Step"
              value={navigationActions[0]?.label || 'Ask a question'}
              note={prettifyAssistantText(
                navigationActions[0]?.reason || 'The assistant will recommend the next module to open.',
              )}
              compact
            />
            <KpiCard
              label="AI Layer"
              value={aiLayerValue}
              note={prettifyAssistantText(aiLayerNote)}
              compact
            />
          </section>

          <ExecutiveSection
            title="Suggested Follow-Ups"
            subtitle="Keep the conversation moving with the next sharp question."
            density="compact"
          >
            <div className="flex flex-wrap gap-2">
              {suggestedPrompts.map((prompt) => (
                <button
                  key={prompt.label}
                  type="button"
                  onClick={() => sendQuestion(prompt.prompt)}
                  className="rounded-full border border-slate-700 bg-slate-950/70 px-3 py-2 text-left text-sm text-slate-200 transition hover:border-teal-500/60 hover:text-white"
                >
                  {prompt.label}
                </button>
              ))}
            </div>
          </ExecutiveSection>

          <ExecutiveSection
            title="Conversation Trail"
            subtitle="Recent prompts and answers stay visible while you work through the brief."
            density="compact"
          >
            <div className="max-h-[360px] min-h-[240px] space-y-3 overflow-y-auto overflow-x-hidden rounded-2xl border border-slate-800 bg-slate-950/60 p-4">
              {!railMessages.length ? (
                <p className="text-sm text-slate-400">
                  No conversation trail yet. Use a starter prompt or type a strategic question above.
                </p>
              ) : (
                railMessages.map((message) => (
                  <article
                    key={message.id}
                    className={`max-w-[92%] rounded-2xl border px-4 py-3 text-sm leading-6 ${
                      message.role === 'user'
                        ? 'ml-auto w-[88%] max-w-full border-teal-500/35 bg-teal-500/10 text-teal-50'
                        : 'w-full max-w-full border-slate-800 bg-slate-950/70 text-slate-200'
                    }`}
                  >
                    <p className="whitespace-pre-wrap break-words [overflow-wrap:anywhere]">{message.content}</p>
                  </article>
                ))
              )}

              {isRunning ? (
                <article className="w-full max-w-full rounded-2xl border border-slate-800 bg-slate-950/70 px-4 py-3 text-sm text-slate-300">
                  <p className="flex items-center gap-2">
                    <Loader2 size={14} className="animate-spin text-teal-300" />
                    {pendingLabel}
                  </p>
                </article>
              ) : null}

              <div ref={messageEndRef} />
            </div>
          </ExecutiveSection>
        </div>
      </section>

      {hasConversationStarted || rankingRows.length ? (
        <ExecutiveSection
          title="Supporting Evidence: Returned Strategy Ranking"
          subtitle="Any ranked strategies emitted by the latest answer or queued simulation"
        >
          <StrategyRankingTable rows={rankingRows} emptyMessage="No ranked strategies have been returned yet." />
        </ExecutiveSection>
      ) : null}

      {latestDecision?.data_state === 'no_data' || latestDecision?.data_state === 'insufficient_data' ? (
        <StateBlock
          title={latestDecision.data_state === 'no_data' ? 'No company data yet' : 'More data is required'}
          description={latestDecision.data_state_reason || workspaceStatus?.data_state_reason || 'Assistant guidance is waiting for tenant data.'}
        />
      ) : null}
    </DecisionOSLayout>
  );
}
