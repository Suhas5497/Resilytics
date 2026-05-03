export function resolveWorkspaceRoute(path: string | null | undefined, fallback: string): string {
  const candidate = String(path || '').trim();
  if (!candidate.startsWith('/')) {
    return fallback;
  }
  if (candidate === '/login' || candidate.startsWith('/dashboard')) {
    return candidate;
  }
  return fallback;
}
