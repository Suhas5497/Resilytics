import type {
  AskResilyticsResponse,
  AssistantNavigationAction,
  ScenarioRunResult,
  ShockResult,
} from '../../features/decisionos/types';
import { cleanAssistantDrivers, formatAssistantDate, prettifyAssistantText } from '../../features/decisionos/copilotFormatting';

interface DecisionCopilotBriefProps {
  response: AskResilyticsResponse | ScenarioRunResult | ShockResult | null;
  navigationActions: AssistantNavigationAction[];
  onNavigate: (path: string) => void;
}

export function DecisionCopilotBrief({ response, navigationActions, onNavigate }: DecisionCopilotBriefProps) {
  if (!response) {
    return (
      <section className="rounded-[26px] border border-slate-800 bg-slate-950/70 p-5">
        <div className="space-y-3">
          <p className="text-xs font-semibold uppercase tracking-[0.28em] text-teal-300/80">Decision Copilot Brief</p>
          <h3 className="text-lg font-semibold text-white">No decision brief yet</h3>
          <p className="text-sm leading-6 text-slate-400">
            Ask a strategic question. Resilytics will return a structured brief with the key finding, main drivers,
            potential impact, confidence context, and the next module to open.
          </p>
        </div>
      </section>
    );
  }

  const copilotResponse = response as AskResilyticsResponse;
  const primaryAction = copilotResponse.recommended_next_step || navigationActions[0];
  const primaryNavigationAction =
    typeof primaryAction?.path === 'string' && primaryAction.path.trim().length > 0 ? primaryAction : navigationActions[0];
  const mainDrivers = cleanAssistantDrivers(copilotResponse.main_drivers);
  const coverage = copilotResponse.data_coverage;
  const confidence = copilotResponse.confidence;
  const llmMeta = copilotResponse.llm;
  const strategicInsight = prettifyAssistantText(String(copilotResponse.strategic_insight || '').trim());
  const decisionPriority = prettifyAssistantText(String(copilotResponse.decision_priority || '').trim());
  const confidenceInterpretation = prettifyAssistantText(String(copilotResponse.confidence_interpretation || '').trim());
  const responseConfidenceLevel =
    typeof copilotResponse.confidence_level === 'string' && copilotResponse.confidence_level.trim()
      ? copilotResponse.confidence_level.trim()
      : 'guided';
  const nextStepReason =
    typeof response.recommended_decision === 'string'
      ? prettifyAssistantText(response.recommended_decision)
      : primaryAction?.reason || 'Use the next module to validate this recommendation before acting.';
  const heading =
    prettifyAssistantText(copilotResponse.key_finding || response.problem || 'Decision brief ready');
  const subheading = prettifyAssistantText(
    copilotResponse.potential_impact ||
      response.cause ||
      'The copilot will turn the current workspace state into a concrete next decision.',
  );
  const llmCircuitState = String((llmMeta?.circuit as { state?: string } | null | undefined)?.state || '').trim().toLowerCase();
  const llmErrorText = String(
    ((llmMeta?.circuit as { last_error?: string } | null | undefined)?.last_error || llmMeta?.error || ''),
  )
    .trim()
    .toLowerCase();
  const llmValue =
    llmMeta?.used && (llmMeta?.model || llmMeta?.provider)
      ? [llmMeta.provider ? prettifyAssistantText(llmMeta.provider) : null, llmMeta.model || null].filter(Boolean).join(' ')
      : 'Deterministic only';
  const llmNote =
    llmMeta?.used
      ? 'Gemini helped interpret or narrate this answer.'
      : llmErrorText.includes('insufficient_quota') || llmErrorText.includes('billing_hard_limit_reached') || llmErrorText.includes('quota') || llmErrorText.includes('RESOURCE_EXHAUSTED')
        ? 'Gemini API quota is exhausted, so this answer stayed fully deterministic. Update billing or replace the API key to restore hybrid copilot responses.'
      : llmErrorText.includes('incorrect api key') || llmErrorText.includes('invalid_api_key') || llmErrorText.includes('authentication') || llmErrorText.includes('401') || llmErrorText.includes('UNAUTHENTICATED') || llmErrorText.includes('API key not valid')
        ? 'Gemini authentication failed, so this answer stayed fully deterministic. Update GEMINI_API_KEY in the backend environment to restore hybrid copilot responses.'
      : llmCircuitState === 'open'
        ? 'Gemini fallback is temporarily unavailable, so this answer stayed fully deterministic.'
        : 'This answer stayed inside deterministic Resilytics engines.';

  return (
    <section className="rounded-[26px] border border-slate-800 bg-slate-950/70 p-5">
      <div className="space-y-5">
        <div className="flex flex-wrap items-start justify-between gap-3">
          <div className="min-w-0 flex-1 space-y-2">
            <p className="text-xs font-semibold uppercase tracking-[0.28em] text-teal-300/80">Decision Copilot Brief</p>
            <h3 className="text-lg font-semibold text-white">{heading}</h3>
            <p className="text-sm leading-6 text-slate-400">{subheading}</p>
          </div>
          {decisionPriority ? (
            <div className="rounded-full border border-amber-400/30 bg-amber-400/10 px-3 py-1.5 text-xs font-semibold text-amber-100">
              {decisionPriority}
            </div>
          ) : null}
        </div>

        {strategicInsight ? (
          <article className="rounded-2xl border border-teal-500/20 bg-teal-500/8 p-4">
            <p className="text-xs font-semibold uppercase tracking-[0.22em] text-teal-300">Strategic Insight</p>
            <p className="mt-2 text-sm leading-6 text-slate-100">{strategicInsight}</p>
          </article>
        ) : null}

        <div className="grid gap-4 md:grid-cols-2">
          <article className="rounded-2xl border border-slate-800 bg-slate-900/45 p-4">
            <p className="text-xs font-semibold uppercase tracking-[0.22em] text-slate-500">Main Drivers</p>
            {mainDrivers.length ? (
              <ul className="mt-3 space-y-2 text-sm text-slate-200">
                {mainDrivers.map((driver) => (
                  <li key={driver} className="rounded-xl border border-slate-800 bg-slate-950/55 px-3 py-2">
                    {driver}
                  </li>
                ))}
              </ul>
            ) : (
              <p className="mt-3 text-sm text-slate-400">The current answer did not return distinct driver breakdowns.</p>
            )}
          </article>

          <article className="rounded-2xl border border-slate-800 bg-slate-900/45 p-4">
            <p className="text-xs font-semibold uppercase tracking-[0.22em] text-slate-500">Confidence and Coverage</p>
            <dl className="mt-3 space-y-3 text-sm">
              <div className="flex items-start justify-between gap-3">
                <dt className="text-slate-500">Confidence</dt>
                <dd className="text-right text-slate-100">{confidence?.label || responseConfidenceLevel}</dd>
              </div>
              {decisionPriority ? (
                <div className="flex items-start justify-between gap-3">
                  <dt className="text-slate-500">Decision priority</dt>
                  <dd className="text-right text-slate-100">{decisionPriority}</dd>
                </div>
              ) : null}
              <div className="flex items-start justify-between gap-3">
                <dt className="text-slate-500">Coverage</dt>
                <dd className="text-right text-slate-100">
                  {coverage?.days
                    ? `${coverage.days} days`
                    : prettifyAssistantText(response.provenance?.provenance_summary || 'Context-aware guidance')}
                </dd>
              </div>
              <div className="flex items-start justify-between gap-3">
                <dt className="text-slate-500">Last calculated</dt>
                <dd className="text-right text-slate-100">
                  {formatAssistantDate(coverage?.last_calculated_at || response.provenance?.last_calculated_at)}
                </dd>
              </div>
              <div className="flex items-start justify-between gap-3">
                <dt className="text-slate-500">AI layer</dt>
                <dd className="text-right text-slate-100">{llmValue}</dd>
              </div>
            </dl>
            <div className="mt-4 space-y-2">
              <p className="rounded-xl border border-slate-800 bg-slate-950/55 px-3 py-2 text-sm leading-6 text-slate-300">
                {prettifyAssistantText(llmNote)}
              </p>
              {confidenceInterpretation ? (
                <p className="rounded-xl border border-slate-800 bg-slate-950/55 px-3 py-2 text-sm leading-6 text-slate-300">
                  {confidenceInterpretation}
                </p>
              ) : null}
            </div>
          </article>
        </div>

        <article className="rounded-2xl border border-slate-800 bg-slate-900/45 p-4">
          <p className="text-xs font-semibold uppercase tracking-[0.22em] text-slate-500">Recommended Next Step</p>
          <div className="mt-3 flex flex-wrap items-center gap-3">
            <div className="min-w-0 flex-1">
              <p className="text-sm font-semibold text-slate-100">{primaryAction?.label || 'Continue in Ask Resilytics'}</p>
              <p className="mt-1 text-sm leading-6 text-slate-400">
                {prettifyAssistantText(primaryAction?.reason || nextStepReason)}
              </p>
            </div>
            {primaryNavigationAction?.path ? (
              <button
                type="button"
                onClick={() => onNavigate(primaryNavigationAction.path || '/dashboard/ask-resilytics')}
                className="rounded-full border border-teal-500/35 bg-teal-500/10 px-4 py-2 text-sm font-semibold text-teal-100 transition hover:bg-teal-500/20"
              >
                {primaryAction?.label || primaryNavigationAction.label}
              </button>
            ) : null}
          </div>
        </article>
      </div>
    </section>
  );
}
