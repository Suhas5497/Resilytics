/* eslint-disable react-refresh/only-export-components */
import {
  createContext,
  useCallback,
  useContext,
  useEffect,
  useMemo,
  useRef,
  useState,
  type ReactNode,
} from 'react';

import { useAskResilytics, useAsyncJobResult } from '../decisionos/hooks';
import type {
  AskResilyticsResponse,
  AssistantInteractionMode,
  AssistantNavigationAction,
  ScenarioRunResult,
  ShockResult,
} from '../decisionos/types';
import { mergeAssistantDecision, type AssistantDecisionPayload } from '../decisionos/copilotDecisionAdapter';
import type { WorkspaceStatus } from '../onboarding/hooks';
import { useWorkspaceStatus } from '../onboarding/hooks';
import { isApiError } from '../../lib/api';
import { buildAssistantMessage } from './format';

export interface AssistantMessage {
  id: string;
  role: 'user' | 'assistant';
  content: string;
  jobId?: string | null;
  state?: 'queued' | 'completed' | 'failed' | 'final';
}

export interface AssistantStarterPrompt {
  label: string;
  prompt: string;
}

interface AssistantSessionProgress {
  simulationRequested: boolean;
  scenarioCreated: boolean;
}

interface AssistantGuideContextValue {
  isOpen: boolean;
  setIsOpen: (value: boolean) => void;
  messages: AssistantMessage[];
  latestDecision: AssistantDecisionPayload | null;
  assistantError: string | null;
  clearConversation: () => void;
  sendQuestion: (question: string) => void;
  isRunning: boolean;
  activeJobId: string | null;
  workspaceStatus: WorkspaceStatus | null;
  assistantMode: AssistantInteractionMode;
  starterPrompts: AssistantStarterPrompt[];
  navigationActions: AssistantNavigationAction[];
  greetingTitle: string;
  greetingDescription: string;
  pendingLabel: string;
}

const AssistantGuideContext = createContext<AssistantGuideContextValue | null>(null);

const SESSION_PROGRESS_KEY = 'resilytics_assistant_progress_v1';

function createMessage(
  role: AssistantMessage['role'],
  content: string,
  options?: Pick<AssistantMessage, 'jobId' | 'state'>,
): AssistantMessage {
  return {
    id: `${role}-${Date.now()}-${Math.random().toString(16).slice(2)}`,
    role,
    content,
    jobId: options?.jobId || null,
    state: options?.state,
  };
}

function upsertAssistantJobMessage(previous: AssistantMessage[], nextMessage: AssistantMessage): AssistantMessage[] {
  if (nextMessage.role !== 'assistant' || !nextMessage.jobId) {
    return [...previous, nextMessage];
  }

  let replaced = false;
  const updated = previous.map((message) => {
    if (message.role !== 'assistant' || message.jobId !== nextMessage.jobId) {
      return message;
    }
    replaced = true;
    return {
      ...message,
      content: nextMessage.content,
      state: nextMessage.state,
    };
  });

  return replaced ? updated : [...previous, nextMessage];
}

function compactHistoryContent(role: AssistantMessage['role'], content: string): string {
  const normalized = String(content || '').replace(/\s+/g, ' ').trim();
  const limit = role === 'assistant' ? 1400 : 900;
  if (normalized.length <= limit) {
    return normalized;
  }
  return `${normalized.slice(0, limit - 3).trimEnd()}...`;
}

