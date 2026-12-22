# Payment provider plugin and release readiness

SportReel is a web app only; it is not published in an app store.

Scope: the web app in `mobile/` and the routes it calls in `web-api/`. Checked on this branch; items marked
**operator** cannot be done from the repository.

## 1. Payment provider plugin

One user-facing payment mechanism: the server creates a hosted payment page and the app opens it. Which payment
company hosts the page is a server-side plugin.

```
app     POST /api/checkout/:token ──► activeProvider().createCheckout()  ──► hosted payment page (browser)
provider ──► POST /api/payments/webhook/<provider> ──► provider.parseWebhook() ──► applyPaymentEvent()
web     GET  /api/checkout/session?provider=…&session_id=… ──► provider.getSessionStatus() + purchase row
```

| piece | file |
|---|---|
| contract (`PaymentProvider`) | `web-api/src/lib/payments/types.ts` |
| selection (`PAYMENT_PROVIDER`, default `stripe`, fails closed) | `web-api/src/lib/payments/registry.ts` |
| Stripe plugin | `web-api/src/lib/payments/providers/stripe.ts` |
| Grow placeholder (registered, `isConfigured() === false`) | `web-api/src/lib/payments/providers/grow.ts` |
| provider-independent paid/expired transitions | `web-api/src/lib/payments/fulfillment.ts` |
| app client (names no provider) | `mobile/src/features/payment/` |

Adding Grow: implement the three methods in `providers/grow.ts` from the merchant's Grow API documentation and
sandbox credentials, make `isConfigured()` check its secrets, point Grow's notification URL at
`/api/payments/webhook/grow`, set `PAYMENT_PROVIDER=grow`. No route, database or app change.
The Grow request fields and notification authentication are deliberately not guessed here.

`purchases.stripe_checkout_session_id` and `stripe_payment_intent_id` keep their names and hold the active
provider's session id and payment reference; `metadata.provider` records which provider. A rename needs a migration.

Tests: `web-api/scripts/payments-plugin.test.ts` (provider selection fails closed, signed/unsigned/unsettled Stripe
events, idempotent fulfilment), and the PAY-02 and single-mechanism workflows, updated to the plugin layout.

## 2. Bugs fixed

| bug | fix |
|---|---|
| Two dynamic routes at the same path, `checkout/[reel_id].tsx` and `checkout/[token].tsx` | one screen, `checkout/[token].tsx` |
| `/success/:id` showed "You own it! Payment confirmed" to anyone opening the link; nothing navigated to it and its download token was never set (it also called a download route backed by the retired `payments` table) | screen and token store removed; the web success page is the delivery path and now links back to the app |
| Stripe native SDK (`@stripe/stripe-react-native`, `StripeProvider`) shipped but never used, with a Stripe **test** key | dependency, provider and env var removed |
| Discover showed "No sessions yet" when the request failed, and `onEndReached` started overlapping page loads | error state with retry; one request at a time |
| Reel screen stayed on "Loading…" forever when opened without a token | shows "Clip unavailable" |
| A checkout whose payment page could not be created left a `checkout_created` purchase row | row is closed as `failed`; the app sees a clean error |
| Prices with agorot were rounded (`₪49.90` shown as `₪50`) | exact amount |

## 3. Account and policy requirements added

| requirement | where |
|---|---|
| Account deletion | Profile → Delete Account → `DELETE /api/account` (caller's own token; cascades to the profile) |
| Terms and Privacy Policy readable in the app and accepted at sign-up | `/legal/terms`, `/legal/privacy`, links on Register and Profile |
| Public policy addresses | `<web-api>/legal/privacy`, `<web-api>/legal/terms` (generated from the app's text; `scripts/sync_legal_text.py --check`) |

## 4. Open before a public launch (**operator**)

1. **Operator entry.** Five taps on the Profile logo open the operator console, which still needs the operator secret.
2. Stripe: the server must hold live keys before real customers pay (the app holds no Stripe key).
3. The legal texts were not reviewed for legal adequacy. The privacy policy still describes a mobile application and
   device push tokens; the web app uses neither.

## 5. Discover: preview, paid full clip, and following an athlete

Checked path: Review approval → `deliver.py` → `reels` row + storage → `/api/sessions` → `/api/stream/:token` →
player → checkout → download.

| requirement | before | now |
|---|---|---|
| Discover shows only part of the clip | the preview was the whole reel at full resolution with one centre text | first 40 % of the reel, at most 12 s (never more than 60 %), 720 px wide, silent (`editor.create_preview`) |
| Watermark | one "PREVIEW ONLY" box in the centre | "PREVIEW" tiled over the whole frame plus a "buy for the full clip" banner, burned into the file; the app overlay stays on top |
| Clear that it is partial and what buying gives | only a "Buy This Clip" button | "Preview · 10s of 25s" chip and "This is a short, watermarked preview. Buy to get the full … clip in full quality, without the watermark." |
| Buying gives the full clip | **the paid download was the watermarked preview** (`reels.storage_path`); the clean file never reached an app buyer | the clean full reel is stored at `reels.full_storage_path` at approval and is the only thing the paid download signs; a reel without it is "not ready", never the preview |
| Discover metadata | delivery runs in another job than the pipeline, so `reels_metadata.json` was absent and reels were published as sport `unknown` with no description | delivery reads the pipeline's `drafts` row |
| "Tell me about more clips of this athlete" | no athlete id was stored anywhere | below |

Athlete identity (non-biometric): the pipeline's per-run athlete id travels `drafts.athlete_key` → `reels.athlete_key`
(`<recording date>:<id>`) → `reels.athlete_id` → `athletes`. Reels of one athlete in one session share the athlete
automatically. Across sessions nothing is merged automatically (clothes and boards change): Operator → Athletes lists
pairs with similar descriptions from different dates, and the operator confirms a merge.

Following: a signed-in buyer's purchase is recorded with their user id; on a clip they bought they can switch on
"Tell me about more clips of this athlete" (`athlete_follows`, only with a paid purchase by the same user). A new reel
of that athlete, or an operator merge that brings reels in, sends one e-mail per follower and
reel (`athlete_follow_notifications`), with a link to the clip. The delivery job asks the web API to send it, so the job
needs `SPORTREEL_NOTIFICATION_API` and `OPERATOR_SECRET`.

Verified: `scripts/test_discover_preview_contract.py` (real ffmpeg: 25 s reel → 10 s, 720×1280, video only, watermark
measured against the clean frame; two storage objects; durations; athlete linking; one notification per follower and
reel), `web-api/scripts/athletes.test.ts`, mobile `previewInfo.test.ts`, type-checks, `next build`, `expo export`, and
HTTP against the built server (ownership/follow without a token → 401, operator athletes without the secret → 401).

Not verified: a real delivery run, a real purchase and download, and a real e-mail. Discover is empty in production
(`reels` has no rows), so there is nothing to backfill.

**Must be applied before this is deployed:** `database/migrations/20261114_discover_preview_and_athlete_follow.sql`
(additive columns and tables). Until then the stream route falls back to the old columns and the paid download
answers "not ready".

Closed by `database/migrations/20261114_security_hardening.sql` (written, not applied): `anon`/`authenticated`
could read every `reels` column through the `token_access` policy (paths, not URLs; the bucket is private). No client
reads the table directly, so the migration drops that policy.
