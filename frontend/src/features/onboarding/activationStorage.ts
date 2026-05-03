import type { OnboardingUploadResponse } from './hooks';

const ACTIVATION_STORAGE_KEY = 'resilytics_last_activation_payload';
const MAX_AGE_MS = 30 * 60 * 1000;

interface StoredActivationPayload {
  storedAt: number;
  payload: OnboardingUploadResponse;
}

export function saveActivationPayload(payload: OnboardingUploadResponse): void {
  if (typeof window === 'undefined') {
    return;
  }
  const envelope: StoredActivationPayload = {
    storedAt: Date.now(),
    payload,
  };
  window.sessionStorage.setItem(ACTIVATION_STORAGE_KEY, JSON.stringify(envelope));
}

export function readActivationPayload(): OnboardingUploadResponse | null {
  if (typeof window === 'undefined') {
    return null;
  }
  const raw = window.sessionStorage.getItem(ACTIVATION_STORAGE_KEY);
  if (!raw) {
    return null;
  }
  try {
    const parsed = JSON.parse(raw) as StoredActivationPayload;
    if (!parsed?.storedAt || !parsed.payload) {
      clearActivationPayload();
      return null;
    }
    if (Date.now() - parsed.storedAt > MAX_AGE_MS) {
      clearActivationPayload();
      return null;
    }
    return parsed.payload;
  } catch {
    clearActivationPayload();
    return null;
  }
}

export function clearActivationPayload(): void {
  if (typeof window === 'undefined') {
    return;
  }
  window.sessionStorage.removeItem(ACTIVATION_STORAGE_KEY);
}
