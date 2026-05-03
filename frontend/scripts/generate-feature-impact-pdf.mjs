import fs from 'node:fs';
import path from 'node:path';
import { jsPDF } from 'jspdf';

const pdf = new jsPDF({ unit: 'mm', format: 'a4' });
const pageHeight = pdf.internal.pageSize.getHeight();
const margin = 14;
const contentWidth = pdf.internal.pageSize.getWidth() - margin * 2;

let y = margin;

const features = [
  {
    name: 'Conversational AI assistant with intent routing',
    added:
      'Rule-based NLP intent classifier for greeting, analytics summary, risk analysis, forecasting, policy, drift, operations, RDI explain, and visualization requests.',
    impact:
      'Users ask normal language questions and get mapped to the right analytics workflow without manual dashboard navigation.',
  },
  {
    name: 'Tenant-aware analytics tool orchestration',
    added:
      'Assistant executes existing platform tools (overview, monthly trend, risk decomposition, drift detect, forecast, policy preview, recent decisions, ingestion status).',
    impact:
      'Decisions are grounded in current client data, not generic chat output.',
  },
  {
    name: 'Chat memory and conversation history',
    added:
      'Per-user/per-company conversation storage with message retrieval and continuation across sessions.',
    impact:
      'Decision context is preserved, so follow-up questions remain consistent and reduce repeated explanation.',
  },
  {
    name: 'Chart generation from chat prompts',
    added:
      'Assistant produces structured visualization payloads for line, bar, area, pie, scatter, and heatmap, rendered directly in the UI.',
    impact:
      'Executives can move from text to visual evidence immediately, improving speed and confidence in decisions.',
  },
  {
    name: 'LLM integration with controlled persona',
    added:
      'OpenAI-based response layer with business-scientist persona, Resilytics-first recommendations, response style contracts, and creator instructions via environment variables.',
    impact:
      'Answers are more strategic, actionable, and aligned with product workflows instead of generic chatbot behavior.',
  },
  {
    name: 'Quality guard for answer usefulness',
    added:
      'Automatic enforcement of evidence and recommended-action sections with minimum response quality thresholds.',
    impact:
      'Client responses contain practical next steps, not only descriptive analytics.',
  },
  {
    name: 'Safety, permissions, and controlled write actions',
    added:
      'Guardrails for unsafe prompts plus gated write actions requiring admin/owner role, explicit confirmation, and internal API key.',
    impact:
      'Protects production state while still enabling high-trust automation for approved users.',
  },
  {
    name: 'Assistant rate limiting and audit events',
    added:
      'Per user/company request limits and audit logging with trace metadata.',
    impact:
      'Improves reliability, prevents abuse, and supports operational accountability.',
  },
  {
    name: 'Executive workbench unification',
    added:
      'Single executive view combining RDI, risk breakdown, growth trend, forecast envelope, drift signals, policy recommendations, and decision logs.',
    impact:
      'Reduces fragmented analysis and supports faster top-down strategic decisions.',
  },
  {
    name: 'Simulation module with control depth',
    added:
      'Interactive controls for horizon, Monte Carlo samples, and history windows with projection charts and interval reporting.',
    impact:
      'Enables pre-decision stress testing to evaluate downside risk before execution.',
  },
  {
    name: 'Export and deliverability features',
    added:
      'Dashboard export options for JSON, PDF, and ZIP bundle (payload plus snapshot image).',
    impact:
      'Supports board reporting, stakeholder sharing, and reproducible decision records.',
  },
  {
    name: 'Graceful low-data and partial-data states',
    added:
      'Explicit fallback states when history is insufficient or some modules are unavailable.',
    impact:
      'Maintains trust by separating unavailable data from completed analysis instead of showing ambiguous blanks.',
  },
];

function ensureSpace(requiredHeight = 10) {
  if (y + requiredHeight <= pageHeight - margin) {
    return;
  }
  pdf.addPage();
  y = margin;
}

function addTextBlock(text, fontSize = 10, bold = false, lineHeight = 5) {
  pdf.setFont('helvetica', bold ? 'bold' : 'normal');
  pdf.setFontSize(fontSize);
  const lines = pdf.splitTextToSize(text, contentWidth);
  ensureSpace(lines.length * lineHeight + 2);
  for (const line of lines) {
    pdf.text(line, margin, y);
    y += lineHeight;
  }
}

addTextBlock('Resilytics Feature Additions and Decision Impact Report', 16, true, 7);
addTextBlock(`Generated: ${new Date().toISOString()}`, 9, false, 4.5);
y += 2;
addTextBlock(
  'Purpose: summarize implemented capabilities and how each one improves decision quality for client users.',
  10,
  false,
  5,
);
y += 2;

for (let i = 0; i < features.length; i += 1) {
  const item = features[i];
  ensureSpace(20);
  addTextBlock(`${i + 1}. ${item.name}`, 11, true, 5.5);
  addTextBlock(`Added: ${item.added}`, 10, false, 5);
  addTextBlock(`Decision impact: ${item.impact}`, 10, false, 5);
  y += 2;
}

ensureSpace(24);
addTextBlock('Overall Decision-Making Lift', 12, true, 6);
addTextBlock(
  'The platform now supports a full decision loop: ask in natural language, fetch tenant evidence, visualize the result, simulate impact, choose a policy, and export an audit-ready artifact.',
  10,
  false,
  5,
);
addTextBlock(
  'Practical effect: better speed, better clarity, and lower risk when moving from analysis to action.',
  10,
  false,
  5,
);

const outputPath = path.resolve(process.cwd(), '..', 'docs', 'RESILYTICS_Features_Decision_Impact.pdf');
const pdfBytes = pdf.output('arraybuffer');
fs.writeFileSync(outputPath, Buffer.from(pdfBytes));

console.log(`PDF created: ${outputPath}`);
