// Screenshot table pages for the Medium copy: node render_tables.js in1.html out1.png [in2.html out2.png ...]
const { chromium } = require('playwright');
const path = require('path');

(async () => {
  const args = process.argv.slice(2);
  const browser = await chromium.launch();
  const page = await browser.newPage({ viewport: { width: 1000, height: 800 }, deviceScaleFactor: 2 });
  for (let i = 0; i < args.length; i += 2) {
    await page.goto('file://' + path.resolve(args[i]));
    await page.locator('.wrap').screenshot({ path: args[i + 1] });
  }
  await browser.close();
})();
