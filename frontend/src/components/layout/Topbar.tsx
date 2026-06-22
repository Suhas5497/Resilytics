import { useMemo, useState } from 'react';
import { CalendarRange, Clock3, GitBranch, Menu, Settings2, SlidersHorizontal } from 'lucide-react';
import { Link } from 'react-router-dom';

import { useIntelligenceContext } from '../../app/IntelligenceContext';
import { isDemoModeEnabled, personaLabel } from '../../auth/access';
import { usePersonaView } from '../../auth/PersonaViewContext';
import type { WorkspaceStatus } from '../../features/onboarding/hooks';
import { BrandMark } from '../branding/BrandMark';

interface TopbarProps {
  sectionLabel: string;
  title: string;
  userEmail: string;
  onMenu: () => void;
  workspaceStatus?: WorkspaceStatus | null;
}

function formatDataStateLabel(dataState?: string | null): string {
  switch (String(dataState || '').trim().toLowerCase()) {
    case 'no_data':
      return 'Data required';
    case 'insufficient_data':
      return 'More history needed';
    case 'sample_data':
      return 'Sample workspace';
    case 'stale_data':
      return 'Refresh recommended';
    case 'live_data':
      return 'Live workspace';
    default:
      return 'Workspace setup';
  }
}

function workspaceBadgeStyle(dataState?: string | null, demoMode = false): string {
  if (demoMode) {
    return 'border border-amber-500/30 bg-amber-500/10 text-amber-100';
  }
  switch (String(dataState || '').trim().toLowerCase()) {
    case 'sample_data':
      return 'border border-sky-500/30 bg-sky-500/10 text-sky-100';
    case 'live_data':
      return 'border border-emerald-500/30 bg-emerald-500/10 text-emerald-100';
    case 'insufficient_data':
      return 'border border-amber-500/30 bg-amber-500/10 text-amber-100';
    case 'stale_data':
      return 'border border-orange-500/30 bg-orange-500/10 text-orange-100';
    default:
      return 'border border-slate-700 bg-slate-900/50 text-slate-300';
  }
}

function personaBadgeStyle(persona: string): string {
  switch (String(persona || '').trim().toLowerCase()) {
    case 'admin':
      return 'border border-rose-500/30 bg-rose-500/10 text-rose-100';
    case 'analyst':
      return 'border border-cyan-500/30 bg-cyan-500/10 text-cyan-100';
    default:
      return 'border border-slate-700 bg-slate-900/50 text-slate-300';
  }
}

