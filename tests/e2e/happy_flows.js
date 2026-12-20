// End-to-end UI happy flows against the real Streamlit app.
//   node tests/e2e/happy_flows.js            (demo mode: recorded Instamart data)
//   LIVE=1 node tests/e2e/happy_flows.js     (live Swiggy; needs a login)
// Starts the app, drives it in Chromium, checks what a person would see, saves screenshots
// to docs/img/. Exits 1 on the first failed check.
const { chromium } = require('playwright');
const { spawn } = require('child_process');
const path = require('path');

const ROOT = path.resolve(__dirname, '..', '..');
const PORT = 8611 + (process.env.LIVE ? 1 : 0);
const URL = `http://localhost:${PORT}`;
const SHOTS = path.join(ROOT, 'docs', 'img');
const tag = process.env.LIVE ? 'live' : 'demo';

function check(cond, msg) {
  if (!cond) { console.error(`FAIL: ${msg}`); process.exitCode = 1; throw new Error(msg); }
  console.log(`ok: ${msg}`);
}

async function waitForServer(ms = 30000) {
  const t = Date.now();
  while (Date.now() - t < ms) {
    try { if ((await fetch(URL)).ok) return; } catch (_) {}
    await new Promise(r => setTimeout(r, 500));
  }
  throw new Error('app did not start');
}

async function freshPage(browser) {
  const page = await browser.newPage({ viewport: { width: 900, height: 1000 }, deviceScaleFactor: 2 });
  await page.goto(URL);
  await page.waitForSelector('.rc-hero');
  return page;
}

async function buildCart(page) {
  await page.getByRole('button', { name: 'Build my cart' }).click();
  await page.waitForSelector('.rc-foot:has-text("Swiggy calls")', { timeout: 120000 });
}

async function typeDish(page, text) {
  const input = page.locator('.stTextInput input').first();
  await input.fill(text);
  await input.press('Enter');
  await page.waitForTimeout(400);
}

async function ownList(page, items) {
  await page.getByText("I'll type the ingredients").click();
  const ta = page.locator('textarea');
  await ta.waitFor();
  await ta.fill(items);
  await ta.press('Control+Enter');
  await page.waitForTimeout(400);
}

async function shot(page, name) {
  // Streamlit scrolls inside its own container: grow the window to the content, then capture.
  const h = await page.evaluate(() => {
    const el = document.querySelector('[data-testid="stMain"]') || document.querySelector('section.main') || document.body;
    return Math.max(el.scrollHeight, document.body.scrollHeight);
  });
  await page.setViewportSize({ width: 900, height: Math.min(h + 40, 6000) });
  await page.waitForLoadState('networkidle', { timeout: 15000 }).catch(() => {});
  await page.waitForTimeout(500);
  await page.screenshot({ path: path.join(SHOTS, `${name}_${tag}.png`), fullPage: true });
}

async function flow1(browser) {
  console.log('\nFlow 1: a dish with my own list -> priced cart');
  const page = await freshPage(browser);
  await typeDish(page, 'Banana yogurt bowl for 2 under ₹500');
  await ownList(page, 'banana 6 pcs\nyogurt 500 g\napple 4 pcs\nsalt 5 g');
  await buildCart(page);
  const lines = await page.locator('.rc-line').count();
  check(await page.locator('.rc-photo').count() >= 1, 'Instamart product photos on the cart lines');
  check(lines >= 2, `cart has product lines (${lines})`);
  const body = await page.locator('body').innerText();
  check(/Cart total/i.test(body) && /₹\d/.test(body), 'total shown in rupees');
  check(/Skipped/i.test(body) && /salt/.test(body), 'salt skipped as a pantry item');
  check(/Nothing is added/.test(body), 'read-only note shown');
  if (!process.env.LIVE) {
    check(/Yelakki Banana/.test(body), 'banana picked: Yelakki (cheapest real banana)');
    check(!/iPhone|Vinegar|Chips/i.test(body), 'no iPhone, vinegar or chips in the cart');
  }
  await shot(page, 'ui_flow1');
  await page.close();
}

