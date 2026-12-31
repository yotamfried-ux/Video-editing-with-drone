// Preloaded into the web server under test: answers for the Google metadata server, the Cloud Run API and the mail
// service, and records the job settings and messages that the app asked for. Every other request goes out as usual.
const fs = require('node:fs');

const real = globalThis.fetch;
globalThis.fetch = async (input, init) => {
  const { origin } = new URL(String(input?.url ?? input));
  if (origin === 'http://metadata.google.internal') return Response.json({ access_token: 'test' });
  if (origin === 'https://run.googleapis.com') {
    const { env } = JSON.parse(init.body).overrides.containerOverrides[0];
    const job = Object.fromEntries(env.map(({ name, value }) => [name, value]));
    fs.appendFileSync(process.env.E2E_JOBS_LOG, `${JSON.stringify(job)}\n`);
    return Response.json({});
  }
  if (origin === 'https://api.resend.com') {
    if (fs.existsSync(`${process.env.E2E_MAIL_LOG}.down`)) return Response.json({ name: 'validation_error', message: 'down', statusCode: 403 }, { status: 403 });
    fs.appendFileSync(process.env.E2E_MAIL_LOG, `${init.body}\n`);
    return Response.json({ id: 'e2e-message' });
  }
  return real(input, init);
};
