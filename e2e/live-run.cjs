// Runs the deployed pipeline on a few videos, through the live site, in a real browser.
//   node e2e/live-run.cjs inspect OUT          read the latest runs and drafts; changes nothing
//   node e2e/live-run.cjs run OUT FOOTAGE_DIR  upload the videos as one batch, start the pipeline, check its drafts
//   node e2e/live-run.cjs retry OUT RUN_ID     run a failed run again on the same upload, check its drafts
// A run leaves its upload, run and drafts on the site. It approves, publishes and deletes nothing.
// It prints text only, without addresses: the log is public and a signed address opens the footage.
const { chromium } = require('playwright');
const fs = require('node:fs');
const path = require('node:path');

const [mode, OUT, TARGET] = process.argv.slice(2);
const BASE = (process.env.LIVE_URL || '').replace(/\/$/, '');
const SECRET = process.env.OPERATOR_SECRET;
const RUN_MINUTES = Number(process.env.LIVE_RUN_MINUTES || 90);
const ENDED = ['succeeded', 'failed', 'no_input', 'no_reviewable_drafts', 'dispatch_failed', 'cancelled'];

const sleep = (ms) => new Promise((resolve) => setTimeout(resolve, ms));
const plain = (value) => String(value ?? '').replace(/https?:\/\/\S+/g, '[address]').slice(0, 1500);
function check(condition, message) { if (!condition) throw new Error(message); }

async function api(url, body) {
  const response = await fetch(`${BASE}/api/operator/${url}`, {
    method: body ? 'POST' : 'GET',
    headers: { 'x-operator-secret': SECRET, 'content-type': 'application/json' },
    body: body && JSON.stringify(body),
    signal: AbortSignal.timeout(90_000),
  });
  const text = await response.text();
  let answer = {};
  try { answer = JSON.parse(text); } catch { /* an HTML error page */ }
  check(response.ok, `${url} answered ${response.status}: ${plain(answer.error ?? text.slice(0, 200))}`);
  return answer;
}

const describe = (run) => ({
  id: run.id, status: run.status, stage: run.stage, progress: run.progress, error: plain(run.error) || null,
  videos: run.input_files?.length ?? 0, drafts: run.output_drafts?.length ?? 0, queued_at: run.queued_at, finished_at: run.finished_at,
});

async function inspect() {
  const { runs } = await api('pipeline/runs?limit=10');
  const { drafts } = await api('drafts');
  const { batches } = await api('upload/batch');
  const report = { runs: runs.map(describe), drafts: drafts.length, waiting_batches: batches?.length ?? 0 };
  console.log(JSON.stringify(report, null, 1));
  return { ...report, latest_run: runs[0]?.id };
}

// The upload of the app (mobile/src/features/operator), from a page of the site: same routes, browser rules included.
async function upload(page, files) {
  const batch = await api('upload/batch', { additional_file_count: files.length });
  await page.goto(`${BASE}/discover`);
  await page.evaluate(() => {
    const input = Object.assign(document.createElement('input'), { type: 'file', id: 'live-run-files', multiple: true });
    document.body.append(input);
  });
  await page.locator('#live-run-files').setInputFiles(files);
  for (const [index, file] of files.entries()) {
    const sent = await page.evaluate(async ({ index, batchId, secret, clientId }) => {
      const source = document.getElementById('live-run-files').files[index];
      const call = async (route, body) => {
        const response = await fetch(`/api/operator/upload/multipart/${route}`, {
          method: 'POST', headers: { 'content-type': 'application/json', 'x-operator-secret': secret }, body: JSON.stringify(body),
        });
        const answer = await response.json().catch(() => ({}));
        if (!response.ok) throw new Error(`${route} answered ${response.status}: ${answer.error}`);
        return answer;
      };
      const session = await call('start', {
        client_upload_id: clientId, filename: source.name, mimeType: source.type || 'video/mp4', size: source.size,
        batch_id: batchId, local_cleanup_required: false,
      });
      for (let part = 1; part <= session.expected_part_count; part += 1) {
        const from = (part - 1) * session.part_size_bytes;
        const body = source.slice(from, from + session.part_size_bytes);
        const target = await call('part-url', { upload_id: session.upload_id, part_number: part });
        const put = await fetch(target.upload_url, { method: 'PUT', body });
        if (!put.ok) throw new Error(`storage answered ${put.status} to part ${part}`);
        const etag = put.headers.get('etag');
        if (!etag) throw new Error('the browser may not read the ETag of a part');
        await call('record-part', { upload_id: session.upload_id, part_number: part, etag, size_bytes: body.size });
      }
      const done = await call('complete', { upload_id: session.upload_id });
      return { status: done.upload_status, bytes: done.verified_size_bytes, size: source.size };
    }, { index, batchId: batch.batch_id, secret: SECRET, clientId: `live-run-${Date.now()}-${index}` });
    check(sent.status === 'verified' && sent.bytes === sent.size, `upload ${index + 1} ended as ${sent.status}`);
    console.log(`PASS uploaded and verified ${path.basename(file)}, ${Math.round(sent.size / 1e6)} MB`);
  }
  return batch.batch_id;
}

