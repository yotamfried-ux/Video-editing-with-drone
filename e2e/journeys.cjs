// What a customer and the operator do in the browser, against the stack that run.sh starts.
const { chromium } = require('playwright');
const { Client } = require('../web-api/node_modules/pg');
const fs = require('node:fs');
const path = require('node:path');

const OUT = process.argv[2];
const BASE = process.env.E2E_BASE_URL;
const SECRET = process.env.OPERATOR_SECRET;
const PHONE = { width: 390, height: 844 };
const DESKTOP = { width: 1280, height: 800 };
const results = [];
const pageErrors = [];
let page;

async function step(name, run) {
  try {
    await run();
    results.push(true);
    console.log('PASS', name);
  } catch (error) {
    results.push(false);
    console.log('FAIL', name, '::', String(error.message).split('\n')[0]);
    await page.screenshot({ path: path.join(OUT, `FAIL-${results.length}.png`) }).catch(() => {});
  }
}
function check(condition, message) {
  if (!condition) throw new Error(message);
}
async function newPage(browser, viewport, storageState) {
  const context = await browser.newContext({ viewport, storageState });
  const opened = await context.newPage();
  opened.setDefaultTimeout(10_000);
  opened.on('pageerror', (error) => pageErrors.push(error.message));
  opened.on('response', (r) => r.status() >= 500 && !r.url().includes('/analytics') && pageErrors.push(`${r.status()} ${r.url()}`));
  return opened;
}
const shot = (name) => page.screenshot({ path: path.join(OUT, `${name}.png`) });
const api = async (url, init = {}) => {
  const response = await fetch(BASE + url, { ...init, headers: { 'content-type': 'application/json', 'x-operator-secret': SECRET } });
  return { status: response.status, body: await response.json().catch(() => null) };
};
const approve = (body) => api('/api/operator/drafts/approve', { method: 'POST', body: JSON.stringify(body) });
const jobs = () => fs.readFileSync(process.env.E2E_JOBS_LOG, 'utf8').split('\n').filter(Boolean).map((line) => JSON.parse(line));
// Waits for the message first: it opens a moment after the server answers, and one left open covers the next screen.
async function closeMessages() {
  const ok = page.getByText('OK', { exact: true });
  await ok.first().waitFor();
  while (await ok.count()) await ok.first().click();
}
const mailDown = `${process.env.E2E_MAIL_LOG}.down`;
/** Where the button of the last message to this address leads, on the server under test. */
function linkInMail(to, screen) {
  const mails = fs.readFileSync(process.env.E2E_MAIL_LOG, 'utf8').split('\n').filter(Boolean).map((line) => JSON.parse(line));
  const mail = mails.filter((entry) => entry.to === to && entry.html.includes(`/${screen}?code=`)).pop();
  check(mail, `no ${screen} message was sent`);
  check(/@sportreel\.d2ryf\.com>$/.test(mail.from), `sent from ${mail.from}`);
  const href = new RegExp(`href="(https://sportreel\\.d2ryf\\.com/${screen}[^"]+)"`).exec(mail.html)[1].replaceAll('&amp;', '&');
  check(mail.text.includes(href), 'the plain text has no link');
  return href.replace('https://sportreel.d2ryf.com', BASE);
}
async function choose(files) {
  const chooser = page.waitForEvent('filechooser');
  await page.getByTestId('pipeline-upload-gallery').click();
  await (await chooser).setFiles(files);
}

