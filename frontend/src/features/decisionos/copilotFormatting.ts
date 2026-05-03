const TOKEN_OVERRIDES: Record<string, string> = {
  api: 'API',
  ci: 'CI',
  kpi: 'KPI',
  llm: 'LLM',
  pct: 'Pct',
  rdi: 'RDI',
  rrs: 'RRS',
  sku: 'SKU',
};

function formatToken(token: string): string {
  const lower = token.toLowerCase();
  if (TOKEN_OVERRIDES[lower]) {
    return TOKEN_OVERRIDES[lower];
  }
  if (/^\d+$/.test(token)) {
    return token;
  }
  return token.charAt(0).toUpperCase() + token.slice(1).toLowerCase();
}

function humanizeCompositeToken(token: string): string {
  return token
    .split(/[_-]+/)
    .filter(Boolean)
    .map((part) => formatToken(part))
    .join(' ');
}

function shouldHumanizeCompositeToken(token: string): boolean {
  if (token.includes('_')) {
    return true;
  }
  if (token.includes('-')) {
    const parts = token.split('-').filter(Boolean);
    return parts.some((part) => Object.prototype.hasOwnProperty.call(TOKEN_OVERRIDES, part.toLowerCase()));
  }
  return false;
}

export function humanizeMetricLabel(value: string): string {
  return value
    .split(/[\s_-]+/)
    .filter(Boolean)
    .map((token) => formatToken(token))
    .join(' ');
}

export function prettifyAssistantText(value: string): string {
  return value.replace(/\b[a-z0-9]+(?:[_-][a-z0-9]+)+\b/gi, (token) => (
    shouldHumanizeCompositeToken(token) ? humanizeCompositeToken(token) : token
  ));
}

export function cleanAssistantDrivers(drivers: string[] | undefined): string[] {
  if (!drivers?.length) {
    return [];
  }

  const seen = new Set<string>();
  const cleaned: string[] = [];
  for (const rawDriver of drivers) {
    const candidate = prettifyAssistantText(String(rawDriver || '').trim()).replace(/\s+/g, ' ');
    if (!candidate) {
      continue;
    }

    const dedupeKey = candidate.replace(/\s*\([^)]*\)\s*$/, '').toLowerCase();
    if (seen.has(dedupeKey)) {
      continue;
    }

    seen.add(dedupeKey);
    cleaned.push(candidate);
  }

  return cleaned;
}

export function formatAssistantDate(value: string | null | undefined): string {
  const normalized = String(value || '').trim();
  if (!normalized) {
    return 'n/a';
  }
  const match = normalized.match(/^\d{4}-\d{2}-\d{2}/);
  return match ? match[0] : normalized;
}
