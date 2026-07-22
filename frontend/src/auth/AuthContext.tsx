/* eslint-disable react-refresh/only-export-components */
import {
  createContext,
  useCallback,
  useContext,
  useEffect,
  useMemo,
  useState,
  type PropsWithChildren,
} from 'react';

import type { AuthUser } from '../types/models';
import {
  clearAccessToken,
  demoLogin as apiDemoLogin,
  getAccessToken,
  getCurrentUser,
  isApiError,
  login as apiLogin,
  register as apiRegister,
  SESSION_EXPIRED_EVENT,
  setAccessToken,
} from '../lib/api';

interface AuthContextValue {
  user: AuthUser | null;
  isLoading: boolean;
  isAuthenticated: boolean;
  error: string | null;
  login: (email: string, password: string) => Promise<void>;
  loginToDemo: () => Promise<void>;
  register: (payload: { full_name: string; email: string; password: string; company_name: string; company_size?: string }) => Promise<void>;
  logout: () => void;
  refreshUser: () => Promise<void>;
}

const AuthContext = createContext<AuthContextValue | undefined>(undefined);

export function AuthProvider({ children }: PropsWithChildren) {
  const [user, setUser] = useState<AuthUser | null>(null);
  const [isLoading, setIsLoading] = useState<boolean>(true);
  const [error, setError] = useState<string | null>(null);

  const refreshUser = useCallback(async () => {
    const token = getAccessToken();
    if (!token) {
      setUser(null);
      setIsLoading(false);
      return;
    }

    try {
      const me = await getCurrentUser();
      setUser(me);
      setError(null);
    } catch (authError) {
      clearAccessToken();
      setUser(null);
      setError(isApiError(authError) ? authError.message : 'Session expired.');
    } finally {
      setIsLoading(false);
    }
  }, []);

  useEffect(() => {
    void refreshUser();
  }, [refreshUser]);

  // The api layer clears the token and fires this event when an authenticated
  // request returns 401 (expired JWT). Resetting the user here lets the route
  // guards redirect to the login page cleanly instead of leaving the app in a
  // half-authenticated state where every request fails.
  useEffect(() => {
    const handleSessionExpired = () => {
      setUser(null);
      setError('Your session has expired. Please sign in again.');
    };
    window.addEventListener(SESSION_EXPIRED_EVENT, handleSessionExpired);
    return () => window.removeEventListener(SESSION_EXPIRED_EVENT, handleSessionExpired);
  }, []);

  const completeLogin = useCallback(async (accessToken: string) => {
    setAccessToken(accessToken);
    const me = await getCurrentUser();
    setUser(me);
  }, []);

  const login = useCallback(async (email: string, password: string) => {
    setIsLoading(true);
    setError(null);
    try {
      const response = await apiLogin(email, password);
      await completeLogin(response.access_token);
    } catch (authError) {
      clearAccessToken();
      setUser(null);
      setError(isApiError(authError) ? authError.message : 'Login failed.');
      throw authError;
    } finally {
      setIsLoading(false);
    }
  }, [completeLogin]);

  const register = useCallback(async (payload: { full_name: string; email: string; password: string; company_name: string; company_size?: string }) => {
    setIsLoading(true);
    setError(null);
    try {
      const response = await apiRegister(payload);
      await completeLogin(response.access_token);
    } catch (authError) {
      clearAccessToken();
      setUser(null);
      setError(isApiError(authError) ? authError.message : 'Registration failed.');
      throw authError;
    } finally {
      setIsLoading(false);
    }
  }, [completeLogin]);

  const loginToDemo = useCallback(async () => {
    setIsLoading(true);
    setError(null);
    try {
      const response = await apiDemoLogin();
      await completeLogin(response.access_token);
    } catch (authError) {
      clearAccessToken();
      setUser(null);
      setError(isApiError(authError) ? authError.message : 'Demo access is unavailable.');
      throw authError;
    } finally {
      setIsLoading(false);
    }
  }, [completeLogin]);

  const logout = useCallback(() => {
    clearAccessToken();
    setUser(null);
    setError(null);
  }, []);

  const contextValue = useMemo<AuthContextValue>(
    () => ({
      user,
      isLoading,
      isAuthenticated: Boolean(user),
      error,
      login,
      loginToDemo,
      register,
      logout,
      refreshUser,
    }),
    [user, isLoading, error, login, loginToDemo, register, logout, refreshUser],
  );

  return <AuthContext.Provider value={contextValue}>{children}</AuthContext.Provider>;
}

export function useAuth(): AuthContextValue {
  const context = useContext(AuthContext);
  if (!context) {
    throw new Error('useAuth must be used inside AuthProvider');
  }
  return context;
}
