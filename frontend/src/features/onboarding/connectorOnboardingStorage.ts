const CONNECTOR_ONBOARDING_STORAGE_KEY = 'resilytics_connector_onboarding_state';

interface StoredConnectorOnboardingState {
  connectorId: number;
  connectorType: string;
}

export function saveConnectorOnboardingState(connectorId: number, connectorType: string): void {
  if (typeof window === 'undefined') {
    return;
  }
  window.sessionStorage.setItem(
    CONNECTOR_ONBOARDING_STORAGE_KEY,
    JSON.stringify({
      connectorId,
      connectorType,
    } satisfies StoredConnectorOnboardingState),
  );
}

export function readConnectorOnboardingState(): StoredConnectorOnboardingState | null {
  if (typeof window === 'undefined') {
    return null;
  }
  const raw = window.sessionStorage.getItem(CONNECTOR_ONBOARDING_STORAGE_KEY);
  if (!raw) {
    return null;
  }
  try {
    const parsed = JSON.parse(raw) as StoredConnectorOnboardingState;
    if (!parsed?.connectorId || !parsed?.connectorType) {
      clearConnectorOnboardingState();
      return null;
    }
    return parsed;
  } catch {
    clearConnectorOnboardingState();
    return null;
  }
}

export function clearConnectorOnboardingState(): void {
  if (typeof window === 'undefined') {
    return;
  }
  window.sessionStorage.removeItem(CONNECTOR_ONBOARDING_STORAGE_KEY);
}
