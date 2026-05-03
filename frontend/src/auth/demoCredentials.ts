export function isDemoWorkspaceEnabled(): boolean {
  return String(import.meta.env.VITE_DEMO_MODE || 'false').trim().toLowerCase() === 'true';
}

export function shouldShowDemoCredentials(): boolean {
  return String(import.meta.env.VITE_DEMO_SHOW_CREDENTIALS || 'false').trim().toLowerCase() === 'true';
}

export function getDemoCredentialHint(): string {
  return String(import.meta.env.VITE_DEMO_CREDENTIAL_HINT || '').trim();
}
