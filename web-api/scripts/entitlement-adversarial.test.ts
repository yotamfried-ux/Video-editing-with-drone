/**
 * Adversarial entitlement tests: Discover -> preview -> checkout -> payment -> entitlement -> full reel.
 *
 * The real route handlers run against a real PostgreSQL built from the repository migrations, real local R2
 * URL signing, the real Firebase Admin token checks (against an in-process stand-in for the Identity Platform
 * REST API) and a fake Stripe API. Nothing is mocked inside the handlers. Webhook signatures are real Stripe
 * signatures.
 *
 * Run (from web-api/):
 *   scripts/prepare-test-db.sh sportreel_test
 *   TEST_DATABASE_URL=postgresql://postgres@127.0.0.1:5432/sportreel_test NODE_ENV=test \
 *     npx -y tsx --test scripts/entitlement-adversarial.test.ts
 */
import assert from 'node:assert/strict';
import http from 'node:http';
import { after, before, test } from 'node:test';
import type { AddressInfo } from 'node:net';
import { Pool } from 'pg';
import Stripe from 'stripe';
import { NextRequest } from 'next/server';

type Row = Record<string, any>;

const TEST_DATABASE_URL = process.env.TEST_DATABASE_URL ?? '';
if (!/\/[a-z0-9_]+_test(\?|$)/i.test(TEST_DATABASE_URL)) {
  throw new Error('Set TEST_DATABASE_URL to a disposable database whose name ends in _test.');
}
const pool = new Pool({ connectionString: TEST_DATABASE_URL });
const rows = async (sql: string, values: unknown[] = []): Promise<Row[]> => (await pool.query(sql, values)).rows;
const count = async (table: string): Promise<number> => (await rows(`SELECT count(*)::int AS n FROM ${table}`))[0].n;

const REEL = '00000000-0000-4000-8000-0000000000a1';
const REEL_NO_FULL = '00000000-0000-4000-8000-0000000000a2';
const PURCHASE = '00000000-0000-4000-8000-0000000000b1';
const PURCHASE_NO_FULL = '00000000-0000-4000-8000-0000000000b2';
const ATHLETE = '00000000-0000-4000-8000-0000000000c1';
const BUYER = '00000000-0000-4000-8000-0000000000d1';
const OTHER = '00000000-0000-4000-8000-0000000000d2';
const TOKEN = 'reeltoken-0001';
const TOKEN_NO_FULL = 'reeltoken-0002';
const WEBHOOK_SECRET = 'adversarial_test_signing_secret_not_used_in_production';
const PROJECT = 'demo-sportreel';
const TENANT = 'sportreel-test-tenant';

const stripeSessions: Record<string, Row> = {};
const emails: Row[] = [];
let mailDown = false;
/** Identity Platform accounts, by uid. */
const ACCOUNTS = new Set(['uid-buyer', 'uid-other', 'uid-unverified', 'uid-phone']);