function buildActiveDecisionAssumptions(decision: AssistantDecisionPayload | null): Record<string, unknown> {
  if (!decision) {
    return {};
  }
  const source = decision as AssistantDecisionPayload & Record<string, unknown>;
  const existingAssumptions = (source.assumptions || {}) as Record<string, unknown>;
  const existingSnapshot =
    existingAssumptions.active_result_snapshot && typeof existingAssumptions.active_result_snapshot === 'object'
      ? (existingAssumptions.active_result_snapshot as Record<string, unknown>)
      : null;
  const mainDrivers = Array.isArray(source.main_drivers) ? (source.main_drivers as string[]).filter(Boolean) : [];
  const mergedSnapshot = {
    ...(existingSnapshot || {}),
    intent_name:
      ((source.intent as { name?: string } | undefined)?.name || existingAssumptions.active_intent || existingSnapshot?.intent_name || null),
    key_finding: source.key_finding || existingSnapshot?.key_finding || null,
    main_drivers: mainDrivers.length > 0 ? mainDrivers : existingSnapshot?.main_drivers || [],
    potential_impact: source.potential_impact || existingSnapshot?.potential_impact || null,
    strategic_insight: source.strategic_insight || existingSnapshot?.strategic_insight || null,
    decision_priority: source.decision_priority || existingSnapshot?.decision_priority || null,
    confidence_level: source.confidence_level || existingSnapshot?.confidence_level || null,
    confidence_interpretation: source.confidence_interpretation || existingSnapshot?.confidence_interpretation || null,
    recommended_next_step: source.recommended_next_step || existingSnapshot?.recommended_next_step || null,
    cause: source.cause || existingSnapshot?.cause || null,
    recommended_decision:
      (typeof source.recommended_decision === 'string' && source.recommended_decision.trim()
        ? source.recommended_decision
        : existingSnapshot?.recommended_decision) || null,
    expected_outcome: source.expected_outcome || existingSnapshot?.expected_outcome || null,
    supporting_metrics: source.supporting_metrics || existingSnapshot?.supporting_metrics || null,
    impact: source.impact || existingSnapshot?.impact || null,
    data_coverage: source.data_coverage || existingSnapshot?.data_coverage || null,
    question: source.question || existingSnapshot?.question || null,
  } as Record<string, unknown>;
  const snapshotMainDrivers =
    Array.isArray(mergedSnapshot.main_drivers) ? (mergedSnapshot.main_drivers as string[]).filter(Boolean) : mainDrivers;
  return {
    active_intent:
      typeof mergedSnapshot.intent_name === 'string' && mergedSnapshot.intent_name.trim() ? mergedSnapshot.intent_name.trim() : null,
    active_recommendation:
      typeof mergedSnapshot.recommended_decision === 'string' && mergedSnapshot.recommended_decision.trim()
        ? mergedSnapshot.recommended_decision.trim()
        : null,
    active_driver: snapshotMainDrivers.length > 0 ? snapshotMainDrivers[0] : null,
    active_result_snapshot: mergedSnapshot,
  };
}

function shouldPromoteActiveDecision(
  current: AssistantDecisionPayload | null,
  candidate: AssistantDecisionPayload | null,
): boolean {
  if (!candidate) {
    return false;
  }

  const candidateRecord = candidate as Record<string, unknown>;
  const candidateAssumptions = (candidateRecord.assumptions || {}) as Record<string, unknown>;
  const followUpMode =
    typeof candidateAssumptions.follow_up_mode === 'string' && candidateAssumptions.follow_up_mode.trim()
      ? candidateAssumptions.follow_up_mode.trim()
      : '';

  if (!current) {
    return true;
  }

  if (followUpMode === 'artifact_creation' || followUpMode === 'next_step_recommendation') {
    return false;
  }

  const candidateExpected = candidateRecord.expected_outcome;
  const currentExpected = (current as Record<string, unknown>).expected_outcome;
  const candidateHasStructuredOutcome =
    typeof candidateExpected === 'object' && candidateExpected !== null && Object.keys(candidateExpected as Record<string, unknown>).length > 0;
  const currentHasStructuredOutcome =
    typeof currentExpected === 'object' && currentExpected !== null && Object.keys(currentExpected as Record<string, unknown>).length > 0;

  if (candidateHasStructuredOutcome && !currentHasStructuredOutcome) {
    return true;
  }

  const candidateDrivers = Array.isArray(candidateRecord.main_drivers) ? candidateRecord.main_drivers.length : 0;
  const currentDrivers = Array.isArray((current as Record<string, unknown>).main_drivers)
    ? ((current as Record<string, unknown>).main_drivers as unknown[]).length
    : 0;

  return candidateDrivers >= currentDrivers;
}

function loadSessionProgress(): AssistantSessionProgress {
  if (typeof window === 'undefined') {
    return { simulationRequested: false, scenarioCreated: false };
  }

  try {
    const raw = window.sessionStorage.getItem(SESSION_PROGRESS_KEY);
    if (!raw) {
      return { simulationRequested: false, scenarioCreated: false };
    }
    const parsed = JSON.parse(raw) as Partial<AssistantSessionProgress>;
    return {
      simulationRequested: Boolean(parsed.simulationRequested),
      scenarioCreated: Boolean(parsed.scenarioCreated),
    };
  } catch {
    return { simulationRequested: false, scenarioCreated: false };
  }
}

