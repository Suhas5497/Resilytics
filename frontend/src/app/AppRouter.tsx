import { Suspense, lazy, type ReactNode } from 'react';
import { Navigate, Outlet, Route, Routes, useLocation } from 'react-router-dom';

import { buildAccessPolicy } from '../auth/access';
import { useAuth } from '../auth/AuthContext';
import { StateBlock } from '../components/common/StateBlock';
import { AppLayout } from '../components/layout/AppLayout';
import { useWorkspaceStatus } from '../features/onboarding/hooks';
import { resolveWorkspaceRoute } from '../features/onboarding/workspaceRoutes';

const LoginPage = lazy(() => import('../pages/LoginPage').then((module) => ({ default: module.LoginPage })));
const RegisterPage = lazy(() => import('../pages/RegisterPage').then((module) => ({ default: module.RegisterPage })));
const LandingPage = lazy(() => import('../pages/LandingPage').then((module) => ({ default: module.LandingPage })));
const NotFoundPage = lazy(() => import('../pages/NotFoundPage').then((module) => ({ default: module.NotFoundPage })));

const OverviewPage = lazy(() => import('../pages/dashboard/OverviewPage').then((module) => ({ default: module.OverviewPage })));
const ExecutiveReportsPage = lazy(() =>
  import('../pages/dashboard/ExecutiveReportsPage').then((module) => ({ default: module.ExecutiveReportsPage })),
);
const ExecutiveSummaryPage = lazy(() =>
  import('../pages/dashboard/ExecutiveSummaryPage').then((module) => ({ default: module.ExecutiveSummaryPage })),
);
const SimulationPage = lazy(() =>
  import('../pages/dashboard/SimulationPage').then((module) => ({ default: module.SimulationPage })),
);
const DecisionsPage = lazy(() =>
  import('../pages/dashboard/DecisionsPage').then((module) => ({ default: module.DecisionsPage })),
);
const AlertsPage = lazy(() => import('../pages/dashboard/AlertsPage').then((module) => ({ default: module.AlertsPage })));
const DataUploadPage = lazy(() =>
  import('../pages/dashboard/DataUploadPage').then((module) => ({ default: module.DataUploadPage })),
);
const SnapshotHistoryPage = lazy(() =>
  import('../pages/dashboard/SnapshotHistoryPage').then((module) => ({ default: module.SnapshotHistoryPage })),
);
const DatasetVersionsPage = lazy(() =>
  import('../pages/dashboard/DatasetVersionsPage').then((module) => ({ default: module.DatasetVersionsPage })),
);
const ModelGovernancePage = lazy(() =>
  import('../pages/dashboard/ModelGovernancePage').then((module) => ({ default: module.ModelGovernancePage })),
);
const OperationsPage = lazy(() =>
  import('../pages/dashboard/OperationsPage').then((module) => ({ default: module.OperationsPage })),
);
const PilotReadinessPage = lazy(() =>
  import('../pages/dashboard/PilotReadinessPage').then((module) => ({ default: module.PilotReadinessPage })),
);
const SubscriptionPage = lazy(() =>
  import('../pages/dashboard/SubscriptionPage').then((module) => ({ default: module.SubscriptionPage })),
);
const ClientSatisfactionPage = lazy(() =>
  import('../pages/dashboard/ClientSatisfactionPage').then((module) => ({ default: module.ClientSatisfactionPage })),
);
const ModulePage = lazy(() => import('../pages/dashboard/ModulePage').then((module) => ({ default: module.ModulePage })));
const BusinessHealthPage = lazy(() =>
  import('../pages/dashboard/decisionos/BusinessHealthPage').then((module) => ({ default: module.BusinessHealthPage })),
);
const RiskDriversPage = lazy(() =>
  import('../pages/dashboard/decisionos/RiskDriversPage').then((module) => ({ default: module.RiskDriversPage })),
);
const ShockSimulatorPage = lazy(() =>
  import('../pages/dashboard/decisionos/ShockSimulatorPage').then((module) => ({ default: module.ShockSimulatorPage })),
);
const DecisionScenariosPage = lazy(() =>
  import('../pages/dashboard/decisionos/DecisionScenariosPage').then((module) => ({
    default: module.DecisionScenariosPage,
  })),
);
const AskResilyticsPage = lazy(() =>
  import('../pages/dashboard/decisionos/AskResilyticsPage').then((module) => ({ default: module.AskResilyticsPage })),
);
const OnboardingPage = lazy(() =>
  import('../pages/dashboard/OnboardingPage').then((module) => ({ default: module.OnboardingPage })),
);
const ActivationPage = lazy(() =>
  import('../pages/dashboard/ActivationPage').then((module) => ({ default: module.ActivationPage })),
);
const SettingsPage = lazy(() =>
  import('../pages/dashboard/SettingsPage').then((module) => ({ default: module.SettingsPage })),
);

