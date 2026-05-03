import { LogOut, X } from 'lucide-react';
import { NavLink } from 'react-router-dom';

import { buildNavSections } from '../../app/navigation';
import { buildAccessPolicy, personaLabel } from '../../auth/access';
import { useAuth } from '../../auth/AuthContext';
import { usePersonaView } from '../../auth/PersonaViewContext';
import { useWorkspaceStatus } from '../../features/onboarding/hooks';
import { BrandMark } from '../branding/BrandMark';
import { BrandLogo } from '../branding/BrandLogo';

interface SidebarProps {
  isOpen: boolean;
  onClose: () => void;
  onLogout: () => void;
}

export function Sidebar({ isOpen, onClose, onLogout }: SidebarProps) {
  const { user } = useAuth();
  const { viewPersona, actualPersona, canSwitchPersona } = usePersonaView();
  const workspaceStatus = useWorkspaceStatus();
  const accessPolicy = buildAccessPolicy(user?.role);
  const navSections = buildNavSections(workspaceStatus.data, accessPolicy, viewPersona);
  const primarySectionKeys = new Set(['decision-os', 'setup']);

  return (
    <>
      <aside
        className={`app-sidebar print-hidden-ui fixed inset-y-0 left-0 z-40 w-72 overflow-y-auto border-r border-slate-800 bg-slate-950/95 p-5 backdrop-blur transition-transform duration-300 lg:translate-x-0 ${
          isOpen ? 'translate-x-0' : '-translate-x-full'
        }`}
      >
        <div className="mb-8 flex items-center justify-between">
          <div className="flex items-center gap-3">
            <span className="rounded-lg border border-slate-700 bg-slate-900/80 p-1.5">
              <BrandMark size={24} />
            </span>
            <div>
              <BrandLogo variant="premium-mono-light" width={132} />
              <p className="mt-1 text-xs text-slate-400">Executive decision operating system</p>
            </div>
          </div>
          <button
            type="button"
            onClick={onClose}
            className="rounded-md border border-slate-700 p-1 text-slate-300 lg:hidden"
            aria-label="Close menu"
          >
            <X size={16} />
          </button>
        </div>

        <nav className="space-y-5">
          {navSections.map((section) => (
            <section key={section.key}>
              <p className="mb-1 text-[11px] uppercase tracking-[0.12em] text-slate-500">
                {primarySectionKeys.has(section.key) ? 'Primary workflow' : section.label}
              </p>
              <p className="mb-2 text-[11px] text-slate-400">
                {primarySectionKeys.has(section.key) ? 'Move from diagnosis to action with minimal context switching.' : section.description}
              </p>
              <div className="space-y-1">
                {section.items.map((item) => {
                  const Icon = item.icon;
                  const isPrimaryItem = primarySectionKeys.has(section.key);
                  return (
                    <NavLink
                      key={item.key}
                      to={item.path}
                      onClick={onClose}
                      className={({ isActive }) =>
                        `group flex items-center gap-3 rounded-xl border px-3 py-2.5 transition ${
                          isActive
                            ? 'border-teal-500/50 bg-teal-500/10 text-teal-50 shadow-[0_12px_28px_rgba(20,184,166,0.08)]'
                            : isPrimaryItem
                              ? 'border-transparent bg-slate-950/20 text-slate-200 hover:border-slate-700 hover:bg-slate-900 hover:text-slate-50'
                              : 'border-transparent text-slate-400 hover:border-slate-800 hover:bg-slate-950/70 hover:text-slate-200'
                        }`
                      }
                    >
                      <Icon size={16} className={isPrimaryItem ? 'text-teal-200/90' : 'text-slate-500'} />
                      <span className={`flex-1 ${isPrimaryItem ? 'text-sm font-semibold' : 'text-sm'}`}>{item.label}</span>
                      {item.badge ? (
                        <span className="rounded-full border border-teal-500/40 bg-teal-500/10 px-2 py-0.5 text-[10px] font-semibold uppercase tracking-[0.08em] text-teal-200">
                          {item.badge}
                        </span>
                      ) : null}
                    </NavLink>
                  );
                })}
              </div>
            </section>
          ))}
        </nav>

        <div className="mt-6 rounded-xl border border-slate-800 bg-slate-900/40 px-3 py-3 text-xs text-slate-400">
          <div className="flex items-center justify-between gap-2">
            <span>Signed in as</span>
            <span className="font-semibold text-slate-200">{personaLabel(actualPersona)}</span>
          </div>
          <div className="mt-2 flex items-center justify-between gap-2">
            <span>Viewing as</span>
            <span className="font-semibold text-slate-200">{personaLabel(viewPersona)}</span>
          </div>
          {canSwitchPersona ? (
            <p className="mt-2 text-[11px] leading-5 text-slate-500">
              {viewPersona !== actualPersona
                ? `Navigation is previewing ${personaLabel(viewPersona).toLowerCase()} while permissions still follow your ${personaLabel(actualPersona).toLowerCase()} account.`
                : 'Use "View as" in the top bar to preview any other persona your account is allowed to inspect.'}
            </p>
          ) : null}
        </div>

        <button
          type="button"
          onClick={onLogout}
          className="mt-8 flex w-full items-center justify-center gap-2 rounded-lg border border-slate-700 px-3 py-2 text-sm text-slate-300 transition hover:border-rose-500/50 hover:text-rose-300"
        >
          <LogOut size={15} />
          Logout
        </button>
      </aside>

      {isOpen && (
        <button
          type="button"
          className="fixed inset-0 z-30 bg-slate-950/50 backdrop-blur-sm lg:hidden"
          onClick={onClose}
          aria-label="Close sidebar overlay"
        />
      )}
    </>
  );
}