async function customer(browser) {
  page = await newPage(browser, PHONE);
  const email = `maya-${Date.now()}@example.com`;
  const thumb = () => page.locator('[data-testid^=reel-thumb]').first();

  await step('the server says that it can check who is signed in', async () => { check((await api('/api/health')).body.signIn === 'ok', 'no'); });
  await step('a visitor lands on the clips without signing in', async () => { await page.goto(BASE); await thumb().waitFor(); });
  await step('a wrong password is explained', async () => {
    await page.goto(`${BASE}/login`);
    await page.getByTestId('login-email').fill('nobody@example.com');
    await page.getByTestId('login-password').fill('wrong-pass');
    await page.getByTestId('login-submit').click();
    await page.getByText('The email or password is not right.').first().waitFor();
  });
  await step('a password reset answers the same with or without an account, and says what to do when no e-mail comes', async () => {
    await page.getByTestId('login-forgot').click();
    check(await page.getByTestId('reset-email').inputValue() === 'nobody@example.com', 'the address has to be typed again');
    await page.getByTestId('reset-send').click();
    await page.getByTestId('reset-sent').waitFor();
    check(await page.getByTestId('reset-again').isDisabled(), 'a second e-mail can be asked for at once');
    await shot('reset-sent-phone');
    await page.getByTestId('reset-create-account').click();
    await page.getByTestId('register-email').waitFor();
    check(await page.getByTestId('register-email').inputValue() === 'nobody@example.com', 'the address was not carried to sign-up');
  });
  await step('sign-up waits for the e-mail to be verified', async () => {
    await page.goto(`${BASE}/register`);
    await page.getByTestId('register-email').fill(email);
    await page.getByTestId('register-password').fill('secret-pass1');
    await page.getByTestId('register-continue').click();
    await page.getByTestId('register-verified').click();
    await page.getByTestId('register-verify-error').waitFor();
  });
  await step('before the e-mail is confirmed a clip can still be bought, and the profile says what is missing', async () => {
    await page.goto(`${BASE}/reel/demo-reel-0001`);
    await page.getByTestId('reel-buy').waitFor();
    await page.goto(`${BASE}/profile`);
    await page.getByTestId('profile-confirm-email').click();
    await page.getByTestId('register-verified').waitFor();
  });
  await step('when our own mail is down, the sign-in service sends its message instead', async () => {
    fs.writeFileSync(mailDown, '');
    await page.getByTestId('register-resend').click();
    await page.getByText('Sent. It can take a minute to arrive.').waitFor();
    fs.rmSync(mailDown);
    check(/^503 .*\/api\/auth\/email$/.test(pageErrors.pop() ?? ''), 'our server did not say that it could not send');
    const codes = await (await fetch(`${process.env.E2E_AUTH_URL}/emulator/v1/projects/demo-sportreel/tenants/demo-tenant/oobCodes`)).json();
    check(codes.oobCodes.filter((code) => code.email === email).length === 3, 'the fallback message was not requested');
  });
  await step('the link in our e-mail confirms the address, on another device too, and sign-up goes on by itself', async () => {
    const other = await page.context().browser().newContext({ viewport: PHONE });
    const guest = await other.newPage();
    guest.setDefaultTimeout(10_000);
    const link = linkInMail(email, 'confirm-email');
    await guest.goto(link);
    await guest.getByTestId('confirm-email-submit').waitFor();
    await guest.screenshot({ path: path.join(OUT, 'confirm-email-phone.png') });
    await guest.getByTestId('confirm-email-submit').click();
    await guest.getByTestId('confirm-email-next').waitFor();
    await guest.goto(link);
    await guest.getByTestId('confirm-email-submit').click();
    await guest.getByTestId('confirm-email-error').waitFor();
    await other.close();
    await page.getByTestId('register-name').waitFor({ timeout: 15_000 });
    await page.getByTestId('register-name').fill('Maya Levi');
    await page.getByTestId('register-finish').click();
    await thumb().waitFor();
    await shot('discover-phone');
  });
  await step('a reload keeps the customer signed in, with their name', async () => {
    await page.goto(`${BASE}/profile`);
    await page.getByText('Maya Levi').first().waitFor();
    check(await page.getByTestId('profile-confirm-email').count() === 0, 'a confirmed account is asked to confirm');
  });
  await step('a new name is kept', async () => {
    await page.getByTestId('profile-name-input').fill('Maya L');
    const saved = page.waitForResponse((r) => r.url().includes('/api/me/profile') && r.request().method() !== 'GET');
    await page.getByTestId('profile-save-name').click();
    await saved;
    await page.reload();
    await page.getByText('Maya L', { exact: true }).first().waitFor();
  });
  await step('someone who forgot the password gets a link that sets a new one', async () => {
    const other = await page.context().browser().newContext({ viewport: { width: 667, height: 375 } });
    const guest = await other.newPage();
    guest.setDefaultTimeout(10_000);
    await guest.goto(`${BASE}/reset`);
    await guest.getByTestId('reset-email').fill(email);
    await guest.getByTestId('reset-send').click();
    await guest.getByTestId('reset-sent').waitFor();
    await guest.goto(linkInMail(email, 'new-password'));
    await guest.getByText(email).waitFor();
    await guest.getByTestId('new-password-input').fill('another-pass2');
    await guest.screenshot({ path: path.join(OUT, 'new-password-landscape.png') });
    await guest.getByTestId('new-password-save').click();
    await guest.getByTestId('new-password-login').click();
    check(await guest.getByTestId('login-email').inputValue() === email, 'the address has to be typed again');
    await guest.getByTestId('login-password').fill('another-pass2');
    await guest.getByTestId('login-password').press('Enter');
    await guest.locator('[data-testid^=reel-thumb]').first().waitFor();
    await other.close();
    // A new password signs every other device out, this one included.
    await page.goto(`${BASE}/login`);
    await page.getByTestId('login-email').fill(email);
    await page.getByTestId('login-password').fill('another-pass2');
    await page.getByTestId('login-submit').click();
    await thumb().waitFor();
  });
  await step('a support question is sent', async () => {
    await page.goto(`${BASE}/support/new`);
    await page.locator('textarea').first().fill('Where is my clip?');
    const sent = page.waitForResponse((r) => r.url().includes('/api/support/tickets') && r.request().method() === 'POST');
    await page.locator('[data-testid*=send],[data-testid*=submit]').first().click();
    check((await sent).status() === 201, 'the question was not stored');
  });
  await step('the preview plays and can be paused', async () => {
    await page.goto(`${BASE}/reel/demo-reel-0001`);
    await page.getByTestId('reel-price').waitFor();
    await page.waitForFunction(() => { const v = document.querySelector('video'); return v && !v.paused && v.currentTime > 0; });
    await page.getByTestId('player-toggle').click();
    await page.waitForFunction(() => document.querySelector('video').paused);
    await shot('reel-phone');
  });
  await step('buying leads to the payment step', async () => {
    await page.getByTestId('reel-buy').click();
    await page.getByTestId('checkout-continue').waitFor();
  });
  await step('sold and missing clips are explained', async () => {
    await page.goto(`${BASE}/reel/demo-reel-0007`);
    await page.getByTestId('reel-sold').waitFor();
    await page.goto(`${BASE}/reel/does-not-exist`);
    await page.getByText('Clip unavailable').waitFor();
  });
  return page;
}