/** An ID token in the unsigned form the Admin SDK accepts only when it is pointed at an emulator host. */
function idToken(uid: string, over: { tenant?: string; verified?: boolean; provider?: string } = {}): string {
  const now = Math.floor(Date.now() / 1000);
  const part = (value: object) => Buffer.from(JSON.stringify(value)).toString('base64url');
  return `${part({ alg: 'none', typ: 'JWT' })}.${part({
    iss: `https://securetoken.google.com/${PROJECT}`, aud: PROJECT, sub: uid, user_id: uid,
    iat: now - 10, auth_time: now - 10, exp: now + 3600,
    email: `${uid}@example.com`, email_verified: over.verified ?? true,
    firebase: { tenant: over.tenant ?? TENANT, sign_in_provider: over.provider ?? 'password', identities: {} },
  })}.`;
}
const BUYER_JWT = idToken('uid-buyer');
const OTHER_JWT = idToken('uid-other');

async function reset() {
  for (const key of Object.keys(stripeSessions)) delete stripeSessions[key];
  await pool.query(`TRUNCATE public.reels, public.purchases, public.athletes, public.athlete_follows,
    public.analytics_events, public.app_users, public.api_rate_limit_windows CASCADE`);
  await pool.query(`INSERT INTO public.app_users (id, tenant_id, firebase_uid, email) VALUES
    ($1, $3, 'uid-buyer', 'uid-buyer@example.com'), ($2, $3, 'uid-other', 'uid-other@example.com')`, [BUYER, OTHER, TENANT]);
  await pool.query(`INSERT INTO public.athletes (id, label) VALUES ($1, 'surfer')`, [ATHLETE]);
  await pool.query(`INSERT INTO public.reels (id, token, status, expires_at, athlete_id, sport, recording_date, storage_path,
      full_storage_path, preview_duration_sec, full_duration_sec) VALUES
    ($1, $2, 'published', now() + interval '1 day', $3, 'surfing', '2026-11-14', '2026-11-14/a1_preview.mp4', '2026-11-14/a1_full.mp4', 10, 25),
    ($4, $5, 'sold', now() + interval '1 day', NULL, 'surfing', '2026-11-14', '2026-11-14/a2_preview.mp4', NULL, NULL, NULL)`,
  [REEL, TOKEN, ATHLETE, REEL_NO_FULL, TOKEN_NO_FULL]);
  await pool.query(`INSERT INTO public.purchases (id, reel_id, token, status, user_id, stripe_checkout_session_id, amount_ils)
    VALUES ($1, $2, $3, 'checkout_created', $4, 'cs_test_1', 4900)`, [PURCHASE, REEL, TOKEN, BUYER]);
  await pool.query(`INSERT INTO public.pricing (sport, price_ils) VALUES ('surfing', 7900)
    ON CONFLICT (sport) DO UPDATE SET price_ils = 7900`);
  stripeSessions.cs_test_1 = { id: 'cs_test_1', object: 'checkout.session', payment_status: 'unpaid',
    metadata: { purchase_id: PURCHASE, reel_id: REEL } };
}

const server = http.createServer(async (req, res) => {
  const url = new URL(req.url ?? '/', 'http://fake');
  const chunks: Buffer[] = [];
  for await (const chunk of req) chunks.push(chunk as Buffer);
  const raw = Buffer.concat(chunks).toString('utf8');
  const send = (status: number, payload: unknown) => {
    res.writeHead(status, { 'content-type': 'application/json' });
    res.end(JSON.stringify(payload));
  };
  if (req.method === 'POST' && url.pathname === '/v1/checkout/sessions') {
    const form = new URLSearchParams(raw);
    const id = `cs_test_created_${Object.keys(stripeSessions).length + 1}`;
    stripeSessions[id] = { id, object: 'checkout.session', payment_status: 'unpaid', url: `https://checkout.stripe.com/c/pay/${id}`,
      amount: form.get('line_items[0][price_data][unit_amount]'),
      metadata: { purchase_id: form.get('metadata[purchase_id]'), reel_id: form.get('metadata[reel_id]') } };
    return send(200, stripeSessions[id]);
  }
  if (url.pathname.startsWith('/v1/checkout/sessions/')) {
    const found = stripeSessions[url.pathname.split('/').pop()!];
    return found ? send(200, found) : send(404, { error: { type: 'invalid_request_error', message: 'No such session' } });
  }
  if (req.method === 'POST' && url.pathname === '/emails') {
    if (mailDown) return send(500, { name: 'application_error', message: 'provider down', statusCode: 500 });
    emails.push(JSON.parse(raw));
    return send(200, { id: `mail-${emails.length}` });
  }
  if (url.pathname.endsWith(`/tenants/${TENANT}/accounts:lookup`)) {
    const uid = (JSON.parse(raw || '{}').localId ?? [])[0];
    return send(200, ACCOUNTS.has(uid)
      ? { users: [{ localId: uid, email: `${uid}@example.com`, emailVerified: uid !== 'uid-unverified', validSince: '1', tenantId: TENANT }] }
      : {});
  }
  return send(404, { error: { message: `fake: no handler for ${req.method} ${url.pathname}` } });
});