function saveSessionProgress(progress: AssistantSessionProgress) {
  if (typeof window === 'undefined') {
    return;
  }
  window.sessionStorage.setItem(SESSION_PROGRESS_KEY, JSON.stringify(progress));
}

function hasDecisionJobReference(payload: AssistantDecisionPayload | null): boolean {
  if (!payload) {
    return false;
  }
  return Boolean(
    ('job_id' in payload && payload.job_id) ||
      ('shock_run_id' in payload && payload.shock_run_id) ||
      ('scenario_run_id' in payload && payload.scenario_run_id),
  );
}

function deriveMode(
  workspaceStatus: WorkspaceStatus | null,
  progress: AssistantSessionProgress,
  latestDecision: AssistantDecisionPayload | null,
): AssistantInteractionMode {
  const dataState = String(workspaceStatus?.data_state || '').toLowerCase();
  if (dataState === 'no_data' || !workspaceStatus?.has_data) {
    return 'onboarding';
  }
  if (dataState === 'insufficient_data' || dataState === 'sample_data') {
    return 'exploration';
  }
  if (
    progress.simulationRequested ||
    progress.scenarioCreated ||
    hasDecisionJobReference(latestDecision)
  ) {
    return 'decision';
  }
  return 'analysis';
}

function starterPromptsForMode(mode: AssistantInteractionMode): AssistantStarterPrompt[] {
  switch (mode) {
    case 'onboarding':
      return [
        { label: 'Upload data', prompt: 'How do I upload a sales dataset?' },
        { label: 'Use sample data', prompt: 'How can I explore a sample strategic scenario?' },
        { label: 'What gets analyzed?', prompt: 'How does Resilytics evaluate business health?' },
      ];
    case 'exploration':
      return [
        { label: 'Data requirements', prompt: 'What data is still missing for full intelligence?' },
        { label: 'Sample workflow', prompt: 'What is the biggest risk to revenue next quarter in this sample business?' },
        { label: 'Next step', prompt: 'What should I do next to unlock live company intelligence?' },
      ];
    case 'decision':
      return [
        { label: 'Revenue downturn', prompt: 'What happens if customer churn rises 10%?' },
        { label: 'Operational risk', prompt: 'Which drivers are increasing our operational risk?' },
        { label: 'Best strategy', prompt: 'What strategic decision would improve our growth outlook?' },
      ];
    case 'analysis':
    default:
      return [
        { label: 'Revenue risk', prompt: 'What is the biggest risk to our revenue next quarter?' },
        { label: 'Risk change', prompt: 'Which drivers are increasing our operational risk?' },
        { label: 'Strategic action', prompt: 'What strategic decision would improve our growth outlook?' },
      ];
  }
}

function greetingForMode(mode: AssistantInteractionMode, workspaceStatus: WorkspaceStatus | null) {
  if (mode === 'onboarding') {
    return {
      title: 'Start with your decision copilot',
      description:
        workspaceStatus?.data_state_reason ||
        'Upload or connect data first. Ask Resilytics will guide the first-run workflow without inventing company intelligence.',
    };
  }
  if (mode === 'exploration') {
    return {
      title: workspaceStatus?.data_state === 'sample_data' ? 'Explore the sample business' : 'Explore the workflow',
      description:
        workspaceStatus?.data_state === 'sample_data'
          ? 'You are viewing a sample business so you can understand what Resilytics analyzes. Replace the sample with company data to generate live intelligence.'
          : workspaceStatus?.data_state_reason ||
            'You can explore the product flow, but decision intelligence remains limited until the tenant has enough reliable data.',
    };
  }
  if (mode === 'decision') {
    return {
      title: 'Drive the next decision',
      description: 'Use Ask Resilytics to queue simulations, compare strategies, and move directly into the right module.',
    };
  }
  return {
    title: 'Ask your decision copilot',
    description: 'Ask about business health, structural risks, downside shocks, or the next strategic action.',
  };
}