async function operator(browser, signedIn) {
  page = await newPage(browser, DESKTOP, await signedIn.context().storageState({ indexedDB: true }));
  const open = (screen) => page.getByTestId(`operator-nav-${screen}`).click();

  // After a reload the console is locked; the secret is still stored on the device.
  const unlock = async () => {
    await page.goto(`${BASE}/profile`);
    const logo = page.getByTestId('profile-operator-entry');
    for (let i = 0; i < 5; i += 1) await logo.click();
    await page.getByTestId('operator-nav-pipeline').first().waitFor();
    await open('pipeline');
  };
  await step('the operator unlocks the console with the secret', async () => {
    await page.goto(`${BASE}/profile`);
    const logo = page.getByTestId('profile-operator-entry');
    for (let i = 0; i < 5; i += 1) await logo.click();
    await page.getByTestId('operator-secret-input').fill(SECRET);
    await page.getByTestId('operator-secret-save').click();
    await page.getByText('Secret is configured on this device').waitFor();
  });
  for (const screen of ['analytics', 'pricing', 'reels', 'athletes', 'support', 'pipeline', 'review']) {
    await step(`the ${screen} screen loads its data`, async () => {
      await open(screen);
      await page.waitForURL(new RegExp(screen));
      await page.waitForLoadState('networkidle').catch(() => {});
      check(await page.getByTestId('operator-load-error').count() === 0, 'the screen shows a loading error');
    });
  }
  await step('a price is checked and stored in agorot', async () => {
    await open('pricing');
    const input = page.getByTestId('pricing-input-cycling');
    await input.fill('1');
    check(await page.getByTestId('pricing-save-cycling').isDisabled(), 'a price under 2 shekels can be saved');
    await input.fill('64.5');
    const saved = page.waitForResponse((r) => r.url().includes('/api/pricing') && r.request().method() === 'POST');
    await page.getByTestId('pricing-save-cycling').click();
    check((await saved).ok(), 'the price was refused');
    const { body } = await api('/api/pricing');
    check(body.pricing.find((row) => row.sport === 'cycling').price_ils === 6450, 'another price was stored');
  });
  await step('a support reply is stored', async () => {
    await open('support');
    await page.getByLabel('Reply').first().fill('We are on it');
    const sent = page.waitForResponse((r) => r.request().method() === 'PATCH');
    await page.getByText('Send Reply').first().click();
    check((await sent).ok(), 'the reply was refused');
  });

  await step('a small video is uploaded and verified', async () => {
    await open('pipeline');
    await choose({ name: 'DJI_0001.mp4', mimeType: 'video/mp4', buffer: Buffer.alloc(200_000, 7) });
    await page.getByTestId('upload-item-status-verified').waitFor({ timeout: 30_000 });
    await closeMessages();
  });
  await step('large videos are sent in parts, with a request to keep the tab open', async () => {
    const files = [['big-1.mp4', 40, 5], ['big-2.mp4', 33, 6]].map(([name, megabytes, fill]) => {
      const file = path.join(OUT, name);
      fs.writeFileSync(file, Buffer.alloc(megabytes * 1_048_576, fill));
      return file;
    });
    const parts = [];
    page.on('request', (r) => r.method() === 'PUT' && r.url().includes('partNumber=') && parts.push(r.url()));
    await choose(files);
    await page.getByTestId('pipeline-upload-keep-open').waitFor();
    await page.getByTestId('upload-item-status-verified').nth(1).waitFor({ timeout: 45_000 });
    files.forEach((file) => fs.rmSync(file));
    check(parts.length > 2, `only ${parts.length} parts were sent`);
    await shot('upload-desktop');
    await closeMessages();
  });
  await step('a cut upload goes on in parallel on other screens, and continues after the tab was closed', async () => {
    const names = ['cut-1.mp4', 'cut-2.mp4'];
    const files = names.map((name, index) => {
      const file = path.join(OUT, name);
      fs.writeFileSync(file, Buffer.alloc((index ? 50 : 90) * 1_048_576, 8 + index));
      return file;
    });
    const sent = [];
    let travelling = 0;
    let most = 0;
    let cut = true;
    await page.route(/partNumber=/, async (route) => {
      const url = new URL(route.request().url());
      const part = `${url.pathname.slice(-9)}#${url.searchParams.get('partNumber')}`;
      most = Math.max(most, travelling += 1);
      if (cut && !part.endsWith('#1')) return; // never answered: the line is cut after the first part of each video
      await new Promise((resolve) => setTimeout(resolve, 300));
      sent.push(part);
      await route.continue().catch(() => {});
      travelling -= 1;
    });
    // A short loss of the connection before a video starts must not fail it.
    let lost = 3;
    await page.route(/multipart\/start$/, (route) => ((lost -= 1) >= 0 ? route.abort('internetdisconnected') : route.continue()));
    const reserved = [];
    page.on('request', (r) => r.method() === 'POST' && r.url().endsWith('/operator/upload/batch') && reserved.push(r.postDataJSON().batch_id));
    await choose(files);
    await open('pricing');
    await page.getByTestId('upload-banner').waitFor();
    for (let i = 0; i < 80 && (sent.length < 2 || most < 5); i += 1) await page.waitForTimeout(250);
    check(sent.length === 2 && most >= 5, `${sent.length} parts arrived, ${most} travelled together`);
    await page.waitForTimeout(1500); // the arrived parts are written down
    await shot('upload-banner-desktop');
    await open('pipeline');
    await page.getByText('cut-1.mp4').waitFor();
    page.once('dialog', (dialog) => dialog.accept());
    await page.reload();
    cut = false;
    if (!/pipeline/.test(page.url()) || !(await page.getByTestId('pipeline-upload-gallery').isVisible().catch(() => false))) await unlock();
    await page.getByTestId('pipeline-upload-stopped').waitFor();
    await choose(files);
    await page.getByTestId('upload-item-status-verified').nth(1).waitFor({ timeout: 60_000 });
    await page.unroute(/partNumber=/);
    await page.unroute(/multipart\/start$/);
    check(lost < 0, 'the connection was not lost');
    files.forEach((file) => fs.rmSync(file));
    check(reserved.length === 1, 'the continued upload opened a second batch');
    check(new Set(sent).size === sent.length, 'a part that had arrived was sent again');
    await closeMessages();
  });
  await step('a run is requested once, and a second one is refused', async () => {
    await page.getByTestId('pipeline-run').click();
    await page.getByTestId('confirm-dialog-host').waitFor();
    await closeMessages();
    check(jobs().filter((job) => job.PIPELINE_MODE === 'run' && job.TRACKED_RUN_ID).length === 1, 'the pipeline job was not requested once');
    check((await api('/api/operator/pipeline/start-raw', { method: 'POST' })).status === 409, 'a second run was accepted');
    const { runs } = (await api('/api/operator/pipeline/runs')).body;
    const asked = runs.find((run) => run.meta?.requested_by === 'operator_app' && run.status === 'queued');
    check(asked?.meta.batch_id && asked.input_files.length === 2, 'the run is not limited to the two uploaded videos');
  });
  await step('without a new upload, the run button asks before it takes every waiting video', async () => {
    const before = jobs().length;
    await page.getByTestId('pipeline-run').click();
    await page.getByText('Which videos?', { exact: true }).waitFor();
    await page.getByText('Everything waiting', { exact: true }).waitFor();
    await page.getByText('Cancel', { exact: true }).last().click();
    check(jobs().length === before, 'a run was started without an answer');
  });

  const mixed = 'review/surf_two_videos_part1.mp4';
  await step('a draft is refused when it failed QA or its athlete was not confirmed', async () => {
    check((await approve({ file_id: 'review/surf_dan_part1.mp4', confirmed_for: 'r3' })).status === 409, 'a failed draft was approved');
    check((await approve({ file_id: mixed })).status === 409, 'approved without an answer');
    check((await approve({ file_id: mixed, confirmed_for: 'older' })).status === 409, 'approved with an answer about another version');
  });
  await step('a draft is watched in its light copy, never in the copy of an older version', async () => {
    const { drafts } = (await api('/api/operator/drafts')).body;
    const plays = (name) => new URL(drafts.find((draft) => draft.name === name).watch_url).pathname;
    check(plays('surf_maya_part1.mp4').includes('/previews/review/'), 'the light copy is not used');
    check(plays('surf_dan_part1.mp4').endsWith('/review/surf_dan_part1.mp4') && !plays('surf_dan_part1.mp4').includes('previews'), 'an old copy is used');
  });
  await step('the operator approves a draft', async () => {
    await open('review');
    await page.getByTestId('review-approve-surf_maya_part1_mp4').click();
    const approved = page.waitForResponse((r) => r.url().includes('/drafts/approve'));
    await page.getByText('Approve', { exact: true }).last().click();
    check((await approved).ok(), 'the approval was refused');
    await closeMessages();
  });
  await step('the operator confirms that one athlete is in both videos', async () => {
    await shot('review-desktop');
    await page.getByTestId('review-approve-surf_two_videos_part1_mp4').click();
    const approved = page.waitForResponse((r) => r.url().includes('/drafts/approve'));
    await page.getByText('Yes, approve').last().click();
    check((await approved).ok(), 'the approval was refused');
    await closeMessages();
    const delivered = jobs().filter((job) => job.PIPELINE_MODE === 'deliver').map((job) => job.DELIVERY_APPROVED_FILE_NAME);
    check(delivered.length === 2, `delivery was requested for ${JSON.stringify(delivered)}`);
  });
  await step('the operator confirms a ride the tracker lost for a moment', async () => {
    const id = 'review/surf_lost_track_part1.mp4';
    check((await approve({ file_id: id })).status === 409, 'approved without an answer');
    check((await approve({ file_id: id, confirmed_for: 'r4' })).status === 200, 'the approval was refused');
  });
  await step('a failed request is shown, and trying again works', async () => {
    await page.route('**/api/analytics', (route) => route.fulfill({ status: 500, contentType: 'application/json', body: '{"error":"boom"}' }));
    await open('analytics');
    await page.getByTestId('operator-load-error').first().waitFor();
    await page.unroute('**/api/analytics');
    await page.getByText('Try Again').first().click();
    await page.getByText('Conversion Funnel').waitFor();
  });
  await step('cleaning removes unsold videos after a confirmation, and never an original or a paid clip', async () => {
    const db = new Client({ connectionString: process.env.DATABASE_URL });
    await db.connect();
    await db.query("UPDATE pipeline_runs SET status = 'succeeded', finished_at = now()");
    // The end of a real job also closes the batch of its run (finalize_upload_batch.py).
    await db.query("UPDATE upload_batches SET state = 'completed' WHERE state = 'running'");
    await db.query("UPDATE delivery_runs SET status = 'failed', finished_at = now()");
    await db.end();
    const stored = async (prefix) => (await (await fetch(`${process.env.R2_ENDPOINT_URL}/${process.env.R2_BUCKET}?list-type=2&prefix=${prefix}`)).text()).split('<Key>').length - 1;
    const originals = await stored('raw/');
    check(originals === 5 && await stored('review/') > 0, 'the uploads and drafts are not in storage');
    await open('pipeline');
    await page.getByTestId('clean-video-storage-open').click();
    await page.getByTestId('clean-video-storage-preview').waitFor();
    await page.getByTestId('clean-video-storage-understand').click();
    await page.getByTestId('clean-video-storage-confirm').click();
    await page.getByTestId('clean-video-storage-success').waitFor({ timeout: 30_000 });
    check(await stored('review/') === 0, 'drafts are still in storage');
    check(await stored('reels/') === 4, `${await stored('reels/')} clip files are left, not the 4 of the sold clip and the one being paid for`);
    for (const file of ['6_preview', '6_full', '7_preview', '7_full']) check(await stored(`reels/2026-12-20/${file}.mp4`) === 1, `${file} is gone`);
    check(await stored('raw/') === originals, 'original videos were deleted');
    await page.getByTestId('clean-video-storage-done').click();
  });
  await page.setViewportSize(PHONE);
  await step('the chosen operator screen is visible in the menu of a phone', async () => {
    await open('support');
    await page.waitForURL(/support/);
    await page.waitForTimeout(500);
    const box = await page.getByTestId('operator-nav-support').last().boundingBox();
    check(box && box.x >= 0 && box.x + box.width <= PHONE.width, 'the chosen entry is outside the screen');
  });
  await step('the operator screens fit a phone', async () => {
    for (const screen of ['pipeline', 'review']) {
      await open(screen);
      await page.waitForLoadState('networkidle').catch(() => {});
      const wide = await page.evaluate(() => document.documentElement.scrollWidth - window.innerWidth);
      check(wide <= 0, `${screen} is ${wide}px too wide`);
      await shot(`${screen}-phone`);
    }
  });
}

