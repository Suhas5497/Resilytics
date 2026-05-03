import { useEffect, useMemo, useRef } from 'react';
import { useNavigate, useSearchParams } from 'react-router-dom';

import { StateBlock } from '../../components/common/StateBlock';
import { DecisionOSLayout } from '../../components/layout/DecisionOSLayout';
import { UploadWorkflowWizard } from '../../features/onboarding/UploadWorkflowWizard';
import { useConnectorCatalog, useWorkspaceStatus } from '../../features/onboarding/hooks';
import { resolveWorkspaceRoute } from '../../features/onboarding/workspaceRoutes';
import { useAuth } from '../../auth/AuthContext';

export function OnboardingPage() {
  const navigate = useNavigate();
  const [searchParams] = useSearchParams();
  const { user } = useAuth();
  const statusQuery = useWorkspaceStatus();
  const connectorCatalogQuery = useConnectorCatalog();
  const allowInitialRedirectRef = useRef(true);
  const workspaceStatus = statusQuery.data;
  const replaceLiveMode = searchParams.get('replace') === 'live';

  const isAdmin = useMemo(() => {
    const role = String(user?.role || '').toLowerCase();
    return role === 'admin' || role === 'owner';
  }, [user?.role]);

  useEffect(() => {
    if (!workspaceStatus) {
      return;
    }
    if (!workspaceStatus.has_data || (replaceLiveMode && workspaceStatus.data_state === 'sample_data')) {
      allowInitialRedirectRef.current = false;
      return;
    }
    if (allowInitialRedirectRef.current) {
      navigate(
        resolveWorkspaceRoute(
          workspaceStatus.recommended_route || workspaceStatus.decision_os_destination,
          '/dashboard/business-health',
        ),
        { replace: true },
      );
    }
  }, [navigate, replaceLiveMode, workspaceStatus]);

  if (statusQuery.isLoading) {
    return <StateBlock title="Preparing onboarding" description="Checking tenant dataset status." tone="loading" />;
  }

  if (statusQuery.isError || !workspaceStatus) {
    return (
      <StateBlock
        title="Onboarding unavailable"
        description="The workspace status check failed. Reload the page or verify backend connectivity."
        tone="danger"
      />
    );
  }

  return (
    <DecisionOSLayout
      eyebrow="First Run"
      title="Connect Sales Data To Unlock Decision Intelligence"
      subtitle="Upload sales data, connect a source, or explore the sample tenant. Resilytics opens Business Health only after the workspace has real or clearly labeled sample data that is safe to use."
    >
      <UploadWorkflowWizard
        status={workspaceStatus}
        connectorCatalog={connectorCatalogQuery.data || null}
        isAdmin={isAdmin}
        replaceLiveMode={replaceLiveMode}
      />
    </DecisionOSLayout>
  );
}