async function follow(runId) {
  let last = '';
  for (const end = Date.now() + RUN_MINUTES * 60_000; Date.now() < end; await sleep(20_000)) {
    let run;
    try { run = (await api('pipeline/runs?limit=10')).runs.find((item) => item.id === runId); } catch (error) {
      console.log('status not read, asking again:', plain(error.message));
      continue;
    }
    check(run, 'the run is not in the list');
    const now = `${run.status} ${run.stage} ${Math.round(Number(run.progress || 0) * 100)}%`;
    if (now !== last) console.log(new Date().toISOString().slice(11, 19), now);
    last = now;
    if (ENDED.includes(run.status)) return run;
  }
  throw new Error(`the run took more than ${RUN_MINUTES} minutes (${last})`);
}

async function checkDrafts(page, before) {
  const drafts = (await api('drafts')).drafts.filter((draft) => !before.has(draft.id));
  check(drafts.length > 0, 'the run left no draft on the review screen');
  const report = [];
  for (const draft of drafts) {
    const seconds = await page.evaluate((src) => new Promise((resolve) => {
      const video = Object.assign(document.createElement('video'), { preload: 'metadata', src });
      video.onloadedmetadata = () => resolve(video.duration);
      video.onerror = () => resolve(0);
      setTimeout(() => resolve(0), 60_000);
    }), draft.watch_url);
    const reasons = draft.authoritative_publishability?.approval_blocked_reasons ?? null;
    report.push({ name: draft.name, seconds, questions: draft.operator_questions, reasons });
    console.log(`${seconds > 0 ? 'PASS' : 'FAIL'} ${draft.name} plays, ${seconds.toFixed(1)} s, ${JSON.stringify(reasons)}`);
  }
  return report;
}

async function run() {
  const files = mode === 'retry' ? [] : fs.readdirSync(TARGET).filter((name) => /\.(mp4|mov|m4v)$/i.test(name)).sort().map((name) => path.join(TARGET, name));
  check(mode === 'retry' || files.length > 0, 'no videos');
  const { runs } = await api('pipeline/runs?limit=10');
  const active = runs.find((item) => !item.finished_at && ['queued', 'running'].includes(item.status));
  check(!active, `a run is active (${active?.id}); nothing was uploaded`);
  const before = new Set((await api('drafts')).drafts.map((draft) => draft.id));
  const report = {};
  const save = () => fs.writeFileSync(path.join(OUT, 'live-run.json'), JSON.stringify(report, null, 1));
  const browser = await chromium.launch();
  try {
    const page = await browser.newPage();
    if (mode === 'retry') {
      report.batch = runs.find((item) => item.id === TARGET)?.meta?.batch_id;
      check(report.batch, 'the run is not in the list, or has no batch');
      // A batch that is ready again gets a new run.
      const again = await api('pipeline/retry', { pipeline_run_id: TARGET, batch_id: report.batch }).catch((error) => {
        console.log(plain(error.message));
        return api('pipeline/start', { batch_id: report.batch });
      });
      report.latest_run = again.pipeline_run_id;
      await page.goto(`${BASE}/discover`);
    } else {
      report.batch = await upload(page, files);
      report.latest_run = (await api('pipeline/start', { batch_id: report.batch })).pipeline_run_id;
    }
    save();
    console.log('PASS started run', report.latest_run);
    const ended = await follow(report.latest_run);
    report.run = describe(ended);
    save();
    console.log(JSON.stringify(report.run, null, 1));
    check(ended.status === 'succeeded', `the run ended as ${ended.status}`);
    report.drafts = await checkDrafts(page, before);
    check(report.drafts.every((draft) => draft.seconds > 0), 'a draft does not play');
  } finally { save(); await browser.close(); }
}

(async () => {
  check(/^https:\/\//.test(BASE) && SECRET && ['inspect', 'run', 'retry'].includes(mode), 'usage: live-run.cjs inspect|run|retry OUT [FOOTAGE|RUN_ID]');
  fs.mkdirSync(OUT, { recursive: true });
  if (mode !== 'inspect') await run();
  else fs.writeFileSync(path.join(OUT, 'live-run.json'), JSON.stringify(await inspect(), null, 1));
})().catch((error) => { console.log('FAIL', plain(error.message)); process.exitCode = 1; });