let stream: typeof import('../src/app/api/stream/[token]/route');
let ownership: typeof import('../src/app/api/reels/[token]/ownership/route');
let follow: typeof import('../src/app/api/reels/[token]/follow/route');
let checkout: typeof import('../src/app/api/checkout/[token]/route');
let session: typeof import('../src/app/api/checkout/session/route');
let sessions: typeof import('../src/app/api/sessions/route');
let analytics: typeof import('../src/app/api/analytics/route');
let pricing: typeof import('../src/app/api/pricing/route');
let notify: typeof import('../src/app/api/operator/reels/notify-followers/route');
let support: typeof import('../src/app/api/support/[id]/route');
let webhook: typeof import('../src/app/api/payments/webhook/route');

before(async () => {
  await new Promise<void>((resolve) => server.listen(0, '127.0.0.1', resolve));
  const port = (server.address() as AddressInfo).port;
  Object.assign(process.env, {
    DATABASE_URL: TEST_DATABASE_URL,
    FIREBASE_AUTH_EMULATOR_HOST: `127.0.0.1:${port}`,
    FIREBASE_PROJECT_ID: PROJECT,
    FIREBASE_TENANT_ID_SPORTREEL: TENANT,
    OPERATOR_SECRET: 'adversarial-operator-secret',
    RESEND_API_KEY: 're_test_placeholder',
    RESEND_BASE_URL: `http://127.0.0.1:${port}`,
    R2_ACCOUNT_ID: 'testaccount',
    R2_BUCKET: 'sportreel-test',
    R2_ACCESS_KEY_ID: 'test-access-key',
    R2_SECRET_ACCESS_KEY: 'test-secret-key',
    STRIPE_SECRET_KEY: 'sk_' + 'test_placeholder',
    STRIPE_WEBHOOK_SECRET: WEBHOOK_SECRET,
    STRIPE_TEST_API_HOST: '127.0.0.1',
    STRIPE_TEST_API_PORT: String(port),
  });
  delete process.env.PAYMENT_PROVIDER;
  delete process.env.RATE_LIMIT_BACKEND;
  stream = await import('../src/app/api/stream/[token]/route');
  ownership = await import('../src/app/api/reels/[token]/ownership/route');
  follow = await import('../src/app/api/reels/[token]/follow/route');
  checkout = await import('../src/app/api/checkout/[token]/route');
  session = await import('../src/app/api/checkout/session/route');
  sessions = await import('../src/app/api/sessions/route');
  analytics = await import('../src/app/api/analytics/route');
  pricing = await import('../src/app/api/pricing/route');
  notify = await import('../src/app/api/operator/reels/notify-followers/route');
  support = await import('../src/app/api/support/[id]/route');
  webhook = await import('../src/app/api/payments/webhook/route');
});
after(async () => {
  const { getPgPool } = await import('../src/lib/database');
  await getPgPool().end();
  await pool.end();
  await new Promise<void>((resolve) => server.close(() => resolve()));
});

const params = (token: string) => ({ params: Promise.resolve({ token }) });
const get = (path: string, jwt?: string) =>
  new NextRequest(`http://app.test${path}`, { headers: jwt ? { authorization: `Bearer ${jwt}` } : {} });
const post = (path: string, jwt?: string) =>
  new NextRequest(`http://app.test${path}`, { method: 'POST', headers: jwt ? { authorization: `Bearer ${jwt}` } : {} });