function fallbackNavigationActions(
  mode: AssistantInteractionMode,
  workspaceStatus: WorkspaceStatus | null,
): AssistantNavigationAction[] {
  if (mode === 'onboarding') {
    return [
      {
        label: 'Open onboarding',
        path: workspaceStatus?.onboarding_destination || '/dashboard/onboarding',
        reason: 'Upload or connect company data first.',
      },
    ];
  }
  if (mode === 'exploration') {
    return [
      {
        label: 'Open onboarding',
        path: workspaceStatus?.onboarding_destination || '/dashboard/onboarding',
        reason: 'Continue setup or replace sample data.',
      },
      {
        label: 'Open Ask Resilytics',
        path: '/dashboard/ask-resilytics',
        reason: 'Stay in the guided assistant workspace.',
      },
    ];
  }
  if (mode === 'decision') {
    return [
      {
        label: 'Open Shock Simulator',
        path: '/dashboard/shock-simulator',
        reason: 'Review the current downside simulation.',
      },
      {
        label: 'Open Decision Scenarios',
        path: '/dashboard/decision-scenarios',
        reason: 'Compare the ranked mitigation options.',
      },
    ];
  }
  return [
    {
      label: 'Open Business Health',
      path: workspaceStatus?.decision_os_destination || '/dashboard/business-health',
      reason: 'Review the executive summary first.',
    },
    {
      label: 'Open Risk Drivers',
      path: '/dashboard/risk-drivers',
      reason: 'Inspect the structural drivers behind the scores.',
    },
  ];
}

