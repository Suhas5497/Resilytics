import axios, { type AxiosError, type AxiosRequestConfig } from 'axios';

import type { ApiErrorPayload, AuthUser, LoginResponse, RegisterResponse } from '../types/models';

const DEFAULT_API_PORT = '8001';

function resolveApiBaseUrl(): string {
  const configured = (import.meta.env.VITE_API_BASE_URL as string | undefined)?.trim();
  if (configured) {
    if (typeof window !== 'undefined' && window.location?.hostname) {
      try {
        const parsed = new URL(configured);
        const configuredIsLoopback =
          parsed.hostname === 'localhost' ||
          parsed.hostname === '127.0.0.1' ||
          parsed.hostname === '0.0.0.0';
        const browserIsLoopback =
          window.location.hostname === 'localhost' || window.location.hostname === '127.0.0.1';

        if (configuredIsLoopback && !browserIsLoopback) {
          parsed.hostname = window.location.hostname;
          return parsed.toString().replace(/\/$/, '');
        }
      } catch {
        // Keep configured value as-is if parsing fails.
      }
    }
    return configured;
  }

  if (typeof window !== 'undefined' && window.location?.hostname) {
    return `${window.location.protocol}//${window.location.hostname}:${DEFAULT_API_PORT}`;
  }

  return `http://localhost:${DEFAULT_API_PORT}`;
}

const API_BASE_URL = resolveApiBaseUrl();
const TOKEN_STORAGE_KEY = 'resilytics_access_token';

export interface ApiError {
  status?: number;
  message: string;
  code?: string;
  traceId?: string;
  detail?: Record<string, unknown>;
}

const api = axios.create({
  baseURL: API_BASE_URL,
  timeout: 30_000,
});

function buildRequestId(): string {
  if (typeof globalThis !== 'undefined' && globalThis.crypto) {
    if (typeof globalThis.crypto.randomUUID === 'function') {
      return globalThis.crypto.randomUUID();
    }

    if (typeof globalThis.crypto.getRandomValues === 'function') {
      const bytes = new Uint8Array(16);
      globalThis.crypto.getRandomValues(bytes);
      return Array.from(bytes)
        .map((value) => value.toString(16).padStart(2, '0'))
        .join('');
    }
  }

  return `${Date.now().toString(16)}-${Math.random().toString(16).slice(2)}`;
}

api.interceptors.request.use((config) => {
  const token = getAccessToken();
  if (token) {
    config.headers = config.headers || {};
    config.headers.Authorization = `Bearer ${token}`;
  }
  config.headers = config.headers || {};
  config.headers['x-request-id'] = buildRequestId();
  return config;
});

function mapAxiosError(error: unknown): ApiError {
  const axiosError = error as AxiosError<ApiErrorPayload>;
  const status = axiosError.response?.status;
  const dataMessage = axiosError.response?.data?.detail || axiosError.response?.data?.message;

  if (typeof dataMessage === 'string' && dataMessage.trim()) {
    return { status, message: dataMessage };
  }

  if (dataMessage && typeof dataMessage === 'object') {
    const detail = dataMessage as Record<string, unknown>;
    const nestedError = detail.error && typeof detail.error === 'object' ? (detail.error as Record<string, unknown>) : null;
    const message =
      (typeof detail.message === 'string' && detail.message) ||
      (nestedError && typeof nestedError.message === 'string' ? nestedError.message : null) ||
      (nestedError && typeof nestedError.title === 'string' ? nestedError.title : null) ||
      'Request failed.';
    const code =
      (typeof detail.error_code === 'string' && detail.error_code) ||
      (nestedError && typeof nestedError.code === 'string' ? nestedError.code : undefined);
    const traceId =
      (typeof detail.trace_id === 'string' && detail.trace_id) ||
      (nestedError && typeof nestedError.trace_id === 'string' ? nestedError.trace_id : undefined);
    return {
      status,
      message,
      code,
      traceId,
      detail,
    };
  }

  if (axiosError.code === 'ECONNABORTED' || axiosError.message?.toLowerCase().includes('timeout')) {
    return {
      status,
      message: `The API server at ${API_BASE_URL} did not respond in time. Verify it is healthy and restart it if needed.`,
    };
  }

  if (axiosError.code === 'ERR_NETWORK') {
    return {
      status,
      message:
        'The frontend cannot reach the API server. Verify the backend is running and accessible from this browser.',
    };
  }

  if (axiosError.message) {
    return { status, message: axiosError.message };
  }

  return { status, message: 'Unexpected API error.' };
}

export function getApiBaseUrl(): string {
  return API_BASE_URL;
}

export function getAccessToken(): string | null {
  return localStorage.getItem(TOKEN_STORAGE_KEY);
}

export function setAccessToken(token: string): void {
  localStorage.setItem(TOKEN_STORAGE_KEY, token);
}

export function clearAccessToken(): void {
  localStorage.removeItem(TOKEN_STORAGE_KEY);
}

export async function login(email: string, password: string): Promise<LoginResponse> {
  try {
    const { data } = await api.post<LoginResponse>('/api/v1/auth/login-json', { email, password });
    return data;
  } catch (error) {
    throw mapAxiosError(error);
  }
}

export async function register(payload: {
  full_name: string;
  email: string;
  password: string;
  company_name: string;
  company_size?: string;
}): Promise<RegisterResponse> {
  try {
    const { data } = await api.post<RegisterResponse>('/api/v1/auth/register', payload);
    return data;
  } catch (error) {
    throw mapAxiosError(error);
  }
}

export async function demoLogin(): Promise<LoginResponse> {
  try {
    const { data } = await api.post<LoginResponse>('/api/v1/auth/demo-login');
    return data;
  } catch (error) {
    throw mapAxiosError(error);
  }
}

export async function getCurrentUser(): Promise<AuthUser> {
  try {
    const { data } = await api.get<AuthUser>('/api/v1/auth/me');
    return data;
  } catch (error) {
    throw mapAxiosError(error);
  }
}

type DashboardQueryValue = string | number | boolean | null | undefined;

export async function getDashboardSection<T>(
  section: string,
  params?: Record<string, DashboardQueryValue>,
): Promise<T> {
  try {
    const { data } = await api.get<T>(`/api/v1/dashboard/${section}`, { params });
    return data;
  } catch (error) {
    throw mapAxiosError(error);
  }
}

export async function postDashboardSubscription(
  payload: { subscription_plan: string; subscription_status: string },
  internalApiKey: string,
): Promise<Record<string, unknown>> {
  try {
    const { data } = await api.post('/api/v1/dashboard/subscription', payload, {
      headers: buildInternalHeaders(internalApiKey),
    });
    return data as Record<string, unknown>;
  } catch (error) {
    throw mapAxiosError(error);
  }
}

export async function request<T>(path: string, config?: AxiosRequestConfig): Promise<T> {
  try {
    const { data } = await api.request<T>({
      url: path,
      method: config?.method || 'GET',
      ...config,
    });
    return data;
  } catch (error) {
    throw mapAxiosError(error);
  }
}

export function buildInternalHeaders(internalApiKey?: string): Record<string, string> {
  if (!internalApiKey) {
    return {};
  }
  return { 'x-internal-api-key': internalApiKey };
}

export function isApiError(error: unknown): error is ApiError {
  return typeof error === 'object' && error !== null && 'message' in error;
}