async function flow2(browser) {
  console.log('\nFlow 2: tight budget -> cheaper swap, flagged');
  const page = await freshPage(browser);
  await typeDish(page, 'Breakfast for 2 under ₹200');
  await ownList(page, 'yogurt 500 g\nbanana 6 pcs');
  await buildCart(page);
  const body = await page.locator('body').innerText();
  check(await page.locator('.rc-line').count() >= 1, 'cart has product lines');
  check(/switched to cheaper option|over budget/i.test(body), 'budget step is visible (swap or over-budget flag)');
  check(/of ₹200/i.test(body), 'budget tile shows ₹200');
  await shot(page, 'ui_flow2');
  await page.close();
}

// A tighter shot for the blog: from the cart heading down to `bottomSel`.
async function focusShot(page, bottomSel, name) {
  const top = await page.locator('.rc-dish').boundingBox();
  const bottom = await page.locator(bottomSel).last().boundingBox();
  const width = page.viewportSize().width;
  await page.screenshot({ path: path.join(SHOTS, `${name}_${tag}.png`),
    clip: { x: 0, y: Math.max(0, top.y - 24), width, height: bottom.y + bottom.height - top.y + 48 } });
}

async function flow3(browser) {
  // Demo only: the automated test never writes to a real Swiggy cart.
  console.log('\nFlow 3: add to cart -> review -> confirm (demo cart)');
  const page = await freshPage(browser);
  await typeDish(page, 'Banana yogurt bowl for 2');
  await ownList(page, 'banana 6 pcs\nyogurt 500 g');
  await buildCart(page);
  await page.getByRole('button', { name: /Add to my Instamart cart/ }).click();
  await page.waitForSelector('.rc-review', { timeout: 30000 });
  const review = await page.locator('.rc-review').innerText();
  check(/Review before adding/i.test(review) && /Yelakki Banana/.test(review), 'review lists what will be added');
  check(/Nothing changes until you confirm/.test(review), 'review says nothing changes until confirm');
  await shot(page, 'ui_flow3_review');
  await focusShot(page, 'button:has-text("Cancel")', 'ui_cart_review');
  await page.getByRole('button', { name: /Confirm: add to cart/ }).click();
  await page.waitForSelector('.rc-done', { timeout: 30000 });
  check(/Added to your demo cart/.test(await page.locator('.rc-done').innerText()), 'confirmation shown after adding');
  await shot(page, 'ui_flow3_done');
  await focusShot(page, '.rc-done', 'ui_cart_done');
  await page.close();
}

async function home(browser) {
  console.log('\nFirst screen: what the app does, before any search');
  const page = await browser.newPage({ viewport: { width: 900, height: 1000 }, deviceScaleFactor: 2 });
  await page.goto(`http://localhost:${PORT}/`);
  await page.waitForSelector('.rc-steps-grid');
  check(await page.locator('.rc-step').count() === 3, 'three "how it works" cards');
  check(await page.locator('.rc-hero-art svg').count() === 1, 'hero illustration drawn');
  await shot(page, 'ui_home');
  await page.close();
}

(async () => {
  const env = { ...process.env, RECIPE_CART_REPLAY: process.env.LIVE ? '0' : '1' };
  const app = spawn('uv', ['run', 'streamlit', 'run', 'app/streamlit_app.py', '--server.headless', 'true',
                           '--server.port', String(PORT)], { cwd: ROOT, env, stdio: 'ignore' });
  let browser;
  try {
    await waitForServer();
    // Product photos come from Swiggy's image host; route the browser through the machine's proxy if it has one.
    const proxyUrl = process.env.HTTPS_PROXY || process.env.https_proxy;
    let proxy;
    if (proxyUrl) {
      const u = new globalThis.URL(proxyUrl);
      proxy = { server: `${u.protocol}//${u.host}`, bypass: 'localhost,127.0.0.1',
                username: decodeURIComponent(u.username) || undefined,
                password: decodeURIComponent(u.password) || undefined };
    }
    browser = await chromium.launch(proxy ? { proxy } : {});
    await home(browser);
    await flow1(browser);
    await flow2(browser);
    if (!process.env.LIVE) await flow3(browser);
    console.log('\nall flows passed');
  } catch (e) {
    console.error(String(e)); process.exitCode = 1;
  } finally {
    if (browser) await browser.close();
    app.kill('SIGTERM');
  }
})();
