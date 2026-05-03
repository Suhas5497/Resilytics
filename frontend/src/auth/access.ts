export type ProductPersona = 'executive' | 'analyst' | 'admin';

export interface AccessPolicy {
  persona: ProductPersona;
  demoMode: boolean;
  canAccessAnalystTools: boolean;
  canAccessAdministration: boolean;
}

const ADMIN_ROLES = new Set(['admin', 'owner']);
const ANALYST_ROLES = new Set(['analyst', 'data_analyst', 'finance_analyst', 'strategy_analyst']);

export function isDemoModeEnabled(): boolean {
  return String(import.meta.env.VITE_DEMO_MODE || 'false').trim().toLowerCase() === 'true';
}

export function resolveProductPersona(role?: string | null): ProductPersona {
  const normalized = String(role || '').trim().toLowerCase();
  if (ADMIN_ROLES.has(normalized)) {
    return 'admin';
  }
  if (ANALYST_ROLES.has(normalized)) {
    return 'analyst';
  }
  return 'executive';
}

export function buildAccessPolicy(role?: string | null): AccessPolicy {
  const persona = resolveProductPersona(role);
  const demoMode = isDemoModeEnabled();

  return {
    persona,
    demoMode,
    canAccessAnalystTools: !demoMode && (persona === 'analyst' || persona === 'admin'),
    canAccessAdministration: !demoMode && persona === 'admin',
  };
}

export function availablePersonaViews(role?: string | null): ProductPersona[] {
  const persona = resolveProductPersona(role);
  const demoMode = isDemoModeEnabled();

  if (demoMode) {
    return ['executive'];
  }

  if (persona === 'admin') {
    return ['admin', 'analyst', 'executive'];
  }

  if (persona === 'analyst') {
    return ['analyst', 'executive'];
  }

  return ['executive'];
}

export function resolvePersonaView(role?: string | null, preferredPersona?: ProductPersona | null): ProductPersona {
  const available = availablePersonaViews(role);
  if (preferredPersona && available.includes(preferredPersona)) {
    return preferredPersona;
  }
  return available[0];
}

export function personaLabel(persona: ProductPersona): string {
  switch (persona) {
    case 'admin':
      return 'Admin';
    case 'analyst':
      return 'Analyst';
    default:
      return 'Executive';
  }
}
