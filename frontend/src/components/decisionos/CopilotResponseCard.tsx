import { memo } from 'react';

interface DataTable {
  columns: string[];
  rows: Record<string, string>[];
}

interface CopilotResponseProps {
  response: {
    message?: string | null;
    data_table?: DataTable | string | null;
    action?: string | null;
    follow_up?: string | null;
    key_finding?: string | null;
    recommended_decision?: string | Record<string, unknown> | null;
    follow_up_questions?: string[] | null;
    // String form carries the legacy "Name:x;Revenue:y|..." table encoding;
    // object form is the async-run contract ({result_url, status_url}) and is
    // rendered elsewhere, so the card must accept both without stringifying.
    expected_outcome?: string | Record<string, unknown> | null;
    confidence?: { label?: string | null } | string | null;
    confidence_level?: string | null;
    provenance?: { data_coverage_days?: number | null } | null;
    data_coverage?: { days?: number | null } | null;
  };
  onFollowUp?: (question: string) => void;
}

function formatExpectedOutcome(raw: string): string {
  if (!raw) return '';
  return raw
    .split('|')
    .slice(0, 5)
    .map((item) => {
      const parts = item.split(';');
      const name = parts[0]?.split(':')?.[1]?.trim();
      const rev = parseFloat(parts[1]?.split(':')?.[1] || '0');
      const pct = parseFloat(
        parts.find((p) => p.includes('Percent'))?.split(':')?.[1] || '0',
      );
      if (!name || !rev) return null;
      const lakhs = (rev / 100000).toFixed(1);
      return `${name}  ₹${lakhs}L  (${pct.toFixed(1)}%)`;
    })
    .filter(Boolean)
    .join('\n');
}

function tableToText(dt: DataTable): string {
  if (!dt.columns.length || !dt.rows.length) return '';
  const colWidths = dt.columns.map((col) =>
    Math.max(col.length, ...dt.rows.map((r) => String(r[col] ?? '').length)),
  );
  const header = dt.columns.map((col, i) => col.padEnd(colWidths[i])).join('  ');
  const sep = colWidths.map((w) => '-'.repeat(w)).join('  ');
  const rows = dt.rows.map((row) =>
    dt.columns.map((col, i) => String(row[col] ?? '—').padEnd(colWidths[i])).join('  '),
  );
  return [header, sep, ...rows].join('\n');
}

function resolveDataTable(raw: DataTable | string | null | undefined): string {
  if (!raw) return '';
  if (typeof raw === 'string') return raw;
  if (typeof raw === 'object' && 'columns' in raw) return tableToText(raw);
  return '';
}

function resolveAction(raw: unknown): string {
  if (!raw) return '';
  if (typeof raw === 'string') return raw;
  if (typeof raw === 'object' && raw !== null) {
    const obj = raw as Record<string, unknown>;
    return String(obj.primary || obj.recommendation || JSON.stringify(raw));
  }
  return '';
}

function normalize(r: CopilotResponseProps['response']) {
  const message = r.message || r.key_finding || '';
  const dataTableText =
    resolveDataTable(r.data_table) ||
    // Only the legacy string encoding is table-formattable; object-valued
    // expected_outcome (async run URLs) must not be coerced to "[object Object]".
    formatExpectedOutcome(typeof r.expected_outcome === 'string' ? r.expected_outcome : '');
  const action =
    r.action ||
    resolveAction(r.recommended_decision);
  const follow_up =
    r.follow_up ||
    (Array.isArray(r.follow_up_questions) && r.follow_up_questions.length
      ? r.follow_up_questions[0]
      : 'What should I do this week?');
  const confidenceLabel =
    typeof r.confidence === 'object' && r.confidence !== null
      ? r.confidence.label || ''
      : typeof r.confidence === 'string'
        ? r.confidence
        : r.confidence_level || 'high';
  const coverageDays =
    r.provenance?.data_coverage_days ?? r.data_coverage?.days ?? 365;
  return {
    message: String(message || '').trim(),
    data_table: String(dataTableText || '').trim(),
    action: String(action || '').trim(),
    follow_up: String(follow_up || '').trim(),
    meta: { confidence: confidenceLabel, coverage_days: coverageDays },
  };
}

export const CopilotResponseCard = memo(function CopilotResponseCard({
  response,
  onFollowUp,
}: CopilotResponseProps) {
  const r = normalize(response);

  return (
    <div style={{ display: 'flex', flexDirection: 'column', gap: '10px', maxWidth: '640px' }}>
      {r.message && (
        <p
          style={{
            color: '#e2e8f0',
            fontSize: '14px',
            lineHeight: '1.7',
            margin: 0,
            whiteSpace: 'pre-line',
          }}
        >
          {r.message}
        </p>
      )}

      {r.data_table && (
        <pre
          style={{
            background: '#0f1117',
            border: '1px solid #2a2d3a',
            borderRadius: '8px',
            padding: '12px 16px',
            fontFamily: 'ui-monospace, monospace',
            fontSize: '13px',
            color: '#94a3b8',
            margin: 0,
            overflowX: 'auto',
            lineHeight: '1.8',
          }}
        >
          {r.data_table}
        </pre>
      )}

      {r.action && (
        <div
          style={{
            borderLeft: '3px solid #10b981',
            background: 'rgba(16,185,129,0.08)',
            padding: '8px 14px',
            borderRadius: '0 8px 8px 0',
            color: '#10b981',
            fontSize: '13px',
          }}
        >
          → {r.action}
        </div>
      )}

      {r.follow_up && (
        <button
          type="button"
          onClick={() => onFollowUp?.(r.follow_up)}
          style={{
            alignSelf: 'flex-start',
            background: 'transparent',
            border: '1px solid #2a2d3a',
            color: '#6b7280',
            padding: '5px 14px',
            borderRadius: '20px',
            fontSize: '12px',
            cursor: 'pointer',
          }}
        >
          Ask: {r.follow_up}
        </button>
      )}

      {r.meta && (
        <div
          style={{
            fontSize: '11px',
            color: '#374151',
            display: 'flex',
            gap: '12px',
          }}
        >
          <span>{r.meta.confidence} confidence</span>
          <span>{r.meta.coverage_days}d data</span>
        </div>
      )}
    </div>
  );
});
