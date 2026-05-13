import { memo, type CSSProperties, type ReactNode } from 'react';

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
    confidence_level?: string | null;
    confidence?: { label?: string | null } | null;
    provenance?: { data_coverage_days?: number | null } | null;
    data_coverage?: { days?: number | null } | null;
    [key: string]: unknown;
  };
  onFollowUp?: (question: string) => void;
}

function renderBold(text: string): ReactNode {
  return text.split(/(\*\*[^*]+\*\*)/g).map((part, i) =>
    part.startsWith('**') && part.endsWith('**')
      ? <strong key={i} style={{ fontWeight: 600, color: '#f1f5f9' }}>{part.slice(2, -2)}</strong>
      : part,
  );
}

function renderDataTable(data_table: DataTable | string | null | undefined): ReactNode {
  if (!data_table) return null;

  if (typeof data_table === 'object' && 'columns' in data_table) {
    const { columns, rows } = data_table;
    if (!rows.length) return null;
    return (
      <div style={{ overflowX: 'auto', borderRadius: '8px', border: '1px solid #1e2433' }}>
        <table style={{ width: '100%', borderCollapse: 'collapse', fontFamily: 'ui-monospace, monospace', fontSize: '13px' }}>
          <thead>
            <tr style={{ borderBottom: '1px solid #1e2433', background: '#0f1117' }}>
              {columns.map((col) => (
                <th
                  key={col}
                  style={{ padding: '8px 16px', textAlign: 'left', color: '#4a5568', fontSize: '11px', fontWeight: 600, textTransform: 'uppercase', letterSpacing: '0.1em', whiteSpace: 'nowrap' } as CSSProperties}
                >
                  {col}
                </th>
              ))}
            </tr>
          </thead>
          <tbody>
            {rows.map((row, i) => (
              <tr key={i} style={{ borderBottom: i < rows.length - 1 ? '1px solid #161b27' : 'none' }}>
                {columns.map((col, ci) => (
                  <td
                    key={col}
                    style={{ padding: '8px 16px', color: ci === 0 ? '#e2e8f0' : '#94a3b8', fontWeight: ci === 0 ? 500 : 400, whiteSpace: 'nowrap' } as CSSProperties}
                  >
                    {row[col] ?? '—'}
                  </td>
                ))}
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    );
  }

  return (
    <div style={{ background: '#0f1117', borderRadius: '8px', padding: '12px 16px', fontFamily: 'ui-monospace, monospace', fontSize: '13px', color: '#94a3b8', whiteSpace: 'pre', overflowX: 'auto', lineHeight: '1.8' }}>
      {String(data_table)}
    </div>
  );
}

export const CopilotResponseCard = memo(function CopilotResponseCard({ response, onFollowUp }: CopilotResponseProps) {
  const { message, data_table, action, follow_up } = response;
  const confidence = response.confidence?.label || response.confidence_level;
  const coverageDays = response.provenance?.data_coverage_days ?? response.data_coverage?.days ?? null;

  return (
    <div style={{ display: 'flex', flexDirection: 'column', gap: '12px', padding: '16px', background: '#1a1d27', borderRadius: '12px', border: '1px solid #1e2433' }}>

      {message && (
        <div style={{ color: '#e2e8f0', fontSize: '14px', lineHeight: '1.7', whiteSpace: 'pre-line' }}>
          {renderBold(message)}
        </div>
      )}

      {renderDataTable(data_table)}

      {action && (
        <div style={{ borderLeft: '3px solid #10b981', background: '#0d2d1f', padding: '10px 14px', borderRadius: '0 8px 8px 0', color: '#10b981', fontSize: '13px', lineHeight: '1.5' }}>
          → {renderBold(action)}
        </div>
      )}

      {follow_up && onFollowUp && (
        <FollowUpButton question={follow_up} onFollowUp={onFollowUp} />
      )}

      {(confidence || coverageDays != null) && (
        <div style={{ fontSize: '11px', color: '#4a5568', display: 'flex', gap: '12px', paddingTop: '4px', borderTop: '1px solid #1e2433' }}>
          {confidence && <span>Confidence: {confidence}</span>}
          {coverageDays != null && <span>{coverageDays} days data</span>}
        </div>
      )}
    </div>
  );
});

function FollowUpButton({ question, onFollowUp }: { question: string; onFollowUp: (q: string) => void }) {
  return (
    <button
      type="button"
      onClick={() => onFollowUp(question)}
      style={{ alignSelf: 'flex-start', background: 'transparent', border: '1px solid #2a2d3a', color: '#888', padding: '6px 14px', borderRadius: '20px', fontSize: '12px', cursor: 'pointer', transition: 'all 0.2s' }}
      onMouseEnter={(e) => { (e.currentTarget as HTMLButtonElement).style.borderColor = '#10b981'; (e.currentTarget as HTMLButtonElement).style.color = '#10b981'; }}
      onMouseLeave={(e) => { (e.currentTarget as HTMLButtonElement).style.borderColor = '#2a2d3a'; (e.currentTarget as HTMLButtonElement).style.color = '#888'; }}
    >
      Ask: {question}
    </button>
  );
}
