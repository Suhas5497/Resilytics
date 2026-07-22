import { StrictMode } from 'react';
import { createRoot } from 'react-dom/client';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { BrowserRouter } from 'react-router-dom';

import { IntelligenceProvider } from './app/IntelligenceContext';
import { AppRouter } from './app/AppRouter';
import { AuthProvider } from './auth/AuthContext';
import { PersonaViewProvider } from './auth/PersonaViewContext';
import { ErrorBoundary } from './components/common/ErrorBoundary';
import './index.css';

const queryClient = new QueryClient({
  defaultOptions: {
    queries: {
      staleTime: 60_000,
      refetchOnWindowFocus: false,
      retry: 1,
    },
    mutations: {
      retry: 0,
    },
  },
});

createRoot(document.getElementById('root')!).render(
  <StrictMode>
    <QueryClientProvider client={queryClient}>
      <AuthProvider>
        <PersonaViewProvider>
          <IntelligenceProvider>
            <BrowserRouter>
              <ErrorBoundary scopeLabel="Resilytics">
                <AppRouter />
              </ErrorBoundary>
            </BrowserRouter>
          </IntelligenceProvider>
        </PersonaViewProvider>
      </AuthProvider>
    </QueryClientProvider>
  </StrictMode>,
);
