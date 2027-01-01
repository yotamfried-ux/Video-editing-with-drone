// One whole working day through the site, with real jobs: the operator uploads a folder of videos, starts the pipeline,
// approves what it says is ready, and a visitor finds the delivered clips. Started by run.sh when E2E_FOOTAGE is set.
// It prints and stores text only: the footage may show people who did not agree to be published.
const { chromium } = require('playwright');
const { Client } = require('../web-api/node_modules/pg');
const { execFileSync } = require('node:child_process');
const fs = require('node:fs');
const path = require('node:path');

const OUT = process.argv[2];
const BASE = process.env.E2E_BASE_URL;
const SECRET = process.env.OPERATOR_SECRET;
const RUN_MINUTES = Number(process.env.E2E_RUN_MINUTES || 240);
const report = { steps: [], drafts: [], published: [] };
const db = new Client({ connectionString: process.env.DATABASE_URL });
let page;

const sleep = (ms) => new Promise((resolve) => setTimeout(resolve, ms));
const save = () => fs.writeFileSync(path.join(OUT, 'full-run.json'), JSON.stringify(report, null, 1));
function check(condition, message) { if (!condition) throw new Error(message); }
// Every step needs the one before it, so the first failure ends the test.
async function step(name, run) {
  const started = Date.now();
  try {
    const detail = await run();
    report.steps.push({ name, ok: true, seconds: Math.round((Date.now() - started) / 1000), detail });
    console.log('PASS', name, detail ?? '');
  } catch (error) {
    report.steps.push({ name, ok: false, error: String(error.message).split('\n')[0] });
    throw error;
  } finally { save(); }
}
async function until(question, minutes, what, everyMs = 5_000) {
  for (const end = Date.now() + minutes * 60_000; Date.now() < end; await sleep(everyMs)) {
    const answer = await question();
    if (answer) return answer;
  }
  throw new Error(`${what} took more than ${minutes} minutes`);
}
async function closeMessages() {
  const ok = page.getByText('OK', { exact: true });
  await ok.first().waitFor({ timeout: 60_000 });
  while (await ok.count()) await ok.first().click();
}
const open = (screen) => page.getByTestId(`operator-nav-${screen}`).click();
async function knock() {
  await page.goto(`${BASE}/profile`);
  for (let i = 0; i < 5; i += 1) await page.getByTestId('profile-operator-entry').click();
}
const controlId = (name) => `review-approve-${name.replace(/[^A-Za-z0-9_-]/g, '_')}`;