function LazyContent({ children }: { children: ReactNode }) {
  return (
    <Suspense fallback={<StateBlock title="Loading view" description="Rendering workspace." />}>
      {children}
    </Suspense>
  );
}

function ProtectedRoute() {
  const { isAuthenticated, isLoading } = useAuth();

  if (isLoading) {
    return <StateBlock title="Restoring session" description="Validating access token." />;
  }

  if (!isAuthenticated) {
    return <Navigate to="/login" replace />;
  }

  return <Outlet />;
}

function RequireAnalystToolsRoute() {
  const location = useLocation();
  const { user } = useAuth();
  const accessPolicy = buildAccessPolicy(user?.role);

  if (!accessPolicy.canAccessAnalystTools) {
    return <Navigate to="/dashboard" replace state={{ from: location.pathname }} />;
  }

  return <Outlet />;
}

function RequireAdminConsoleRoute() {
  const location = useLocation();
  const { user } = useAuth();
  const accessPolicy = buildAccessPolicy(user?.role);

  if (!accessPolicy.canAccessAdministration) {
    return <Navigate to="/dashboard" replace state={{ from: location.pathname }} />;
  }

  return <Outlet />;
}

function DashboardLayoutRoute() {
  return (
    <AppLayout>
      <Outlet />
    </AppLayout>
  );
}

function DashboardEntryRoute() {
  const workspaceStatus = useWorkspaceStatus();

  if (workspaceStatus.isLoading) {
    return <StateBlock title="Preparing workspace" description="Checking tenant dataset availability." />;
  }

  if (workspaceStatus.isError || !workspaceStatus.data) {
    return (
      <StateBlock
        title="Workspace status unavailable"
        description="The onboarding status check failed. Reload to continue."
        tone="danger"
      />
    );
  }

  const onboardingDestination = resolveWorkspaceRoute(
    workspaceStatus.data.onboarding_destination,
    '/dashboard/onboarding',
  );
  const dashboardDestination = resolveWorkspaceRoute(
    workspaceStatus.data.recommended_route || workspaceStatus.data.decision_os_destination,
    workspaceStatus.data.has_data ? '/dashboard/business-health' : onboardingDestination,
  );

  if (!workspaceStatus.data.has_data) {
    return <Navigate to={onboardingDestination} replace />;
  }

  return <Navigate to={dashboardDestination} replace />;
}

function RequireWorkspaceDataRoute() {
  const location = useLocation();
  const workspaceStatus = useWorkspaceStatus();

  if (workspaceStatus.isLoading) {
    return <StateBlock title="Preparing workspace" description="Checking tenant dataset availability." />;
  }

  if (workspaceStatus.isError || !workspaceStatus.data) {
    return (
      <StateBlock
        title="Workspace status unavailable"
        description="The onboarding status check failed. Reload to continue."
        tone="danger"
      />
    );
  }

  const onboardingDestination = resolveWorkspaceRoute(
    workspaceStatus.data.onboarding_destination,
    '/dashboard/onboarding',
  );

  if (!workspaceStatus.data.has_data) {
    return <Navigate to={onboardingDestination} replace state={{ from: location.pathname }} />;
  }

  return <Outlet />;
}