function stripeEvent(event: object, secret = WEBHOOK_SECRET) {
  const payload = JSON.stringify(event);
  const header = new Stripe('sk_' + 'test_placeholder').webhooks.generateTestHeaderString({ payload, secret });
  return new NextRequest('http://app.test/api/payments/webhook', {
    method: 'POST', body: payload, headers: { 'stripe-signature': header },
  });
}
const paidEvent = (sessionId = 'cs_test_1', purchaseId = PURCHASE) => ({
  id: 'evt_1', object: 'event', type: 'checkout.session.completed',
  data: { object: { id: sessionId, object: 'checkout.session', payment_status: 'paid', payment_intent: 'pi_1',
    metadata: { purchase_id: purchaseId, reel_id: REEL } } },
});
const refundEvent = (full = true) => ({
  id: 'evt_2', object: 'event', type: 'charge.refunded',
  data: { object: { id: 'ch_1', object: 'charge', payment_intent: 'pi_1', refunded: full } },
});
const purchase = async () => (await rows('SELECT * FROM public.purchases WHERE id = $1', [PURCHASE]))[0];
const reel = async () => (await rows('SELECT * FROM public.reels WHERE id = $1', [REEL]))[0];

async function pay() {
  stripeSessions.cs_test_1.payment_status = 'paid';
  const res = await webhook.POST(stripeEvent(paidEvent()));
  assert.equal(res.status, 200);
}

test('anonymous Discover gets the preview only, before and after the reel is sold', async () => {
  await reset();
  for (const status of ['published', 'sold']) {
    await pool.query('UPDATE public.reels SET status = $1 WHERE id = $2', [status, REEL]);
    const res = await stream.GET(get(`/api/stream/${TOKEN}`), params(TOKEN));
    const json = await res.json();
    assert.equal(res.status, 200);
    assert.match(json.streamUrl, /a1_preview\.mp4/);
    assert.equal(json.isPreview, true);
    assert.deepEqual([json.previewSeconds, json.fullSeconds], [10, 25]);
    assert.ok(!JSON.stringify(json).includes('_full'), 'the stream response never names the full reel');
  }
});

test('ownership: no token, an invalid token and a stranger get nothing', async () => {
  await reset();
  await pay();
  assert.equal((await ownership.GET(get(`/api/reels/${TOKEN}/ownership`), params(TOKEN))).status, 401);
  assert.equal((await ownership.GET(get(`/api/reels/${TOKEN}/ownership`, 'forged.token.value'), params(TOKEN))).status, 401);
  const stranger = await (await ownership.GET(get(`/api/reels/${TOKEN}/ownership`, OTHER_JWT), params(TOKEN))).json();
  assert.deepEqual(stranger, { purchased: false, download_url: null, can_follow: false, following: false });
});

test('ownership: an unpaid buyer gets nothing; the paid buyer gets the full reel, not the preview', async () => {
  await reset();
  const unpaid = await (await ownership.GET(get(`/api/reels/${TOKEN}/ownership`, BUYER_JWT), params(TOKEN))).json();
  assert.equal(unpaid.purchased, false);
  assert.equal(unpaid.download_url, null);
  await pay();
  const paid = await (await ownership.GET(get(`/api/reels/${TOKEN}/ownership`, BUYER_JWT), params(TOKEN))).json();
  assert.equal(paid.purchased, true);
  assert.match(paid.download_url, /a1_full\.mp4\?.*X-Amz-Expires=900.*X-Amz-Signature=/);
  assert.ok(!paid.download_url.includes('_preview'));
});

test('checkout result: a paid provider session without our webhook grants nothing', async () => {
  await reset();
  stripeSessions.cs_test_1.payment_status = 'paid'; // Stripe says paid; our webhook has not recorded it
  const res = await session.GET(get('/api/checkout/session?session_id=cs_test_1&provider=stripe'));
  const json = await res.json();
  assert.equal(json.paid, false);
  assert.equal(json.download_url, undefined);
});

test('checkout result: unknown, foreign and non-Stripe session ids are not found', async () => {
  await reset();
  for (const id of ['cs_test_unknown', 'abc', '../../etc', 'x'.repeat(300)]) {
    const res = await session.GET(get(`/api/checkout/session?session_id=${encodeURIComponent(id)}`));
    assert.equal(res.status, 404, id);
  }
  // A real Stripe session whose metadata points at a purchase that used another session id.
  stripeSessions.cs_test_evil = { id: 'cs_test_evil', object: 'checkout.session', payment_status: 'paid',
    metadata: { purchase_id: PURCHASE, reel_id: REEL } };
  await pay();
  const res = await session.GET(get('/api/checkout/session?session_id=cs_test_evil'));
  assert.equal(res.status, 404, 'another session cannot claim this purchase');
});

