import { useMemo, useState, type ReactNode } from 'react';
import { useLocation, useNavigate } from 'react-router-dom';

import { resolveNavContext } from '../../app/navigation';
import { buildAccessPolicy } from '../../auth/access';
import { useAuth } from '../../auth/AuthContext';
import { usePersonaView } from '../../auth/PersonaViewContext';
import { AssistantGuideProvider } from '../../features/assistantGuide/AssistantGuideContext';
import { useWorkspaceStatus } from '../../features/onboarding/hooks';
import { AskResilyticsWidget } from '../assistant/AskResilyticsWidget';
import { Sidebar } from './Sidebar';
import { RouteTransition } from './RouteTransition';
import { Topbar } from './Topbar';

interface AppLayoutProps {
  children: ReactNode;
}

export function AppLayout({ children }: AppLayoutProps) {
  const [isSidebarOpen, setSidebarOpen] = useState(false);
  const location = useLocation();
  const navigate = useNavigate();
  const { user, logout } = useAuth();
  const { viewPersona } = usePersonaView();
  const workspaceStatus = useWorkspaceStatus();
  const accessPolicy = buildAccessPolicy(user?.role);

  const navContext = useMemo(() => {
    return resolveNavContext(location.pathname, workspaceStatus.data, accessPolicy, viewPersona);
  }, [accessPolicy, location.pathname, viewPersona, workspaceStatus.data]);

  const commandTitle = useMemo(() => {
    if (!navContext.item) {
      return 'Business Health';
    }
    return navContext.item.label;
  }, [navContext.item]);

  const handleLogout = () => {
    logout();
    navigate('/login', { replace: true });
  };

  const showAssistantWidget =
    !location.pathname.startsWith('/dashboard/ask-resilytics') &&
    !location.pathname.startsWith('/dashboard/onboarding') &&
    !location.pathname.startsWith('/dashboard/activation');

  return (
    <div className="flex min-h-screen bg-transparent text-slate-100">
      <Sidebar
        isOpen={isSidebarOpen}
        onClose={() => setSidebarOpen(false)}
        onLogout={handleLogout}
      />

      <div className="flex min-h-screen min-w-0 flex-1 flex-col lg:pl-72">
        <AssistantGuideProvider>
          <Topbar
            sectionLabel={navContext.sectionLabel}
            title={commandTitle}
            userEmail={user?.email || 'admin@client.local'}
            onMenu={() => setSidebarOpen(true)}
            workspaceStatus={workspaceStatus.data || null}
          />
          <main className="app-main-shell min-w-0 flex-1 p-4 sm:p-6 lg:p-8">
            <div className="app-page-shell mx-auto w-full max-w-[1680px]">
              <RouteTransition>{children}</RouteTransition>
            </div>
          </main>
          {showAssistantWidget ? <AskResilyticsWidget /> : null}
        </AssistantGuideProvider>
      </div>
    </div>
  );
}
