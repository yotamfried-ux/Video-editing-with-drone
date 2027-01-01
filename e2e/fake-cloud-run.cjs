// Preloaded into the web server under test: answers for the Google metadata server, the Cloud Run API and the mail
// service, and records the job settings and messages that the app asked for. Every other request goes out as usual.
// With E2E_RUN_JOB set (full-run.cjs), the requested job really runs, by that command.
const fs = require('node:fs');
const { spawn } = require('node:child_process');

const real = globalThis.fetch;
globalThis.fetch = async (input, init) => {
  const { origin } = new URL(String(input?.url ?? input));
  if (origin === 'http://metadata.google.internal') return Response.json({ access_token: 'test' });
  if (origin === 'https://run.googleapis.com') {
    const { env } = JSON.parse(init.body).overrides.containerOverrides[0];
    const job = Object.fromEntries(env.map(({ name, value }) => [name, value]));
    fs.appendFileSync(process.env.E2E_JOBS_LOG, `${JSON.stringify(job)}\n`);
    if (process.env.E2E_RUN_JOB) {
      const log = fs.openSync(`${process.env.E2E_JOBS_LOG}.${job.PIPELINE_MODE}-${job.TRACKED_RUN_ID || job.DELIVERY_RUN_ID}.txt`, 'a');
      spawn('bash', [process.env.E2E_RUN_JOB, ...Object.keys(job)], { env: { ...process.env, ...job, NODE_OPTIONS: '' }, stdio: ['ignore', log, log] });
    }
    return Response.json({});
  }
  if (origin === 'https://api.resend.com') {
    if (fs.existsSync(`${process.env.E2E_MAIL_LOG}.down`)) return Response.json({ name: 'validation_error', message: 'down', statusCode: 403 }, { status: 403 });
    fs.appendFileSync(process.env.E2E_MAIL_LOG, `${init.body}\n`);
    return Response.json({ id: 'e2e-message' });
  }
  return real(input, init);
};
