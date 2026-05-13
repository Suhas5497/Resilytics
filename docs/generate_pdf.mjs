import { readFileSync, writeFileSync } from 'fs';
import { execSync } from 'child_process';
import { join, dirname } from 'path';
import { fileURLToPath } from 'url';

const __dirname = dirname(fileURLToPath(import.meta.url));
const mdPath = join(__dirname, 'resilytics_client_guide.md');
const htmlPath = join(__dirname, 'resilytics_client_guide.html');
const pdfPath = join(__dirname, 'resilytics_client_guide.pdf');

const md = readFileSync(mdPath, 'utf8');

// Convert markdown to HTML with a simple but complete parser
function mdToHtml(text) {
  const lines = text.split('\n');
  const output = [];
  let inTable = false;
  let tableHeaders = [];
  let inCodeBlock = false;
  let codeLines = [];
  let inList = false;
  let listItems = [];
  let inCheckList = false;
  let checkItems = [];

  function flushList() {
    if (inList) {
      output.push('<ul>' + listItems.map(i => `<li>${i}</li>`).join('') + '</ul>');
      listItems = [];
      inList = false;
    }
    if (inCheckList) {
      output.push('<ul class="checklist">' + checkItems.map(i => `<li>${i}</li>`).join('') + '</ul>');
      checkItems = [];
      inCheckList = false;
    }
  }

  function flushTable() {
    if (inTable) {
      output.push('</tbody></table>');
      inTable = false;
      tableHeaders = [];
    }
  }

  function inline(s) {
    return s
      .replace(/\*\*(.+?)\*\*/g, '<strong>$1</strong>')
      .replace(/\*(.+?)\*/g, '<em>$1</em>')
      .replace(/`(.+?)`/g, '<code>$1</code>')
      .replace(/\[([^\]]+)\]\(([^)]+)\)/g, '<a href="$2">$1</a>');
  }

  for (let i = 0; i < lines.length; i++) {
    const line = lines[i];

    // Code block
    if (line.startsWith('```')) {
      if (!inCodeBlock) {
        flushList();
        flushTable();
        inCodeBlock = true;
        codeLines = [];
      } else {
        output.push('<pre><code>' + codeLines.join('\n').replace(/</g,'&lt;').replace(/>/g,'&gt;') + '</code></pre>');
        inCodeBlock = false;
        codeLines = [];
      }
      continue;
    }
    if (inCodeBlock) { codeLines.push(line); continue; }

    // Horizontal rule
    if (/^---+$/.test(line.trim())) {
      flushList(); flushTable();
      output.push('<hr>');
      continue;
    }

    // Headings
    const h1 = line.match(/^# (.+)/);
    const h2 = line.match(/^## (.+)/);
    const h3 = line.match(/^### (.+)/);
    const h4 = line.match(/^#### (.+)/);
    if (h1) { flushList(); flushTable(); output.push(`<h1>${inline(h1[1])}</h1>`); continue; }
    if (h2) { flushList(); flushTable(); output.push(`<h2>${inline(h2[1])}</h2>`); continue; }
    if (h3) { flushList(); flushTable(); output.push(`<h3>${inline(h3[1])}</h3>`); continue; }
    if (h4) { flushList(); flushTable(); output.push(`<h4>${inline(h4[1])}</h4>`); continue; }

    // Table row
    if (line.includes('|') && line.trim().startsWith('|')) {
      const cells = line.split('|').slice(1, -1).map(c => c.trim());
      const isSeparator = cells.every(c => /^[-:]+$/.test(c));
      if (isSeparator) continue;
      if (!inTable) {
        flushList();
        output.push('<table><thead><tr>' + cells.map(c => `<th>${inline(c)}</th>`).join('') + '</tr></thead><tbody>');
        tableHeaders = cells;
        inTable = true;
      } else {
        output.push('<tr>' + cells.map(c => `<td>${inline(c)}</td>`).join('') + '</tr>');
      }
      continue;
    } else {
      flushTable();
    }

    // Checkbox list item
    const checkMatch = line.match(/^- \[[ x]\] (.+)/);
    if (checkMatch) {
      const checked = line.includes('[x]');
      flushList();
      inCheckList = true;
      const icon = checked ? '☑' : '☐';
      checkItems.push(`${icon} ${inline(checkMatch[1])}`);
      continue;
    }

    // Unordered list
    const ulMatch = line.match(/^[-*] (.+)/);
    if (ulMatch) {
      flushTable();
      inCheckList = false;
      inList = true;
      listItems.push(inline(ulMatch[1]));
      continue;
    }

    // Numbered list
    const olMatch = line.match(/^\d+\. (.+)/);
    if (olMatch) {
      flushTable();
      if (!inList) { output.push('<ol>'); inList = true; listItems = []; }
      output.push(`</ol>`);
      output.push(`<ol start="${line.match(/^(\d+)/)[1]}"><li>${inline(olMatch[1])}</li></ol>`);
      continue;
    }

    // Blockquote
    const bqMatch = line.match(/^> (.+)/);
    if (bqMatch) {
      flushList(); flushTable();
      output.push(`<blockquote>${inline(bqMatch[1])}</blockquote>`);
      continue;
    }

    // Empty line
    if (line.trim() === '') {
      flushList(); flushTable();
      output.push('');
      continue;
    }

    // Paragraph
    flushList(); flushTable();
    output.push(`<p>${inline(line)}</p>`);
  }
  flushList();
  flushTable();
  return output.join('\n');
}

const bodyHtml = mdToHtml(md);

const html = `<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="UTF-8">
<meta name="viewport" content="width=device-width, initial-scale=1.0">
<title>Resilytics — Business Intelligence Guide</title>
<style>
  @import url('https://fonts.googleapis.com/css2?family=IBM+Plex+Sans:wght@300;400;500;600;700&family=IBM+Plex+Mono&display=swap');

  * { box-sizing: border-box; margin: 0; padding: 0; }

  body {
    font-family: 'IBM Plex Sans', 'Segoe UI', Arial, sans-serif;
    font-size: 10.5pt;
    line-height: 1.65;
    color: #1e293b;
    background: #ffffff;
  }

  /* Cover page */
  .cover {
    page-break-after: always;
    min-height: 100vh;
    display: flex;
    flex-direction: column;
    justify-content: center;
    align-items: flex-start;
    padding: 60px 64px;
    background: linear-gradient(135deg, #0f172a 0%, #1e293b 60%, #0f172a 100%);
    color: white;
  }
  .cover-logo {
    font-size: 11pt;
    font-weight: 600;
    letter-spacing: 0.18em;
    text-transform: uppercase;
    color: #5eead4;
    margin-bottom: 32px;
  }
  .cover h1 {
    font-size: 34pt;
    font-weight: 700;
    color: #f8fafc;
    line-height: 1.2;
    border: none;
    margin-bottom: 12px;
  }
  .cover-tagline {
    font-size: 14pt;
    color: #94a3b8;
    font-style: italic;
    margin-bottom: 48px;
  }
  .cover-meta {
    font-size: 9.5pt;
    color: #64748b;
    line-height: 2;
  }
  .cover-meta a { color: #5eead4; text-decoration: none; }
  .cover-divider {
    width: 56px;
    height: 3px;
    background: #14b8a6;
    margin: 40px 0;
    border-radius: 2px;
  }

  /* Main content */
  .content {
    padding: 48px 64px;
    max-width: 780px;
    margin: 0 auto;
  }

  h1 {
    font-size: 22pt;
    font-weight: 700;
    color: #0f172a;
    margin: 40px 0 14px;
    border-bottom: 2px solid #14b8a6;
    padding-bottom: 8px;
    page-break-after: avoid;
  }
  h2 {
    font-size: 15pt;
    font-weight: 600;
    color: #0f172a;
    margin: 32px 0 10px;
    page-break-after: avoid;
  }
  h3 {
    font-size: 12pt;
    font-weight: 600;
    color: #1e3a5f;
    margin: 24px 0 8px;
    page-break-after: avoid;
  }
  h4 {
    font-size: 10.5pt;
    font-weight: 600;
    color: #334155;
    margin: 16px 0 6px;
    text-transform: uppercase;
    letter-spacing: 0.06em;
    page-break-after: avoid;
  }

  p { margin: 0 0 10px; }

  strong { font-weight: 600; color: #0f172a; }
  em { font-style: italic; color: #475569; }
  code {
    font-family: 'IBM Plex Mono', 'Courier New', monospace;
    font-size: 9pt;
    background: #f1f5f9;
    padding: 1px 5px;
    border-radius: 3px;
    color: #0f172a;
  }
  pre {
    background: #0f172a;
    color: #e2e8f0;
    padding: 16px 20px;
    border-radius: 8px;
    margin: 12px 0;
    overflow: auto;
    font-size: 8.5pt;
    line-height: 1.6;
    page-break-inside: avoid;
  }
  pre code { background: none; color: inherit; padding: 0; }

  ul {
    margin: 8px 0 12px 22px;
    padding: 0;
  }
  ul li {
    margin-bottom: 4px;
    line-height: 1.6;
  }
  ul.checklist { list-style: none; margin-left: 8px; }
  ul.checklist li { font-weight: 500; }

  ol { margin: 8px 0 12px 22px; }
  ol li { margin-bottom: 6px; }

  table {
    width: 100%;
    border-collapse: collapse;
    margin: 14px 0;
    font-size: 9.5pt;
    page-break-inside: avoid;
  }
  th {
    background: #0f172a;
    color: #e2e8f0;
    font-weight: 600;
    padding: 8px 12px;
    text-align: left;
    font-size: 8.5pt;
    text-transform: uppercase;
    letter-spacing: 0.05em;
  }
  td {
    padding: 7px 12px;
    border-bottom: 1px solid #e2e8f0;
    vertical-align: top;
  }
  tr:nth-child(even) td { background: #f8fafc; }
  tr:hover td { background: #f0fdf4; }

  hr {
    border: none;
    border-top: 1px solid #e2e8f0;
    margin: 28px 0;
  }

  blockquote {
    border-left: 3px solid #14b8a6;
    padding: 8px 16px;
    margin: 12px 0;
    color: #475569;
    background: #f0fdf4;
    border-radius: 0 6px 6px 0;
    font-style: italic;
  }

  a { color: #0d9488; text-decoration: none; }

  /* Section heading accent */
  h2::before {
    content: '';
    display: inline-block;
    width: 4px;
    height: 14px;
    background: #14b8a6;
    border-radius: 2px;
    margin-right: 10px;
    vertical-align: middle;
  }

  /* Print */
  @media print {
    body { font-size: 10pt; }
    .cover { min-height: 100vh; page-break-after: always; }
    h1, h2, h3 { page-break-after: avoid; }
    table, pre, blockquote { page-break-inside: avoid; }
    @page {
      size: A4;
      margin: 18mm 18mm 18mm 18mm;
    }
    @page :first { margin: 0; }
  }
</style>
</head>
<body>

<div class="cover">
  <div class="cover-logo">Resilytics</div>
  <h1>Your Business<br>Intelligence Guide</h1>
  <div class="cover-tagline">"Know Your Business. Protect Your Revenue."</div>
  <div class="cover-divider"></div>
  <div class="cover-meta">
    Version 1.0 &nbsp;|&nbsp; 2026<br>
    <a href="https://resilytics.vercel.app">resilytics.vercel.app</a><br>
    <a href="mailto:admin@resilytics.in">admin@resilytics.in</a>
  </div>
</div>

<div class="content">
${bodyHtml}
</div>

</body>
</html>`;

writeFileSync(htmlPath, html, 'utf8');
console.log('HTML written:', htmlPath);

// Use Chrome headless to generate PDF
const chrome = 'C:\\Program Files\\Google\\Chrome\\Application\\chrome.exe';
const cmd = `"${chrome}" --headless=new --print-to-pdf="${pdfPath}" --no-margins --print-to-pdf-no-header "${htmlPath}"`;
console.log('Running Chrome headless...');
try {
  execSync(cmd, { timeout: 60000 });
  console.log('PDF written:', pdfPath);
} catch (err) {
  console.error('Chrome PDF failed:', err.message);
  // Try alternate flag
  try {
    const cmd2 = `"${chrome}" --headless --print-to-pdf="${pdfPath}" --no-margins "${htmlPath}"`;
    execSync(cmd2, { timeout: 60000 });
    console.log('PDF written (fallback):', pdfPath);
  } catch (err2) {
    console.error('Fallback also failed:', err2.message);
  }
}