test('checkout result: after the verified webhook the download is the full reel with a 15 minute link', async () => {
  await reset();
  await pay();
  const json = await (await session.GET(get('/api/checkout/session?session_id=cs_test_1&provider=stripe'))).json();
  assert.equal(json.delivery_ready, true);
  assert.match(json.download_url, /a1_full\.mp4\?.*X-Amz-Expires=900.*X-Amz-Signature=/);
  assert.equal(json.expires_in, 900);
});

test('checkout result: a sold reel with no stored full file is "not ready", never the preview', async () => {
  await reset();
  await pool.query(`INSERT INTO public.purchases (id, reel_id, token, status, stripe_checkout_session_id, amount_ils)
    VALUES ($1, $2, $3, 'paid', 'cs_test_2', 4900)`, [PURCHASE_NO_FULL, REEL_NO_FULL, TOKEN_NO_FULL]);
  stripeSessions.cs_test_2 = { id: 'cs_test_2', object: 'checkout.session', payment_status: 'paid',
    metadata: { purchase_id: PURCHASE_NO_FULL, reel_id: REEL_NO_FULL } };
  const json = await (await session.GET(get('/api/checkout/session?session_id=cs_test_2'))).json();
  assert.equal(json.delivery_ready, false);
  assert.equal(json.download_url, undefined);
  assert.ok(!JSON.stringify(json).includes('_preview'));
});

test('webhook: unsigned, wrongly signed and mismatched events change nothing', async () => {
  await reset();
  const unsigned = new NextRequest('http://app.test/api/payments/webhook', { method: 'POST', body: JSON.stringify(paidEvent()) });
  assert.equal((await webhook.POST(unsigned)).status, 400);
  assert.equal((await webhook.POST(stripeEvent(paidEvent(), 'attacker_secret'))).status, 400);
  // Correctly signed, but for a session id that is not the one stored on the purchase.
  assert.equal((await (await webhook.POST(stripeEvent(paidEvent('cs_test_other')))).json()).duplicate, true);
  assert.equal((await purchase()).status, 'checkout_created');
  assert.equal((await reel()).status, 'published');
  assert.equal(await count('public.analytics_events'), 0);
});

test('webhook: one fulfilment for one payment, however many times and however concurrently it arrives', async () => {
  await reset();
  const results = await Promise.all(Array.from({ length: 12 }, () => webhook.POST(stripeEvent(paidEvent()))));
  const bodies = await Promise.all(results.map((r) => r.json()));
  assert.equal(bodies.filter((b) => !b.duplicate).length, 1);
  assert.equal(bodies.filter((b) => b.duplicate).length, 11);
  assert.equal((await purchase()).status, 'paid');
  assert.equal((await reel()).status, 'sold');
  const events = await rows(`SELECT event_type, revenue_ils::int AS revenue, payment_id FROM public.analytics_events`);
  assert.deepEqual(events, [{ event_type: 'payment_completed', revenue: 4900, payment_id: PURCHASE }], 'revenue is recorded once');
});

test('refund: a full refund takes the reel back and puts it on sale again; a partial refund does not', async () => {
  await reset();
  await pay();
  assert.equal((await (await webhook.POST(stripeEvent(refundEvent(false)))).json()).received, true);
  assert.equal((await purchase()).status, 'paid', 'a partial refund is a price adjustment');
  assert.equal((await webhook.POST(stripeEvent(refundEvent()))).status, 200);
  assert.equal((await purchase()).status, 'refunded');
  assert.equal((await reel()).status, 'published');
  const owned = await (await ownership.GET(get(`/api/reels/${TOKEN}/ownership`, BUYER_JWT), params(TOKEN))).json();
  assert.equal(owned.purchased, false);
  assert.equal(owned.download_url, null);
  const result = await (await session.GET(get('/api/checkout/session?session_id=cs_test_1'))).json();
  assert.equal(result.paid, false);
  assert.equal((await (await webhook.POST(stripeEvent(refundEvent()))).json()).duplicate, true, 'a replayed refund is a no-op');
});

