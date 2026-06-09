import { readFileSync, writeFileSync } from 'fs';
import { execSync } from 'child_process';
import { join, dirname } from 'path';
import { fileURLToPath } from 'url';

const __dirname = dirname(fileURLToPath(import.meta.url));
const mdPath  = join(__dirname, 'pratap_resilytics_audit.md');
const htmlPath = join(__dirname, 'pratap_resilytics_audit.html');
const pdfPath  = join(__dirname, 'pratap_resilytics_audit.pdf');

const md = readFileSync(mdPath, 'utf8');

function inline(s) {
  return s
    .replace(/&/g, '&amp;')
    .replace(/</g, '&lt;')
    .replace(/>/g, '&gt;')
    .replace(/\*\*(.+?)\*\*/g, '<strong>$1</strong>')
    .replace(/\*(.+?)\*/g,   '<em>$1</em>')
    .replace(/`(.+?)`/g,     '<code>$1</code>')
    .replace(/\[([^\]]+)\]\(([^)]+)\)/g, '<a href="$2">$1</a>');
}

function mdToHtml(text) {
  const lines = text.split('\n');
  const out = [];
  let inTable = false, inCode = false, codeLines = [], inList = false, listItems = [];

  function flushList() {
    if (inList) { out.push('<ul>' + listItems.map(i=>`<li>${i}</li>`).join('') + '</ul>'); listItems=[]; inList=false; }
  }
  function flushTable() {
    if (inTable) { out.push('</tbody></table>'); inTable=false; }
  }

  for (let i = 0; i < lines.length; i++) {
    const line = lines[i];

    if (line.startsWith('```')) {
      if (!inCode) { flushList(); flushTable(); inCode=true; codeLines=[]; }
      else { out.push('<pre><code>' + codeLines.join('\n').replace(/</g,'&lt;').replace(/>/g,'&gt;') + '</code></pre>'); inCode=false; codeLines=[]; }
      continue;
    }
    if (inCode) { codeLines.push(line); continue; }

    if (/^---+$/.test(line.trim())) { flushList(); flushTable(); out.push('<hr>'); continue; }

    const h1=line.match(/^# (.+)/), h2=line.match(/^## (.+)/), h3=line.match(/^### (.+)/), h4=line.match(/^#### (.+)/);
    if (h1) { flushList(); flushTable(); out.push(`<h1>${inline(h1[1])}</h1>`); continue; }
    if (h2) { flushList(); flushTable(); out.push(`<h2>${inline(h2[1])}</h2>`); continue; }
    if (h3) { flushList(); flushTable(); out.push(`<h3>${inline(h3[1])}</h3>`); continue; }
    if (h4) { flushList(); flushTable(); out.push(`<h4>${inline(h4[1])}</h4>`); continue; }

    if (line.includes('|') && line.trim().startsWith('|')) {
      const cells = line.split('|').slice(1,-1).map(c=>c.trim());
      if (cells.every(c=>/^[-:]+$/.test(c))) continue;
      if (!inTable) {
        flushList();
        out.push('<table><thead><tr>'+cells.map(c=>`<th>${inline(c)}</th>`).join('')+'</tr></thead><tbody>');
        inTable=true;
      } else {
        out.push('<tr>'+cells.map(c=>`<td>${inline(c)}</td>`).join('')+'</tr>');
      }
      continue;
    } else { flushTable(); }

    const checkMatch = line.match(/^- \[([ x])\] (.+)/);
    if (checkMatch) {
      flushList();
      const icon = checkMatch[1]==='x' ? '&#9745;' : '&#9744;';
      out.push(`<p class="check">${icon} ${inline(checkMatch[2])}</p>`);
      continue;
    }

    const liMatch = line.match(/^[-*] (.+)/);
    if (liMatch) { flushTable(); inList=true; listItems.push(inline(liMatch[1])); continue; }
    else { flushList(); }

    if (line.trim()==='') { flushList(); flushTable(); out.push('<p class="spacer"></p>'); continue; }

    out.push(`<p>${inline(line)}</p>`);
  }
  flushList(); flushTable();
  return out.join('\n');
}

const body = mdToHtml(md);

const html = `<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="UTF-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>Resilytics Accuracy Audit — Pratap Auto Parts</title>
<style>
  @import url('https://fonts.googleapis.com/css2?family=IBM+Plex+Sans:wght@300;400;500;600;700&family=IBM+Plex+Mono:wght@400;500&display=swap');

  :root {
    --teal:     #10b981;
    --teal-d:   #059669;
    --teal-l:   #d1fae5;
    --teal-xl:  #ecfdf5;
    --slate:    #0f172a;
    --slate-m:  #1e293b;
    --slate-l:  #334155;
    --muted:    #64748b;
    --border:   #e2e8f0;
    --warn:     #f59e0b;
    --danger:   #ef4444;
    --danger-l: #fee2e2;
    --safe:     #10b981;
    --safe-l:   #d1fae5;
    --white:    #ffffff;
    --surface:  #f8fafc;
  }

  * { box-sizing: border-box; margin: 0; padding: 0; }

  body {
    font-family: 'IBM Plex Sans', system-ui, sans-serif;
    font-size: 10.5pt;
    line-height: 1.65;
    color: var(--slate);
    background: var(--white);
  }

  /* ── Cover page ─── */
  .cover {
    page-break-after: always;
    min-height: 100vh;
    background: var(--slate);
    display: flex;
    flex-direction: column;
    justify-content: center;
    align-items: flex-start;
    padding: 80px 72px;
    position: relative;
    overflow: hidden;
  }
  .cover::before {
    content: '';
    position: absolute;
    top: -120px; right: -120px;
    width: 500px; height: 500px;
    border-radius: 50%;
    background: radial-gradient(circle, rgba(16,185,129,0.18) 0%, transparent 70%);
  }
  .cover::after {
    content: '';
    position: absolute;
    bottom: -80px; left: -80px;
    width: 400px; height: 400px;
    border-radius: 50%;
    background: radial-gradient(circle, rgba(16,185,129,0.10) 0%, transparent 70%);
  }
  .cover-tag {
    background: var(--teal);
    color: var(--white);
    font-size: 8pt;
    font-weight: 700;
    letter-spacing: 0.15em;
    text-transform: uppercase;
    padding: 5px 14px;
    border-radius: 3px;
    margin-bottom: 36px;
  }
  .cover h1 {
    font-size: 40pt;
    font-weight: 700;
    color: var(--white);
    line-height: 1.15;
    margin-bottom: 8px;
    border: none;
    padding: 0;
  }
  .cover-sub {
    font-size: 16pt;
    color: var(--teal);
    font-weight: 500;
    margin-bottom: 48px;
  }
  .cover-quote {
    max-width: 560px;
    border-left: 3px solid var(--teal);
    padding-left: 20px;
    color: #94a3b8;
    font-size: 11pt;
    line-height: 1.6;
    margin-bottom: 60px;
    font-style: italic;
  }
  .cover-meta {
    display: grid;
    grid-template-columns: repeat(3, auto);
    gap: 0 48px;
  }
  .cover-meta-item { }
  .cover-meta-label {
    font-size: 7.5pt;
    letter-spacing: 0.12em;
    text-transform: uppercase;
    color: #64748b;
    margin-bottom: 2px;
  }
  .cover-meta-value {
    font-size: 10pt;
    color: var(--white);
    font-weight: 500;
  }
  .cover-notice {
    position: absolute;
    bottom: 40px; right: 72px;
    font-size: 8pt;
    color: #475569;
    text-align: right;
  }

  /* ── Page layout ── */
  @media print {
    body { font-size: 9.5pt; }
    .cover { min-height: auto; height: 100vh; }
    .no-break { page-break-inside: avoid; }
    h2 { page-break-before: auto; }
    .page-break { page-break-before: always; }
  }

  /* ── Content ── */
  .content { padding: 56px 72px; max-width: 900px; margin: 0 auto; }

  h1 {
    font-size: 22pt;
    font-weight: 700;
    color: var(--slate);
    border-bottom: 3px solid var(--teal);
    padding-bottom: 10px;
    margin: 48px 0 20px;
    line-height: 1.2;
  }
  h1:first-child { margin-top: 0; }

  h2 {
    font-size: 15pt;
    font-weight: 600;
    color: var(--slate-m);
    margin: 36px 0 14px;
    padding-left: 14px;
    border-left: 4px solid var(--teal);
    line-height: 1.3;
  }

  h3 {
    font-size: 11.5pt;
    font-weight: 600;
    color: var(--slate-l);
    margin: 24px 0 10px;
  }

  h4 {
    font-size: 10pt;
    font-weight: 600;
    color: var(--muted);
    text-transform: uppercase;
    letter-spacing: 0.08em;
    margin: 18px 0 8px;
  }

  p { margin-bottom: 10px; }
  .spacer { margin-bottom: 6px; }

  strong { font-weight: 600; color: var(--slate-m); }
  em { font-style: italic; color: var(--slate-l); }
  code {
    font-family: 'IBM Plex Mono', monospace;
    font-size: 9pt;
    background: var(--surface);
    border: 1px solid var(--border);
    border-radius: 3px;
    padding: 1px 5px;
    color: var(--teal-d);
  }

  pre {
    background: var(--slate);
    border-radius: 8px;
    padding: 18px 20px;
    margin: 14px 0;
    overflow-x: auto;
  }
  pre code {
    font-size: 8.5pt;
    background: none;
    border: none;
    color: #e2e8f0;
    padding: 0;
  }

  hr {
    border: none;
    border-top: 1px solid var(--border);
    margin: 28px 0;
  }

  ul {
    margin: 8px 0 12px 18px;
    padding: 0;
  }
  li { margin-bottom: 4px; }

  .check {
    padding: 3px 0;
    color: var(--slate-l);
  }

  /* ── Tables ── */
  table {
    width: 100%;
    border-collapse: collapse;
    margin: 16px 0 20px;
    font-size: 9.5pt;
    page-break-inside: avoid;
  }
  thead { background: var(--slate); }
  thead th {
    color: var(--white);
    font-weight: 600;
    padding: 9px 12px;
    text-align: left;
    font-size: 8.5pt;
    letter-spacing: 0.04em;
  }
  tbody tr:nth-child(even) { background: var(--surface); }
  tbody tr:hover { background: var(--teal-xl); }
  td {
    padding: 8px 12px;
    border-bottom: 1px solid var(--border);
    vertical-align: top;
  }
  td:first-child { font-weight: 500; }

  /* ── Special callout boxes ── */
  .callout {
    border-radius: 8px;
    padding: 16px 20px;
    margin: 16px 0;
  }
  .callout-danger {
    background: var(--danger-l);
    border-left: 4px solid var(--danger);
  }
  .callout-safe {
    background: var(--safe-l);
    border-left: 4px solid var(--safe);
  }
  .callout-warn {
    background: #fef3c7;
    border-left: 4px solid var(--warn);
  }
  .callout-neutral {
    background: var(--surface);
    border-left: 4px solid var(--slate-l);
  }

  /* ── Section header band ── */
  .section-band {
    background: var(--slate-m);
    color: var(--white);
    padding: 10px 20px;
    border-radius: 6px;
    font-size: 9pt;
    font-weight: 700;
    letter-spacing: 0.1em;
    text-transform: uppercase;
    margin: 32px 0 16px;
  }

  /* ── Score badge ── */
  .badge {
    display: inline-block;
    padding: 2px 8px;
    border-radius: 3px;
    font-size: 8pt;
    font-weight: 700;
    text-transform: uppercase;
  }
  .badge-critical { background: var(--danger-l); color: var(--danger); }
  .badge-high     { background: #fef3c7;         color: #b45309; }
  .badge-elevated { background: #ede9fe;         color: #7c3aed; }
  .badge-healthy  { background: var(--safe-l);   color: var(--safe-d, #047857); }

  /* ── Footer ── */
  .footer {
    margin-top: 60px;
    padding-top: 20px;
    border-top: 1px solid var(--border);
    font-size: 8pt;
    color: var(--muted);
    display: flex;
    justify-content: space-between;
  }

  a { color: var(--teal-d); text-decoration: none; }
</style>
</head>
<body>

<!-- COVER PAGE -->
<div class="cover">
  <div class="cover-tag">Independent Accuracy Audit</div>
  <h1>Resilytics<br>Accuracy Audit</h1>
  <div class="cover-sub">Pratap Auto Parts — 6-Year Business Intelligence Validation</div>
  <div class="cover-quote">
    "We gave Resilytics a real business story with known outcomes.
    This report grades how accurately it read the signals, raised the warnings,
    and quantified the stakes — before the crisis hit."
  </div>
  <div class="cover-meta">
    <div class="cover-meta-item">
      <div class="cover-meta-label">Test Date</div>
      <div class="cover-meta-value">5 June 2026</div>
    </div>
    <div class="cover-meta-item">
      <div class="cover-meta-label">Platform</div>
      <div class="cover-meta-value">resilytics.in</div>
    </div>
    <div class="cover-meta-item">
      <div class="cover-meta-label">Dataset</div>
      <div class="cover-meta-value">105,414 transactions · 6 fiscal years</div>
    </div>
  </div>
  <div class="cover-notice">
    Results not modified · Failures reported as found<br>
    Pratap Auto Parts Pvt. Ltd. (synthetic ground-truth dataset)
  </div>
</div>

<!-- MAIN CONTENT -->
<div class="content">
${body}

<div class="footer">
  <span>Resilytics Accuracy Audit v1.0 &mdash; Pratap Auto Parts Pvt. Ltd.</span>
  <span>Generated: 5 June 2026 &mdash; resilytics.in</span>
</div>
</div>

</body>
</html>`;

writeFileSync(htmlPath, html, 'utf8');
console.log('HTML written:', htmlPath);

// Use Chrome headless (same method as generate_pdf.mjs)
const chrome = 'C:\\Program Files\\Google\\Chrome\\Application\\chrome.exe';
const cmd = `"${chrome}" --headless=new --print-to-pdf="${pdfPath}" --no-margins --print-to-pdf-no-header "${htmlPath}"`;
console.log('Running Chrome headless...');
try {
  execSync(cmd, { timeout: 90000, stdio: 'inherit' });
  console.log('PDF written:', pdfPath);
} catch (err) {
  console.error('Chrome headless (new) failed:', err.message);
  try {
    const cmd2 = `"${chrome}" --headless --print-to-pdf="${pdfPath}" --no-margins "${htmlPath}"`;
    execSync(cmd2, { timeout: 90000, stdio: 'inherit' });
    console.log('PDF written (fallback):', pdfPath);
  } catch (err2) {
    console.error('Fallback also failed:', err2.message);
    console.log('HTML is ready at:', htmlPath);
    console.log('Open in Chrome → Print → Save as PDF');
  }
}
