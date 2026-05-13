import { useEffect, useRef, useState } from 'react';
import { useNavigate } from 'react-router-dom';
import { Bot, Compass, Loader2, SendHorizonal, Sparkles } from 'lucide-react';

import { useAssistantGuide } from '../../features/assistantGuide/AssistantGuideContext';
import { CopilotResponseCard } from '../decisionos/CopilotResponseCard';
import type { AssistantNavigationAction } from '../../features/decisionos/types';

function hasRoute(action: AssistantNavigationAction): action is AssistantNavigationAction & { path: string } {
  return typeof action.path === 'string' && action.path.trim().length > 0;
}

export function AskResilyticsWidget() {
  const navigate = useNavigate();
  const messageEndRef = useRef<HTMLDivElement | null>(null);
  const [draft, setDraft] = useState('');
  const {
    isOpen,
    setIsOpen,
    messages,
    latestDecision,
    assistantError,
    clearConversation,
    sendQuestion,
    isRunning,
    starterPrompts,
    navigationActions,
    greetingTitle,
    greetingDescription,
    pendingLabel,
    assistantMode,
  } = useAssistantGuide();
  const routedNavigationActions = navigationActions.filter(hasRoute);

  useEffect(() => {
    messageEndRef.current?.scrollIntoView({ behavior: 'smooth', block: 'end' });
  }, [messages, isRunning]);

  const submit = () => {
    const question = draft.trim();
    if (!question || isRunning) {
      return;
    }
    sendQuestion(question);
    setDraft('');
  };

  if (!isOpen) {
    return (
      <button
        type="button"
        onClick={() => setIsOpen(true)}
        className="assistant-widget-shell print-hidden-ui fixed bottom-4 right-4 z-40 inline-flex items-center gap-2 rounded-full border border-teal-500/40 bg-slate-950/95 px-4 py-3 text-sm font-semibold text-teal-200 shadow-[0_20px_40px_rgba(2,6,23,0.55)] backdrop-blur"
      >
        <Sparkles size={14} />
        Ask Resilytics
      </button>
    );
  }

  return (
    <section className="assistant-widget-shell print-hidden-ui fixed bottom-4 right-4 z-40 flex h-[560px] w-[min(94vw,440px)] flex-col overflow-hidden rounded-[22px] border border-slate-700/80 bg-[#031028]/95 shadow-[0_30px_80px_rgba(2,6,23,0.82)] backdrop-blur-xl">
      <header className="flex items-center justify-between border-b border-slate-800/90 px-4 py-4">
        <div className="flex items-center gap-2">
          <Bot size={15} className="text-teal-300" />
          <div>
            <h3 className="text-base font-semibold text-slate-100">Ask Resilytics</h3>
            <p className="text-xs uppercase tracking-[0.24em] text-slate-500">Decision copilot | {assistantMode}</p>
          </div>
        </div>
        <div className="flex items-center gap-4 text-sm font-semibold text-slate-300">
          <button type="button" onClick={clearConversation} className="transition hover:text-white">
            Clear
          </button>
          <button type="button" onClick={() => setIsOpen(false)} className="transition hover:text-white">
            Close
          </button>
        </div>
      </header>

      <div className="flex-1 overflow-y-auto px-4 py-4">
        {!messages.length ? (
          <div className="space-y-4">
            <div className="rounded-2xl border border-slate-800 bg-slate-900/45 px-4 py-4">
              <p className="text-sm font-semibold text-slate-100">{greetingTitle}</p>
              <p className="mt-2 text-sm leading-6 text-slate-400">{greetingDescription}</p>
            </div>

            <div className="space-y-2">
              <p className="text-xs font-semibold uppercase tracking-[0.24em] text-slate-500">Starter Prompts</p>
              <div className="flex flex-wrap gap-2">
                {starterPrompts.map((prompt) => (
                  <button
                    key={prompt.label}
                    type="button"
                    onClick={() => sendQuestion(prompt.prompt)}
                    className="rounded-full border border-slate-700 bg-slate-950/65 px-3 py-2 text-left text-xs text-slate-200 transition hover:border-teal-500/60 hover:text-white"
                  >
                    {prompt.label}
                  </button>
                ))}
              </div>
            </div>

            <div className="space-y-2">
              <p className="text-xs font-semibold uppercase tracking-[0.24em] text-slate-500">Next Step</p>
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
              </div>
            </div>
          </div>
        ) : (
          <div className="space-y-3">
            {messages.map((message, index) => {
              const isLastAssistant =
                message.role === 'assistant' &&
                index === messages.findLastIndex((m) => m.role === 'assistant');
              if (isLastAssistant && latestDecision) {
                return (
                  <article key={message.id} className="w-full rounded-2xl border border-slate-800 bg-slate-950/55 px-4 py-3">
                    <CopilotResponseCard response={latestDecision} onFollowUp={sendQuestion} />
                  </article>
                );
              }
              return (
                <article
                  key={message.id}
                  className={`max-w-[92%] rounded-2xl border px-4 py-3 text-sm leading-6 ${
                    message.role === 'user'
                      ? 'ml-auto border-teal-500/35 bg-teal-500/10 text-teal-50'
                      : 'border-slate-800 bg-slate-950/55 text-slate-200'
                  }`}
                >
                  <p className="whitespace-pre-wrap">{message.content}</p>
                </article>
              );
            })}

            {isRunning ? (
              <article className="max-w-[92%] rounded-2xl border border-slate-800 bg-slate-950/55 px-4 py-3 text-sm text-slate-300">
                <p className="flex items-center gap-2">
                  <Loader2 size={14} className="animate-spin text-teal-300" />
                  {pendingLabel}
                </p>
              </article>
            ) : null}
          </div>
        )}
        <div ref={messageEndRef} />
      </div>

      <footer className="border-t border-slate-800/90 px-4 py-4">
        <div className="mb-3 flex flex-wrap gap-2">
          {routedNavigationActions.slice(0, 2).map((action) => (
            <button
              key={`${action.path}-${action.label}-footer`}
              type="button"
              onClick={() => navigate(action.path)}
              className="rounded-full border border-slate-700 px-3 py-1.5 text-xs text-slate-300 transition hover:border-slate-500 hover:text-white"
            >
              {action.label}
            </button>
          ))}
        </div>
        <div className="flex items-center gap-3">
          <input
            type="text"
            value={draft}
            onChange={(event) => setDraft(event.target.value)}
            placeholder="Ask the next decision question"
            className="flex-1 rounded-2xl border border-slate-700 bg-slate-900/70 px-4 py-3 text-sm text-slate-100 outline-none transition focus:border-teal-500"
            onKeyDown={(event) => {
              if (event.key === 'Enter') {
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
        {assistantError ? <p className="mt-3 text-xs text-rose-400">{assistantError}</p> : null}
      </footer>
    </section>
  );
}
