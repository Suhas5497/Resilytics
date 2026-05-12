export type UserRole = 'admin' | 'user' | string;

export interface AuthUser {
  id: string;
  email: string;
  full_name?: string | null;
  company_id: number;
  role: UserRole;
}

export interface LoginResponse {
  access_token: string;
  token_type: string;
}

export interface RegisterResponse {
  access_token: string;
  token_type: string;
  user_id: number;
  email: string;
  full_name?: string | null;
  company_id: number;
  role: string;
}

export interface ApiErrorPayload {
  detail?: string | Record<string, unknown>;
  message?: string;
}

export interface StatItem {
  label: string;
  value: string;
  delta?: string;
  trend?: 'up' | 'down' | 'neutral';
}

export interface OperationAction {
  key: string;
  label: string;
  description: string;
  method: 'GET' | 'POST';
  endpoint: string;
  requiresInternalKey?: boolean;
  body?: Record<string, unknown>;
}