export function AppRouter() {
  return (
    <Routes>
      <Route
        path="/login"
        element={
          <LazyContent>
            <LoginPage />
          </LazyContent>
        }
      />

      <Route
        path="/register"
        element={
          <LazyContent>
            <RegisterPage />
          </LazyContent>
        }
      />

      <Route element={<ProtectedRoute />}>
        <Route path="/dashboard" element={<DashboardLayoutRoute />}>
          <Route index element={<DashboardEntryRoute />} />
          <Route
            path="onboarding"
            element={
              <LazyContent>
                <OnboardingPage />
              </LazyContent>
            }
          />
          <Route
            path="activation"
            element={
              <LazyContent>
                <ActivationPage />
              </LazyContent>
            }
          />
          <Route
            path="ask-resilytics"
            element={
              <LazyContent>
                <AskResilyticsPage />
              </LazyContent>
            }
          />
          <Route element={<RequireWorkspaceDataRoute />}>
            <Route
              path="business-health"
              element={
                <LazyContent>
                  <BusinessHealthPage />
                </LazyContent>
              }
            />
            <Route
              path="risk-drivers"
              element={
                <LazyContent>
                  <RiskDriversPage />
                </LazyContent>
              }
            />
            <Route
              path="shock-simulator"
              element={
                <LazyContent>
                  <ShockSimulatorPage />
                </LazyContent>
              }
            />
            <Route
              path="decision-scenarios"
              element={
                <LazyContent>
                  <DecisionScenariosPage />
                </LazyContent>
              }
            />
            <Route
              path="overview"
              element={
                <LazyContent>
                  <OverviewPage />
                </LazyContent>
              }
            />
            <Route
              path="reports"
              element={
                <LazyContent>
                  <ExecutiveReportsPage />
                </LazyContent>
              }
            />
            <Route
              path="summary"
              element={
                <LazyContent>
                  <ExecutiveSummaryPage />
                </LazyContent>
              }
            />
            <Route
              path="scenario-lab"
              element={
                <LazyContent>
                  <SimulationPage />
                </LazyContent>
              }
            />
            <Route element={<RequireAnalystToolsRoute />}>
              <Route
                path="decisions"
                element={
                  <LazyContent>
                    <DecisionsPage />
                  </LazyContent>
                }
              />
              <Route
                path="snapshot-history"
                element={
                  <LazyContent>
                    <SnapshotHistoryPage />
                  </LazyContent>
                }
              />
              <Route
                path="dataset-versions"
                element={
                  <LazyContent>
                    <DatasetVersionsPage />
                  </LazyContent>
                }
              />
              <Route
                path="drift-monitoring"
                element={
                  <LazyContent>
                    <ModulePage
                      title="Drift Monitoring"
                      subtitle="Distribution shift, alert posture, and historical drift evidence"
                      endpoint="drift"
                      executiveInterpretation="Drift Monitoring identifies structural shifts before they compound into operating surprises."
                    />
                  </LazyContent>
                }
              />
            </Route>
            <Route element={<RequireAdminConsoleRoute />}>
              <Route
                path="pilot-readiness"
                element={
                  <LazyContent>
                    <PilotReadinessPage />
                  </LazyContent>
                }
              />
              <Route
                path="alerts"
                element={
                  <LazyContent>
                    <AlertsPage />
                  </LazyContent>
                }
              />
              <Route
                path="model-governance"
                element={
                  <LazyContent>
                    <ModelGovernancePage />
                  </LazyContent>
                }
              />
              <Route
                path="operations"
                element={
                  <LazyContent>
                    <OperationsPage />
                  </LazyContent>
                }
              />
              <Route
                path="subscription"
                element={
                  <LazyContent>
                    <SubscriptionPage />
                  </LazyContent>
                }
              />
            </Route>
            <Route
              path="structural-risk"
              element={
                <LazyContent>
                  <ModulePage
                    title="Structural Risk"
                    subtitle="Risk decomposition, driver analysis, and analytical evidence"
                    endpoint="risk"
                    executiveInterpretation="Structural Risk decomposes fragility into operating, concentration, and growth pressure signals."
                  />
                </LazyContent>
              }
            />
          </Route>
          <Route element={<RequireAnalystToolsRoute />}>
            <Route
              path="data-upload"
              element={
                <LazyContent>
                  <DataUploadPage />
                </LazyContent>
              }
            />
          </Route>
          <Route
            path="client-satisfaction"
            element={
              <LazyContent>
                <ClientSatisfactionPage />
              </LazyContent>
            }
          />
          <Route
            path="settings"
            element={
              <LazyContent>
                <SettingsPage />
              </LazyContent>
            }
          />

          <Route path="executive-overview" element={<Navigate to="/dashboard/business-health" replace />} />
          <Route path="executive-reports" element={<Navigate to="/dashboard/reports" replace />} />
          <Route path="command-center" element={<Navigate to="/dashboard/business-health" replace />} />
          <Route path="command/executive-overview" element={<Navigate to="/dashboard/business-health" replace />} />
          <Route path="diagnosis/structural-risk" element={<Navigate to="/dashboard/risk-drivers" replace />} />
          <Route path="simulation/scenario-lab" element={<Navigate to="/dashboard/decision-scenarios" replace />} />
          <Route path="command/executive-reports" element={<Navigate to="/dashboard/reports" replace />} />
          <Route path="operations/agent" element={<Navigate to="/dashboard/ask-resilytics" replace />} />
          <Route path="*" element={<Navigate to="/dashboard" replace />} />
        </Route>
      </Route>

      <Route
        path="/"
        element={
          <LazyContent>
            <LandingPage />
          </LazyContent>
        }
      />
      <Route
        path="*"
        element={
          <LazyContent>
            <NotFoundPage />
          </LazyContent>
        }
      />
    </Routes>
  );
}
