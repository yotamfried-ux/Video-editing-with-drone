#!/usr/bin/env node
/** Opens the public pages of a deployed SportReel in Chromium, phone and desktop size. Fills and submits nothing.
 *  node scripts/live_browser_check.cjs https://<host> [screenshot-folder] */
const fs = require('node:fs');
const path = require('node:path');
const { chromium } = require('playwright');

const base = (process.argv[2] || '').replace(/\/$/, '');
const shots = process.argv[3] || '';
if (!/^https?:\/\//.test(base)) { console.error('usage: live_browser_check.cjs <url> [folder]'); process.exit(2); }
const PAGES = [
  { path: '/discover', expect: /SportReel|Discover/i },
  { path: '/login', expect: /sign in|log in/i, input: true },
  { path: '/legal/privacy', expect: /privacy/i },
];

(async () => {
  if (shots) fs.mkdirSync(shots, { recursive: true });
  const browser = await chromium.launch();
  let failures = 0;
  for (const [size, viewport] of [['phone', { width: 390, height: 844 }], ['desktop', { width: 1280, height: 800 }]]) {
    for (const target of PAGES) {
      const page = await browser.newPage({ viewport, deviceScaleFactor: 2 });
      const problems = [];
      page.on('pageerror', (error) => problems.push(`script error: ${error.message.slice(0, 160)}`));
      page.on('response', (r) => {
        if (r.status() >= 400 && r.url().startsWith(base)) problems.push(`HTTP ${r.status()} ${new URL(r.url()).pathname}`);
      });
      try {
        await page.goto(base + target.path, { waitUntil: 'load', timeout: 30000 });
        await page.getByText(target.expect).first().waitFor({ timeout: 15000 });
        if (target.input && !(await page.locator('input[type=password]').count())) problems.push('no password field');
        await page.waitForLoadState('networkidle', { timeout: 10000 }).catch(() => {});
        const overflow = await page.evaluate(() => document.documentElement.scrollWidth - window.innerWidth);
        if (overflow > 1) problems.push(`page is ${overflow}px wider than the screen`);
      } catch (error) {
        problems.push(error.message.split('\n')[0]);
      }
      if (shots) await page.screenshot({ path: path.join(shots, `${size}${target.path.replace(/\//g, '-')}.png`) }).catch(() => {});
      console.log(`${problems.length ? 'FAIL' : 'PASS'} ${size} ${target.path}${problems.length ? ` — ${[...new Set(problems)].join('; ')}` : ''}`);
      failures += problems.length ? 1 : 0;
      await page.close();
    }
  }
  await browser.close();
  process.exit(failures ? 1 : 0);
})();
