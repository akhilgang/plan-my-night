// node tests/e2e/render_diagram.js  -> docs/img/architecture.png
const { chromium } = require('playwright');
const path = require('path');
(async () => {
  const root = path.resolve(__dirname, '..', '..');
  const b = await chromium.launch();
  const p = await b.newPage({ viewport: { width: 1420, height: 930 }, deviceScaleFactor: 2 });
  await p.goto('file://' + path.join(root, 'docs', 'architecture.html'));
  await (await p.$('#c')).screenshot({ path: path.join(root, 'docs', 'img', 'architecture.png') });
  await b.close();
})();