export function Topbar({ sectionLabel, title, userEmail, onMenu, workspaceStatus }: TopbarProps) {
  const [showContextControls, setShowContextControls] = useState(false);
  const { actualPersona, availableViews, canSwitchPersona, viewPersona, setViewPersona } = usePersonaView();

  const {
    company,
    companies,
    selectedTimeRange,
    timeRanges,
    activeScenario,
    scenarioOptions,
    snapshotIndex,
    compareToLastSnapshot,
    multiQuarterOverlay,
    metadata,
    setCompany,
    setSelectedTimeRange,
    setActiveScenario,
    setSnapshotIndex,
    setCompareToLastSnapshot,
    setMultiQuarterOverlay,
  } = useIntelligenceContext();

  const isOnboardingShell = sectionLabel === 'Start Here';
  const demoMode = isDemoModeEnabled();
  const onboardingStateLabel = useMemo(
    () => formatDataStateLabel(workspaceStatus?.data_state),
    [workspaceStatus?.data_state],
  );
  const activeDatasetLabel =
    workspaceStatus?.active_dataset_version_label ||
    workspaceStatus?.active_dataset_source_name ||
    workspaceStatus?.company_name;
  const isPreviewingDifferentPersona = viewPersona !== actualPersona;

  return (
    <header className="app-topbar print-hidden-ui sticky top-0 z-20 border-b border-slate-800 bg-slate-950/95 backdrop-blur">
      <div className="mx-auto w-full max-w-[1680px] px-4 py-3 sm:px-6 lg:px-8">
        <div className="flex flex-col gap-3">
          <div className="flex items-center justify-between gap-2">
            <div className="flex min-w-0 items-center gap-2">
              <button
                type="button"
                onClick={onMenu}
                className="rounded-md border border-slate-700 p-1.5 text-slate-200 lg:hidden"
                aria-label="Open menu"
              >
                <Menu size={16} />
              </button>
              <span className="hidden rounded-md border border-slate-700 bg-slate-900/60 p-1 sm:inline-flex">
                <BrandMark variant="premium-mono-light" size={18} />
              </span>
              <div className="min-w-0">
                <p className="truncate text-[11px] uppercase tracking-[0.14em] text-slate-500">{sectionLabel}</p>
                <h1 className="truncate text-base font-semibold text-slate-100 sm:text-lg">{title}</h1>
                <p className="hidden text-[11px] text-slate-400 sm:block">
                  {isOnboardingShell ? 'Guided onboarding before executive intelligence opens' : 'Executive decision operating system'}
                </p>
              </div>
            </div>

            <div className="flex shrink-0 items-center gap-2">
              {!isOnboardingShell ? (
                <span className={`hidden items-center gap-1 rounded-lg px-3 py-1.5 text-xs font-semibold md:inline-flex ${workspaceBadgeStyle(workspaceStatus?.data_state, demoMode)}`}>
                  <GitBranch size={12} />
                  {demoMode ? 'Demo workspace' : onboardingStateLabel}
                </span>
              ) : null}
              {!isOnboardingShell ? (
                <button
                  type="button"
                  onClick={() => setShowContextControls((previous) => !previous)}
                  className={`inline-flex items-center gap-1 rounded-lg border px-3 py-1.5 text-xs font-semibold transition ${
                    showContextControls
                      ? 'border-teal-400/60 bg-teal-500/10 text-teal-200'
                      : 'border-slate-700 text-slate-300 hover:border-slate-500'
                  }`}
                >
                  <SlidersHorizontal size={13} />
                  Workspace
                </button>
              ) : null}
              <div className="hidden max-w-[200px] truncate rounded-full border border-slate-700 bg-slate-950/70 px-3 py-1 text-xs text-slate-300 lg:block">
                {userEmail}
              </div>
              <Link
                to="/dashboard/settings"
                aria-label="Account settings"
                className="inline-flex items-center justify-center rounded-md border border-slate-700 p-1.5 text-slate-300 transition hover:border-slate-500 hover:text-slate-100"
              >
                <Settings2 size={16} />
              </Link>
            </div>
          </div>

          {isOnboardingShell ? (
            <div className="flex flex-wrap items-center gap-2 text-[11px] text-slate-300">
              <span className="inline-flex items-center gap-1 rounded-md border border-slate-700 bg-slate-900/50 px-2 py-1">
                <CalendarRange size={12} className="text-slate-400" />
                Stage {title}
              </span>
              <span className="inline-flex items-center gap-1 rounded-md border border-slate-700 bg-slate-900/50 px-2 py-1">
                <Clock3 size={12} className="text-slate-400" />
                {onboardingStateLabel}
              </span>
              {workspaceStatus?.company_name ? (
                <span className="inline-flex items-center gap-1 rounded-md border border-slate-700 bg-slate-900/50 px-2 py-1">
                  <GitBranch size={12} className="text-slate-400" />
                  {workspaceStatus.company_name}
                </span>
              ) : null}
            </div>
          ) : (
            <div className="flex flex-col gap-2 xl:flex-row xl:items-center xl:justify-between">
              <div className="flex flex-wrap items-center gap-2 text-[11px] text-slate-300">
                <span className={`inline-flex items-center gap-1 rounded-md px-2 py-1 font-semibold ${personaBadgeStyle(actualPersona)}`}>
                  Signed in as {personaLabel(actualPersona)}
                </span>
                {canSwitchPersona ? (
                  <span className={`inline-flex items-center gap-1 rounded-md px-2 py-1 font-semibold ${personaBadgeStyle(viewPersona)}`}>
                    Viewing as {personaLabel(viewPersona)}
                  </span>
                ) : null}
                {isPreviewingDifferentPersona ? (
                  <span className="inline-flex items-center gap-1 rounded-md border border-amber-500/30 bg-amber-500/10 px-2 py-1 text-amber-100">
                    Permissions still use {personaLabel(actualPersona)}
                  </span>
                ) : null}
                {activeDatasetLabel ? (
                  <span className="inline-flex items-center gap-1 rounded-md border border-slate-700 bg-slate-900/50 px-2 py-1">
                    <CalendarRange size={12} className="text-slate-400" />
                    {activeDatasetLabel}
                  </span>
                ) : null}
                <span className="inline-flex items-center gap-1 rounded-md border border-slate-700 bg-slate-900/50 px-2 py-1">
                  <Clock3 size={12} className="text-slate-400" />
                  Last recalculated {metadata.lastRecalculated}
                </span>
                <span className="inline-flex items-center gap-1 rounded-md border border-slate-700 bg-slate-900/50 px-2 py-1">
                  <CalendarRange size={12} className="text-slate-400" />
                  Coverage {metadata.dataCoverageWindow}
                </span>
              </div>

              {canSwitchPersona ? (
                <label className="flex items-center gap-2 rounded-lg border border-slate-700 bg-slate-900/50 px-3 py-2 text-xs text-slate-300">
                  <span className="text-slate-400">View as</span>
                  <select
                    value={viewPersona}
                    onChange={(event) => setViewPersona(event.target.value as typeof viewPersona)}
                    className="min-w-[124px] bg-transparent text-xs font-semibold text-slate-100 outline-none"
                  >
                    {availableViews.map((persona) => (
                      <option key={persona} value={persona} className="bg-slate-900 text-slate-100">
                        {personaLabel(persona)}
                      </option>
                    ))}
                  </select>
                </label>
              ) : null}
            </div>
          )}

          {showContextControls && !isOnboardingShell ? (
            <div className="grid gap-3 rounded-lg border border-slate-800 bg-slate-900/40 p-3 lg:grid-cols-[1fr_auto]">
              <div className="space-y-3">
                <div className="grid gap-2 md:grid-cols-2 xl:grid-cols-4">
                  <label className="flex items-center gap-2 rounded-lg border border-slate-700 bg-slate-900/50 px-3 py-2 text-xs text-slate-300">
                    <span className="text-slate-400">Company</span>
                    <select
                      value={company}
                      onChange={(event) => setCompany(event.target.value)}
                      className="min-w-[130px] bg-transparent text-xs text-slate-100 outline-none"
                    >
                      {companies.map((item) => (
                        <option key={item} value={item} className="bg-slate-900 text-slate-100">
                          {item}
                        </option>
                      ))}
                    </select>
                  </label>

                  <label className="flex items-center gap-2 rounded-lg border border-slate-700 bg-slate-900/50 px-3 py-2 text-xs text-slate-300">
                    <span className="text-slate-400">Range</span>
                    <select
                      value={selectedTimeRange}
                      onChange={(event) => setSelectedTimeRange(event.target.value)}
                      className="min-w-[130px] bg-transparent text-xs text-slate-100 outline-none"
                    >
                      {timeRanges.map((item) => (
                        <option key={item} value={item} className="bg-slate-900 text-slate-100">
                          {item}
                        </option>
                      ))}
                    </select>
                  </label>

                  <label className="flex items-center gap-2 rounded-lg border border-slate-700 bg-slate-900/50 px-3 py-2 text-xs text-slate-300">
                    <span className="text-slate-400">Scenario</span>
                    <select
                      value={activeScenario}
                      onChange={(event) => setActiveScenario(event.target.value)}
                      className="min-w-[130px] bg-transparent text-xs text-slate-100 outline-none"
                    >
                      {scenarioOptions.map((item) => (
                        <option key={item} value={item} className="bg-slate-900 text-slate-100">
                          {item}
                        </option>
                      ))}
                    </select>
                  </label>
                </div>

                <div className="rounded-lg border border-slate-700 bg-slate-900/50 px-3 py-2">
                  <div className="flex items-center justify-between gap-2 text-[11px] text-slate-400">
                    <span>Snapshot timeline</span>
                    <span>{snapshotIndex}%</span>
                  </div>
                  <input
                    type="range"
                    min={0}
                    max={100}
                    value={snapshotIndex}
                    onChange={(event) => setSnapshotIndex(Number(event.target.value))}
                    className="mt-1 h-2 w-full accent-teal-400"
                  />
                </div>

                <div className="grid gap-2 md:grid-cols-3">
                  <div className="rounded-lg border border-slate-800 bg-slate-950/60 px-3 py-2">
                    <p className="text-[11px] uppercase tracking-[0.1em] text-slate-500">Model</p>
                    <p className="mt-1 text-xs text-slate-200">{metadata.modelVersion}</p>
                  </div>
                  <div className="rounded-lg border border-slate-800 bg-slate-950/60 px-3 py-2">
                    <p className="text-[11px] uppercase tracking-[0.1em] text-slate-500">Coverage</p>
                    <p className="mt-1 text-xs text-slate-200">{metadata.dataCoverageWindow}</p>
                  </div>
                  <div className="rounded-lg border border-slate-800 bg-slate-950/60 px-3 py-2">
                    <p className="text-[11px] uppercase tracking-[0.1em] text-slate-500">Last recalculated</p>
                    <p className="mt-1 text-xs text-slate-200">{metadata.lastRecalculated}</p>
                  </div>
                </div>
              </div>

              <div className="flex flex-wrap items-center justify-end gap-2">
                <button
                  type="button"
                  onClick={() => setCompareToLastSnapshot(!compareToLastSnapshot)}
                  className={`rounded-lg border px-3 py-2 text-xs font-semibold transition ${
                    compareToLastSnapshot
                      ? 'border-teal-400/60 bg-teal-500/10 text-teal-200'
                      : 'border-slate-700 text-slate-300 hover:border-slate-500'
                  }`}
                >
                  Compare to Last Snapshot
                </button>
                <button
                  type="button"
                  onClick={() => setMultiQuarterOverlay(!multiQuarterOverlay)}
                  className={`rounded-lg border px-3 py-2 text-xs font-semibold transition ${
                    multiQuarterOverlay
                      ? 'border-cyan-400/60 bg-cyan-500/10 text-cyan-200'
                      : 'border-slate-700 text-slate-300 hover:border-slate-500'
                  }`}
                >
                  Multi-quarter Overlay
                </button>
              </div>
            </div>
          ) : null}
        </div>
      </div>
    </header>
  );
}