export function AssistantGuideProvider({ children }: { children: ReactNode }) {
  const workspaceStatusQuery = useWorkspaceStatus();
  const askMutation = useAskResilytics();
  const [isOpen, setIsOpen] = useState(true);
  const [messages, setMessages] = useState<AssistantMessage[]>([]);
  const [assistantError, setAssistantError] = useState<string | null>(null);
  const [activeJobId, setActiveJobId] = useState<string | null>(null);
  const [queuedResponse, setQueuedResponse] = useState<AskResilyticsResponse | null>(null);
  const [activeDecisionContext, setActiveDecisionContext] = useState<AssistantDecisionPayload | null>(null);
  const [conversationId, setConversationId] = useState<string | null>(null);
  const [progress, setProgress] = useState<AssistantSessionProgress>(() => loadSessionProgress());
  const completedJobRef = useRef<string | null>(null);

  const workspaceStatus = workspaceStatusQuery.data || null;
  const jobResultQuery = useAsyncJobResult<ScenarioRunResult | ShockResult>(activeJobId, Boolean(activeJobId));
  const activeJobStatus = String(jobResultQuery.data?.status || '').toLowerCase();
  const isActiveJobPending = Boolean(activeJobId && !['completed', 'failed'].includes(activeJobStatus));
  const completedDecision = activeJobStatus === 'completed' ? jobResultQuery.data?.result || null : null;
  const latestDecision = mergeAssistantDecision(queuedResponse, completedDecision, activeJobId);

  useEffect(() => {
    if (!activeJobId || !jobResultQuery.data) {
      return;
    }

    const status = String(jobResultQuery.data.status || '').toLowerCase();
    const result = jobResultQuery.data.result;
    if (status === 'completed' && result && completedJobRef.current !== activeJobId) {
      completedJobRef.current = activeJobId;
      const mergedDecision = mergeAssistantDecision(queuedResponse, result, activeJobId);
      const timeoutId = window.setTimeout(() => {
        if (mergedDecision) {
          setActiveDecisionContext((current) => (shouldPromoteActiveDecision(current, mergedDecision) ? mergedDecision : current));
        }
        setMessages((previous) =>
          upsertAssistantJobMessage(
            previous,
            createMessage(
              'assistant',
              buildAssistantMessage((mergedDecision || result) as AskResilyticsResponse | ScenarioRunResult | ShockResult),
              { jobId: activeJobId, state: 'completed' },
            ),
          ),
        );
        setAssistantError(null);
        setProgress((current) => {
          const next = { ...current, simulationRequested: true, scenarioCreated: true };
          saveSessionProgress(next);
          return next;
        });
      }, 0);
      return () => window.clearTimeout(timeoutId);
    }

    if (status === 'failed' && completedJobRef.current !== activeJobId) {
      completedJobRef.current = activeJobId;
      const message = jobResultQuery.data.error_message || 'The queued simulation failed.';
      const timeoutId = window.setTimeout(() => {
        setAssistantError(message);
        setMessages((previous) =>
          upsertAssistantJobMessage(previous, createMessage('assistant', `Error\n${message}`, { jobId: activeJobId, state: 'failed' })),
        );
      }, 0);
      return () => window.clearTimeout(timeoutId);
    }
  }, [activeJobId, jobResultQuery.data, queuedResponse]);

  const assistantMode = useMemo(
    () => deriveMode(workspaceStatus, progress, latestDecision),
    [latestDecision, progress, workspaceStatus],
  );
  const greeting = useMemo(() => greetingForMode(assistantMode, workspaceStatus), [assistantMode, workspaceStatus]);
  const starterPrompts = useMemo(() => {
    const backendPrompts = queuedResponse?.starter_prompts?.filter(Boolean) || [];
    if (backendPrompts.length > 0) {
      return backendPrompts.map((prompt) => ({ label: prompt, prompt }));
    }
    return starterPromptsForMode(assistantMode);
  }, [assistantMode, queuedResponse?.starter_prompts]);
  const navigationActions = useMemo(() => {
    const explicit = (queuedResponse?.navigation_actions || []).filter(
      (action) => typeof action?.path === 'string' && action.path.trim().length > 0,
    );
    if (explicit.length > 0) {
      return explicit;
    }
    return fallbackNavigationActions(assistantMode, workspaceStatus);
  }, [assistantMode, queuedResponse?.navigation_actions, workspaceStatus]);

  const sendQuestion = useCallback(
    (question: string) => {
      const trimmed = question.trim();
      if (!trimmed || askMutation.isPending) {
        return;
      }

      setAssistantError(null);
      setActiveJobId(null);
      setQueuedResponse(null);
      setMessages((previous) => [...previous, createMessage('user', trimmed)]);
      completedJobRef.current = null;

      askMutation.mutate(
        {
          question: trimmed,
          iterations: 10000,
          assumptions: buildActiveDecisionAssumptions(activeDecisionContext || latestDecision),
          history: messages.slice(-6).map((message) => ({
            role: message.role,
            content: compactHistoryContent(message.role, message.content),
          })),
          conversation_id: conversationId,
        },
        {
          onSuccess: (response) => {
            setQueuedResponse(response);
            setConversationId(response.conversation_id || conversationId || null);
            setActiveDecisionContext((current) => (shouldPromoteActiveDecision(current, response) ? response : current));
            const queuedJobId = response.job_id || null;
            setMessages((previous) =>
              upsertAssistantJobMessage(
                previous,
                createMessage('assistant', buildAssistantMessage(response), {
                  jobId: queuedJobId,
                  state: queuedJobId ? 'queued' : 'final',
                }),
              ),
            );
            setActiveJobId(queuedJobId);
            setProgress((current) => {
              const next = {
                ...current,
                simulationRequested: current.simulationRequested || Boolean(queuedJobId || response.scenario_run_id || response.shock_run_id),
                scenarioCreated: current.scenarioCreated || Boolean(response.scenario_run_id || response.shock_run_id),
              };
              saveSessionProgress(next);
              return next;
            });
          },
          onError: (error: unknown) => {
            const message = isApiError(error)
              ? error.message
              : error instanceof Error
                ? error.message
                : 'Ask Resilytics failed.';
            setAssistantError(message);
            setMessages((previous) => [...previous, createMessage('assistant', `Error\n${message}`)]);
          },
        },
      );
    },
    [activeDecisionContext, askMutation, conversationId, latestDecision, messages],
  );

  const clearConversation = useCallback(() => {
    setMessages([]);
    setAssistantError(null);
    setActiveJobId(null);
    setQueuedResponse(null);
    setActiveDecisionContext(null);
    setConversationId(null);
    completedJobRef.current = null;
  }, []);

  const pendingLabel = isActiveJobPending ? 'Running strategic workflow...' : 'Preparing response...';

  const value = useMemo<AssistantGuideContextValue>(
    () => ({
      isOpen,
      setIsOpen,
      messages,
      latestDecision,
      assistantError,
      clearConversation,
      sendQuestion,
      isRunning: askMutation.isPending || isActiveJobPending,
      activeJobId,
      workspaceStatus,
      assistantMode,
      starterPrompts,
      navigationActions,
      greetingTitle: greeting.title,
      greetingDescription: greeting.description,
      pendingLabel,
    }),
    [
      activeJobId,
      askMutation.isPending,
      assistantError,
      assistantMode,
      clearConversation,
      greeting.description,
      greeting.title,
      isOpen,
      latestDecision,
      messages,
      navigationActions,
      isActiveJobPending,
      pendingLabel,
      sendQuestion,
      starterPrompts,
      workspaceStatus,
    ],
  );

  return <AssistantGuideContext.Provider value={value}>{children}</AssistantGuideContext.Provider>;
}

export function useAssistantGuide() {
  const context = useContext(AssistantGuideContext);
  if (!context) {
    throw new Error('useAssistantGuide must be used within AssistantGuideProvider');
  }
  return context;
}
