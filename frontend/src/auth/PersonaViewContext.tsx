/* eslint-disable react-refresh/only-export-components */
import { createContext, useContext, useEffect, useMemo, useState, type ReactNode } from 'react';

import { availablePersonaViews, resolvePersonaView, resolveProductPersona, type ProductPersona } from './access';
import { useAuth } from './AuthContext';

const STORAGE_KEY = 'resilytics.persona_view';

interface PersonaViewContextValue {
  actualPersona: ProductPersona;
  viewPersona: ProductPersona;
  availableViews: ProductPersona[];
  setViewPersona: (persona: ProductPersona) => void;
  canSwitchPersona: boolean;
}

const PersonaViewContext = createContext<PersonaViewContextValue | undefined>(undefined);

function loadStoredPersona(): ProductPersona | null {
  if (typeof window === 'undefined') {
    return null;
  }

  const value = window.localStorage.getItem(STORAGE_KEY);
  if (value === 'executive' || value === 'analyst' || value === 'admin') {
    return value;
  }

  return null;
}

export function PersonaViewProvider({ children }: { children: ReactNode }) {
  const { user } = useAuth();
  const [preferredPersona, setPreferredPersona] = useState<ProductPersona | null>(() => loadStoredPersona());

  const actualPersona = useMemo(() => resolveProductPersona(user?.role), [user?.role]);
  const availableViews = useMemo(() => availablePersonaViews(user?.role), [user?.role]);
  const viewPersona = useMemo(
    () => resolvePersonaView(user?.role, preferredPersona),
    [preferredPersona, user?.role],
  );

  useEffect(() => {
    if (typeof window === 'undefined') {
      return;
    }

    window.localStorage.setItem(STORAGE_KEY, viewPersona);
  }, [viewPersona]);

  const value = useMemo<PersonaViewContextValue>(
    () => ({
      actualPersona,
      viewPersona,
      availableViews,
      setViewPersona: (persona) => setPreferredPersona(persona),
      canSwitchPersona: availableViews.length > 1,
    }),
    [actualPersona, availableViews, viewPersona],
  );

  return <PersonaViewContext.Provider value={value}>{children}</PersonaViewContext.Provider>;
}

export function usePersonaView() {
  const context = useContext(PersonaViewContext);
  if (!context) {
    throw new Error('usePersonaView must be used within PersonaViewProvider');
  }
  return context;
}