async function main(browser) {
  const files = fs.readdirSync(process.env.E2E_FOOTAGE).filter((name) => /\.(mp4|mov|m4v)$/i.test(name)).sort()
    .map((name) => path.join(process.env.E2E_FOOTAGE, name));
  check(files.length > 0, 'the footage folder has no videos');
  page = await browser.newPage({ viewport: { width: 1280, height: 800 } });
  page.setDefaultTimeout(20_000);
  const email = `operator-${Date.now()}@example.com`;

  await step('the operator signs up and unlocks the console', async () => {
    await page.goto(`${BASE}/register`);
    await page.getByTestId('register-email').fill(email);
    await page.getByTestId('register-password').fill('secret-pass1');
    await page.getByTestId('register-continue').click();
    await page.getByTestId('register-verified').waitFor();
    const mail = await until(() => fs.readFileSync(process.env.E2E_MAIL_LOG, 'utf8').split('\n').filter(Boolean)
      .map((line) => JSON.parse(line)).find((entry) => entry.to === email && entry.html.includes('/confirm-email?code=')), 1, 'the e-mail', 500);
    const link = /href="https:\/\/[^/"]+(\/confirm-email[^"]+)"/.exec(mail.html)[1].replaceAll('&amp;', '&');
    const other = await browser.newPage();
    await other.goto(BASE + link);
    await other.getByTestId('confirm-email-submit').click();
    await other.getByTestId('confirm-email-next').waitFor();
    await other.close();
    await page.getByTestId('register-name').fill('Operator');
    await page.getByTestId('register-finish').click();
    await page.waitForURL((url) => !url.pathname.includes('register'));
    await knock();
    await page.getByTestId('operator-secret-input').fill(SECRET);
    await page.getByTestId('operator-secret-save').click();
    await page.getByText('Secret is configured on this device').waitFor();
  });
  await step('every video is uploaded and verified', async () => {
    await open('pipeline');
    const chooser = page.waitForEvent('filechooser');
    await page.getByTestId('pipeline-upload-gallery').click();
    await (await chooser).setFiles(files);
    await until(async () => {
      const failed = page.getByTestId('upload-item-status-failed');
      check(await failed.count() === 0, `an upload failed: ${await failed.first().innerText().catch(() => '')}`);
      return await page.getByTestId('upload-item-status-verified').count() === files.length;
    }, 60, 'uploading', 1_000);
    await closeMessages();
    return `${files.length} videos, ${Math.round(files.reduce((sum, file) => sum + fs.statSync(file).size, 0) / 1e6)} MB`;
  });
  await step('the pipeline finishes', async () => {
    await page.getByTestId('pipeline-run').click();
    await page.getByTestId('confirm-dialog-host').waitFor();
    await closeMessages();
    const run = await until(async () => (await db.query(
      'SELECT id, status, error FROM pipeline_runs WHERE finished_at IS NOT NULL ORDER BY queued_at DESC LIMIT 1')).rows[0],
    RUN_MINUTES, 'the run');
    report.run = run;
    const log = `${process.env.E2E_JOBS_LOG}.run-${run.id}.txt`;
    await until(() => fs.readFileSync(log, 'utf8').includes('JOB ENDED'), 5, 'the end of the job', 1_000);
    check(run.status === 'succeeded', `the run ended as ${run.status}: ${run.error}`);
    return run.id;
  });
  await step('the review screen shows every draft with its decision', async () => {
    const answer = await fetch(`${BASE}/api/operator/drafts`, { headers: { 'x-operator-secret': SECRET } });
    check(answer.ok, `the drafts were refused: ${answer.status}`);
    const { drafts } = await answer.json();
    check(drafts.length > 0, 'there are no drafts');
    // The console locks itself an hour after it was opened, and a run can take longer: the operator comes back later.
    await knock();
    await open('review');
    for (const draft of drafts) {
      const button = page.getByTestId(controlId(draft.name));
      await button.scrollIntoViewIfNeeded();
      const label = await button.innerText();
      report.drafts.push({ name: draft.name, button: label, reasons: draft.authoritative_publishability?.approval_blocked_reasons });
    }
    return report.drafts.map((draft) => draft.button).sort().join(', ');
  });
  let delivered = 0;
  const deliver = async (drafts, yes) => {
    for (const draft of drafts) {
      await page.getByTestId(controlId(draft.name)).click();
      const approved = page.waitForResponse((r) => r.url().includes('/drafts/approve'));
      await page.getByText(yes, { exact: true }).last().click();
      check((await approved).ok(), `the approval of ${draft.name} was refused`);
      await closeMessages();
    }
    delivered += drafts.length;
    const runs = await until(async () => {
      const { rows } = await db.query('SELECT status, error, finished_at FROM delivery_runs');
      return rows.length === delivered && rows.every((row) => row.finished_at) && rows;
    }, 30, 'delivery');
    const bad = runs.filter((row) => row.status !== 'succeeded');
    check(!bad.length, `${bad.length} deliveries failed: ${JSON.stringify(bad[0])}`);
    return `${drafts.length} delivered`;
  };
  await step('the reels that need no answer are approved and delivered', async () => {
    const ready = report.drafts.filter((draft) => draft.button.includes('Approve reel'));
    check(ready.length > 0, 'no reel can be approved as it is');
    return deliver(ready, 'Approve');
  });
  // Whether the answer is yes is for a person who watches the reel. This only proves that a yes releases it.
  await step('the reels that ask a question are released by a yes', () =>
    deliver(report.drafts.filter((draft) => draft.button.includes('Confirm and approve')), 'Yes, approve'));
  await step('a visitor finds every delivered clip, with a price and a working preview', async () => {
    const guest = await (await browser.newContext({ viewport: { width: 390, height: 844 } })).newPage();
    guest.setDefaultTimeout(20_000);
    await guest.goto(BASE);
    await guest.locator('[data-testid^=reel-thumb]').first().waitFor();
    const { rows } = await db.query("SELECT token, full_duration_sec FROM reels WHERE status = 'published'");
    check(rows.length >= delivered, `${rows.length} clips are public, not ${delivered}`);
    for (const reel of rows) {
      const media = guest.waitForResponse((r) => r.request().resourceType() === 'media' && r.status() < 400);
      await guest.goto(`${BASE}/reel/${reel.token}`);
      await guest.getByTestId('reel-price').waitFor();
      await media;
      report.published.push(reel);
    }
    return `${rows.length} clips`;
  });
}

(async () => {
  await db.connect();
  const browser = await chromium.launch();
  let code = 0;
  try { await main(browser); } catch (error) { console.log('FAIL', String(error.message).split('\n')[0]); code = 1; }
  save();
  // The job stored its text reports in the bucket, which disappears with this machine.
  if (report.run) execFileSync('python3', [path.join(__dirname, 'save_reports.py'), report.run.id, path.join(OUT, 'diagnostics')], { stdio: 'inherit' });
  await browser.close();
  await db.end();
  process.exit(code);
})();
