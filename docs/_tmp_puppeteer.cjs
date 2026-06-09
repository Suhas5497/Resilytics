
const puppeteer = require('puppeteer');
const path = require('path');
(async () => {
  const browser = await puppeteer.launch({ headless: 'new', args: ['--no-sandbox'] });
  const page = await browser.newPage();
  await page.goto('file://' + "E:\\Academic Year\\resilytics\\docs\\pratap_resilytics_audit.html", { waitUntil: 'networkidle0', timeout: 30000 });
  await page.pdf({
    path: "E:\\Academic Year\\resilytics\\docs\\pratap_resilytics_audit.pdf",
    format: 'A4',
    margin: { top: '0mm', right: '0mm', bottom: '0mm', left: '0mm' },
    printBackground: true,
    displayHeaderFooter: false,
  });
  await browser.close();
  console.log('PDF generated via Puppeteer:', "E:\\Academic Year\\resilytics\\docs\\pratap_resilytics_audit.pdf");
})().catch(e => { console.error('Puppeteer error:', e.message); process.exit(1); });