test('follow: only the buyer, only after paying, and only once', async () => {
  await reset();
  assert.equal((await follow.POST(post(`/api/reels/${TOKEN}/follow`), params(TOKEN))).status, 401);
  assert.equal((await follow.POST(post(`/api/reels/${TOKEN}/follow`, BUYER_JWT), params(TOKEN))).status, 403, 'not paid yet');
  await pay();
  assert.equal((await follow.POST(post(`/api/reels/${TOKEN}/follow`, OTHER_JWT), params(TOKEN))).status, 403, 'not the buyer');
  assert.equal((await follow.POST(post(`/api/reels/${TOKEN}/follow`, BUYER_JWT), params(TOKEN))).status, 200);
  assert.equal((await follow.POST(post(`/api/reels/${TOKEN}/follow`, BUYER_JWT), params(TOKEN))).status, 200);
  assert.equal(await count('public.athlete_follows'), 1);
  assert.equal((await rows('SELECT user_id FROM public.athlete_follows'))[0].user_id, BUYER);
  const owned = await (await ownership.GET(get(`/api/reels/${TOKEN}/ownership`, BUYER_JWT), params(TOKEN))).json();
  assert.equal(owned.following, true);
});

test('follow: a new clip is e-mailed once, and a failed message is tried again', async () => {
  await reset();
  await pay();
  await follow.POST(post(`/api/reels/${TOKEN}/follow`, BUYER_JWT), params(TOKEN));
  const NEW_REEL = '00000000-0000-4000-8000-0000000000e9';
  await pool.query(`INSERT INTO public.reels (id, token, status, expires_at, athlete_id, sport, recording_date, storage_path)
    VALUES ($1, 'reeltoken-0009', 'published', now() + interval '1 day', $2, 'surfing', '2026-11-15', 'x_preview.mp4')`, [NEW_REEL, ATHLETE]);
  const call = async (secret: string, reelId: string) => {
    const req = new NextRequest('http://localhost/api/operator/reels/notify-followers', {
      method: 'POST', headers: { 'content-type': 'application/json', 'x-operator-secret': secret }, body: JSON.stringify({ reel_id: reelId }) });
    const res = await notify.POST(req);
    return { status: res.status, body: await res.json() };
  };
  emails.length = 0;
  assert.equal((await call('wrong', NEW_REEL)).status, 401);
  assert.equal((await call('adversarial-operator-secret', 'not-an-id')).status, 400);
  mailDown = true;
  assert.deepEqual((await call('adversarial-operator-secret', NEW_REEL)).body, { ok: true, notified: 0 });
  mailDown = false;
  assert.deepEqual((await call('adversarial-operator-secret', NEW_REEL)).body, { ok: true, notified: 1 });
  assert.deepEqual((await call('adversarial-operator-secret', NEW_REEL)).body, { ok: true, notified: 0 });
  assert.equal(emails.length, 1);
  assert.equal(emails[0].to, 'uid-buyer@example.com');
  assert.match(String(emails[0].html), /reel\/reeltoken-0009/);
  assert.match(String(emails[0].html), new RegExp(`reel/${TOKEN}`), 'says where to switch the messages off');
});

