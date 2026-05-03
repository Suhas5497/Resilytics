export function downloadBlob(blob: Blob, filename: string): void {
  const url = URL.createObjectURL(blob);
  const anchor = document.createElement('a');
  anchor.href = url;
  anchor.download = filename;
  document.body.appendChild(anchor);
  anchor.click();
  document.body.removeChild(anchor);
  URL.revokeObjectURL(url);
}

export function downloadJsonFile(data: unknown, filename: string): void {
  const blob = new Blob([JSON.stringify(data, null, 2)], { type: 'application/json' });
  downloadBlob(blob, filename);
}

function timestampLabel(): string {
  return new Date().toISOString().replace(/[:.]/g, '-');
}

async function captureCanvas(element: HTMLElement): Promise<HTMLCanvasElement> {
  const { default: html2canvas } = await import('html2canvas');
  document.body.classList.add('briefing-export-mode');
  element.classList.add('briefing-export-capture');

  try {
    await new Promise((resolve) => window.requestAnimationFrame(() => resolve(undefined)));
    return await html2canvas(element, {
      scale: 2,
      useCORS: true,
      backgroundColor: '#ffffff',
      logging: false,
      scrollY: -window.scrollY,
    });
  } finally {
    element.classList.remove('briefing-export-capture');
    document.body.classList.remove('briefing-export-mode');
  }
}

async function canvasToBlob(canvas: HTMLCanvasElement): Promise<Blob> {
  return new Promise((resolve, reject) => {
    canvas.toBlob(
      (blob) => {
        if (blob) {
          resolve(blob);
          return;
        }
        reject(new Error('Unable to convert canvas to blob.'));
      },
      'image/png',
      1.0,
    );
  });
}

export async function exportElementToPdf(element: HTMLElement, title: string): Promise<string> {
  const [canvas, { jsPDF }] = await Promise.all([captureCanvas(element), import('jspdf')]);
  const imageData = canvas.toDataURL('image/png');

  const pdf = new jsPDF('p', 'mm', 'a4');
  const margin = 10;
  const pageWidth = pdf.internal.pageSize.getWidth();
  const pageHeight = pdf.internal.pageSize.getHeight();
  const usableWidth = pageWidth - margin * 2;
  const imageHeight = (canvas.height * usableWidth) / canvas.width;

  pdf.setFontSize(13);
  pdf.text(title, margin, margin);

  let currentY = margin + 6;
  if (imageHeight <= pageHeight - currentY - margin) {
    pdf.addImage(imageData, 'PNG', margin, currentY, usableWidth, imageHeight, undefined, 'FAST');
  } else {
    let remainingHeight = imageHeight;
    let sourceY = 0;
    const pageSliceHeightPx = (canvas.width * (pageHeight - currentY - margin)) / usableWidth;

    while (remainingHeight > 0) {
      const pageCanvas = document.createElement('canvas');
      pageCanvas.width = canvas.width;
      pageCanvas.height = Math.min(pageSliceHeightPx, canvas.height - sourceY);
      const pageCtx = pageCanvas.getContext('2d');
      if (!pageCtx) {
        throw new Error('Unable to build PDF page context.');
      }
      pageCtx.drawImage(
        canvas,
        0,
        sourceY,
        canvas.width,
        pageCanvas.height,
        0,
        0,
        canvas.width,
        pageCanvas.height,
      );
      const pageImage = pageCanvas.toDataURL('image/png');
      const drawHeight = (pageCanvas.height * usableWidth) / pageCanvas.width;
      pdf.addImage(pageImage, 'PNG', margin, currentY, usableWidth, drawHeight, undefined, 'FAST');
      remainingHeight -= drawHeight;
      sourceY += pageCanvas.height;

      if (remainingHeight > 0) {
        pdf.addPage();
        currentY = margin;
      }
    }
  }

  const filename = `${title.toLowerCase().replace(/[^a-z0-9]+/g, '-')}-${timestampLabel()}.pdf`;
  pdf.save(filename);
  return filename;
}

interface ExecutiveSummarySection {
  heading: string;
  lines: string[];
}

interface ExecutiveSummaryPdfInput {
  title: string;
  subtitle?: string;
  sections: ExecutiveSummarySection[];
}

export async function exportExecutiveSummaryPdf({
  title,
  subtitle,
  sections,
}: ExecutiveSummaryPdfInput): Promise<string> {
  const { jsPDF } = await import('jspdf');
  const pdf = new jsPDF('p', 'mm', 'a4');
  const margin = 14;
  const pageWidth = pdf.internal.pageSize.getWidth();
  const pageHeight = pdf.internal.pageSize.getHeight();
  const maxWidth = pageWidth - margin * 2;
  let y = margin;

  const ensureSpace = (required: number) => {
    if (y + required <= pageHeight - margin) {
      return;
    }
    pdf.addPage();
    y = margin;
  };

  pdf.setFont('helvetica', 'bold');
  pdf.setFontSize(16);
  pdf.text(title, margin, y);
  y += 7;

  if (subtitle) {
    pdf.setFont('helvetica', 'normal');
    pdf.setFontSize(10);
    const subtitleLines = pdf.splitTextToSize(subtitle, maxWidth);
    ensureSpace(subtitleLines.length * 5 + 2);
    subtitleLines.forEach((line: string) => {
      pdf.text(line, margin, y);
      y += 5;
    });
    y += 1;
  }

  sections.forEach((section) => {
    ensureSpace(9);
    pdf.setFont('helvetica', 'bold');
    pdf.setFontSize(12);
    pdf.text(section.heading, margin, y);
    y += 5;

    pdf.setFont('helvetica', 'normal');
    pdf.setFontSize(10);
    section.lines.forEach((line) => {
      const wrapped = pdf.splitTextToSize(line, maxWidth - 2);
      ensureSpace(wrapped.length * 5 + 1);
      wrapped.forEach((wrappedLine: string) => {
        pdf.text(`- ${wrappedLine}`, margin + 1, y);
        y += 5;
      });
    });
    y += 2;
  });

  const filename = `${title.toLowerCase().replace(/[^a-z0-9]+/g, '-')}-${timestampLabel()}.pdf`;
  pdf.save(filename);
  return filename;
}

interface DashboardBundleInput {
  prefix: string;
  dashboardElement: HTMLElement;
  payload: unknown;
}

export async function downloadDashboardBundle({
  prefix,
  dashboardElement,
  payload,
}: DashboardBundleInput): Promise<string> {
  const [{ default: JSZip }, canvas] = await Promise.all([import('jszip'), captureCanvas(dashboardElement)]);
  const imageBlob = await canvasToBlob(canvas);

  const zip = new JSZip();
  zip.file(`${prefix}.json`, JSON.stringify(payload, null, 2));
  zip.file(`${prefix}.png`, imageBlob);
  zip.file(
    'README.txt',
    [
      'Resilytics dashboard bundle',
      `Generated: ${new Date().toISOString()}`,
      '',
      'Files:',
      `- ${prefix}.json: simulation payload`,
      `- ${prefix}.png: dashboard snapshot`,
    ].join('\n'),
  );

  const zipBlob = await zip.generateAsync({ type: 'blob' });
  const filename = `${prefix}-bundle-${timestampLabel()}.zip`;
  downloadBlob(zipBlob, filename);
  return filename;
}