async function afterPayment(signedIn) {
  page = signedIn;
  await step('the payment page waits for confirmation, then offers the download', async () => {
    let asked = 0;
    await page.route('**/api/checkout/session?*', (route) => {
      asked += 1;
      const body = asked < 2 ? { paid: false, status: 'checkout_created' } : { paid: true, delivery_ready: true, download_url: `${BASE}/x` };
      return route.fulfill({ contentType: 'application/json', body: JSON.stringify(body) });
    });
    await page.goto(`${BASE}/checkout/success?session_id=cs_1`);
    await page.getByText('Confirming your payment').waitFor();
    await page.getByText('Download full clip').waitFor();
    await page.goto(`${BASE}/checkout/cancel`);
    await page.getByText('No charge was made').waitFor();
  });
  await step('signing out works', async () => {
    await page.goto(`${BASE}/profile`);
    await page.getByTestId('profile-sign-out').click();
    await page.getByText('Sign in to view your profile').waitFor();
  });
}

(async () => {
  const browser = await chromium.launch();
  const signedIn = await customer(browser);
  await operator(browser, signedIn);
  await afterPayment(signedIn);
  await browser.close();
  const errors = [...new Set(pageErrors)];
  if (errors.length) console.log(`Unexpected page errors:\n${errors.join('\n')}`);
  console.log(`${results.filter(Boolean).length}/${results.length} journeys passed`);
  process.exit(results.every(Boolean) && !errors.length ? 0 : 1);
})().catch((error) => { console.error(error); process.exit(1); });