test('support: the reply is saved and e-mailed with its text escaped', async () => {
  await reset();
  emails.length = 0;
  const ticket = (await pool.query(`INSERT INTO public.support_tickets (user_id, message, status) VALUES ($1, 'help', 'open') RETURNING id`, [BUYER])).rows[0].id;
  const res = await support.PATCH(new NextRequest(`http://localhost/api/support/${ticket}`, {
    method: 'PATCH', headers: { 'content-type': 'application/json', 'x-operator-secret': 'adversarial-operator-secret' },
    body: JSON.stringify({ reply: 'Try <b>again</b>' }) }), { params: Promise.resolve({ id: String(ticket) }) });
  assert.deepEqual(await res.json(), { ok: true, emailed: true });
  assert.equal(emails[0].to, 'uid-buyer@example.com');
  assert.match(String(emails[0].html), /Try &lt;b&gt;again&lt;\/b&gt;/);
  assert.equal((await rows('SELECT status FROM public.support_tickets WHERE id = $1', [ticket]))[0].status, 'replied');
});

test('identity: unverified email, another tenant, phone sign-in and a deleted account are all refused', async () => {
  await reset();
  await pay();
  for (const [name, jwt] of Object.entries({
    unverified: idToken('uid-unverified', { verified: false }),
    'other tenant': idToken('uid-buyer', { tenant: 'another-app' }),
    phone: idToken('uid-phone', { provider: 'phone' }),
    deleted: idToken('uid-gone'),
  })) {
    assert.equal((await ownership.GET(get(`/api/reels/${TOKEN}/ownership`, jwt), params(TOKEN))).status, 401, name);
  }
});

test('checkout: charges the configured price, records the buyer and the funnel', async () => {
  await reset();
  const res = await checkout.POST(post(`/api/checkout/${TOKEN}`, BUYER_JWT), params(TOKEN));
  const json = await res.json();
  assert.equal(res.status, 200, JSON.stringify(json));
  assert.equal(json.amount_ils, 7900);
  assert.equal(stripeSessions[json.session_id].amount, '7900');
  const [created] = await rows('SELECT * FROM public.purchases WHERE id = $1', [json.purchase_id]);
  assert.deepEqual([created.user_id, created.amount_ils, created.stripe_checkout_session_id], [BUYER, 7900, json.session_id]);
  assert.deepEqual(await rows('SELECT event_type FROM public.analytics_events'), [{ event_type: 'checkout_started' }]);
});

test('checkout: a price that is missing or was entered in shekels never sells the clip', async () => {
  await reset();
  await pool.query(`UPDATE public.pricing SET price_ils = 79 WHERE sport = 'surfing'`);
  assert.equal((await checkout.POST(post(`/api/checkout/${TOKEN}`), params(TOKEN))).status, 503);
  await pool.query(`UPDATE public.reels SET sport = 'curling' WHERE id = $1`, [REEL]);
  await pool.query(`DELETE FROM public.pricing WHERE sport = 'default'`);
  assert.equal((await checkout.POST(post(`/api/checkout/${TOKEN}`), params(TOKEN))).status, 503);
  assert.equal(await count('public.purchases'), 1, 'no purchase is opened');
});

test('operator: a paid clip shows up as revenue, and a price edit is stored', async () => {
  await reset();
  await pay();
  const headers = { 'x-operator-secret': 'adversarial-operator-secret' };
  assert.equal((await analytics.GET(new NextRequest('http://app.test/api/analytics'))).status, 401);
  const summary = await (await analytics.GET(new NextRequest('http://app.test/api/analytics', { headers }))).json();
  assert.deepEqual([summary.todayRevenue, summary.funnelPaid], [4900, 1]);
  const saved = await pricing.POST(new NextRequest('http://app.test/api/pricing', {
    method: 'POST', headers, body: JSON.stringify({ sport: 'Surfing', price_ils: 9900 }),
  }));
  assert.equal(saved.status, 200, JSON.stringify(await saved.json()));
  const listed = await (await pricing.GET()).json();
  assert.equal(listed.pricing.find((row: Row) => row.sport === 'surfing').price_ils, 9900);
});

test('Discover: dates are calendar dates, whatever the server time zone', async () => {
  await reset();
  const json = await (await sessions.GET(get('/api/sessions'))).json();
  assert.equal(json.sessions[0].recording_date, '2026-11-14');
  assert.ok(!JSON.stringify(json).includes('storage_path'));
});
