# SportReel operational-readiness audit

Date: 2026-07-24  
Repository: `yotamfried-ux/Video-editing-with-drone`  
Validated baseline: `main` at `5408818ac2fa6615ae54ebe6073fa792f998f2f7` (merged PR #197), containing PR #196 merge commit `9a686ee1d1a13d658d20123d455bc39674c11ce0`.  
Status: **open — production-release gate hardening is under review; no the live database/R2/the web host/EAS/device evidence has been claimed**

This file is the authoritative, consolidated readiness audit for the operator app, R2 upload path, GitHub Actions pipeline, database state, perception/tracking, 4K rendering, QA, Review, Delivery, Discover, payments, ground-truth evaluation, and the real-footage evidence required by the product vision.

Historical implementation details remain in focused files under `docs/audit/` and in Git history. When a focused audit conflicts with this file about whether a gap is still open, this file controls until both are reconciled in the same PR.

## 1. Product outcome and closure rule

The product source of truth remains:

> Every distinct athlete with at least one complete, visible, usable action receives a personal, silent, publishable social-media reel centered on that athlete, or an explicit evidence-backed hard rejection.

For surfing, every complete readable usable wave must appear exactly once. Other people may remain visible when the featured athlete stays identifiable, continuous, central, and owns the action. A GitHub Actions success, a rendered file, or an LLM response is not sufficient proof.

Three readiness levels are used:

1. **Foundation implemented** — code, schema, deterministic tests, and review evidence exist.
2. **Experiment entry ready** — the exact deployed API/database/storage/mobile stack can safely execute the next evidence-producing experiment.
3. **Product gap closed** — the mandatory end-to-end checklist passed with real services, an installed Android build where applicable, real footage, preserved artifacts, and visual review.

Green CI alone never closes a mobile-storage, external-service, footage-quality, identity, delivery, payment, or ground-truth gap.

## 2. Evidence rules

Acceptable evidence includes:

- PR number and exact commit SHA;
- final-head CI workflow/run URL and conclusion;
- web host production deployment tied to the exact commit;
- EAS build/upload ID and the exact APK installed on the tested Android device;
- database migration output plus read-only schema/data verification;
- R2 key, multipart upload metadata, exact part ledger, `HEAD` result, hash, size, retry, abort, and deletion evidence;
- durable `source_uploads`, `upload_batches`, `pipeline_runs`, `delivery_runs`, QA, feedback, evaluation, or purchase row identifiers without secrets;
- Android physical-test record including storage before/after, network interruption, app restart, and SD/USB behavior;
- pipeline diagnostic artifacts, frozen ground-truth dataset/version identity, post-run comparison artifacts, and direct visual inspection of final videos.

Not acceptable as closure evidence:

- “the code looks correct”;
- a PR Preview when Production behavior is claimed;
- one successful HTTP response without downstream state verification;
- a screenshot without correlated API/database/storage/workflow evidence;
- a synthetic fixture standing in for a required real-device, real-service, or real-footage test;
- upload success without final object-size verification;
- dispatch acceptance without a correlated workflow run;
- an evaluation that cannot prove the pipeline was blind to the human labels;
- any secret value in an audit, PR, screenshot, artifact, or log.

## 3. Current verified foundation

The following statements are supported by code and deterministic checks in merged PR #195 and PR #196:

- R2 source objects are scoped under immutable `raw/<batch_id>/...` keys.
- PR #195 adds durable source-upload manifests and exact byte-duplicate reconciliation using streaming SHA-256. The newest first-successfully-verified source is canonical; older exact duplicates become ineligible and their deletion result is audited.
- Android SD/USB upload no longer requires a complete phone-cache copy. A focused Expo SDK 52 local module reads bounded ranges from a seekable `content://` descriptor.
- Multipart upload records exact R2 part ETags, retries only missing parts, completes in ascending part order, and verifies final `HEAD Content-Length` before `verified`.
- A stable `client_upload_id` is persisted before multipart start, making lost-response and concurrent-retry recovery idempotent.
- AsyncStorage and database preserve source identity, upload ID, batch ID, part size, completed parts, ETags, retry state, and cleanup state.
- App-owned temporary upload artifacts are removed only after durable R2 verification. The application refuses to delete the original SD/USB URI, verifies absence of deleted artifacts, and records reclaimed bytes and cleanup errors.
- `upload_batches` calculates readiness from durable server state. Pipeline admission is rejected until every intended source is present, size-matched `verified`, and any required local cleanup is confirmed.
- Gallery uploads send a stable local size where available. The legacy single-PUT fallback records weaker size evidence explicitly as `r2_head_adopted` instead of treating it as client-declared evidence.
- Expo SDK 52's official Storage Access Framework implementation persists granted directory-tree permission using `takePersistableUriPermission`.
- TypeScript checks, Expo module autolinking, Android prebuild, and Kotlin compilation cover the native upload foundation.
- `.github/workflows/upload-foundation-release.yml` is fail-closed: migrations and schema verification must pass, then a real R2 multipart/hash/cleanup probe must pass, and only then may the installable Android preview APK be built.

These statements prove **foundation implemented**. They do not yet prove the exact the live database/R2/the web host/EAS/device stack.

## 4. Readiness summary

| Gap | Priority | Current state | Blocks the next production-style experiment? |
|---|---:|---|---|
| GAP-013 — Resumable multipart R2 upload | P0 | Foundation implemented; live R2/interruption evidence pending | Yes, until release/device evidence passes |
| GAP-014 — Durable Android source access and restart recovery | P0 | Native bounded reader and durable ledger implemented; installed-device evidence pending | Yes, until APK/device evidence passes |
| GAP-015 — Durable batch/session/athlete upload manifest and verified-run gate | P0 | Source/batch manifest and admission gate implemented; business grouping and real-batch evidence remain open | Yes for the full experiment |
| GAP-016 — Dispatch, workflow, run, and operator-status correlation | P0 | Dispatch acceptance is explicit; one real correlated transition is not yet proven | Yes |
| GAP-017 — Real perception/tracker quality and identity stability | P0 | Mandatory CV and diagnostics exist; difficult-footage quality/tuning remains unproven | Yes |
| GAP-018 — Cross-source athlete grouping and duplicate control | P0 | Diagnostics exist; durable reel-group lineage and safe real grouping remain incomplete | Yes |
| GAP-019 — 4K/30 visual-quality and performance budget | P0 | Synthetic media contract passes; real quality/runtime/cost evidence is pending | Yes |
| GAP-020 — Product-vision real-run proof | P0 | Deterministic contracts exist; real visual production evidence is pending | The experiment closes it |
| GAP-021 — QA-blocked re-edit reaches a terminal verdict | P1 | App/task path exists; a current real terminal rerun is unconfirmed | Required before robust Review claim |
| GAP-022 — Review → Approve → Delivery → Discover → payment fulfillment | P1 | Components exist; full immutable/idempotent flow is unproven | Not for editing-only upload test; yes for product readiness |
| GAP-023 — Production deployment, database migration, and environment parity | P0 | Fail-closed release-gate hardening is under review; exact live deployment/migration/smoke/build evidence is pending | Yes |
| GAP-024 — Durable feedback/evaluation/learning loop | P2 | Capture foundations exist; durable replay learning is incomplete | No for upload test |
| GAP-025 — API contract drift and legacy route retirement | P2 | Typed mirrors exist; automated drift detection and alias retirement remain open | No for upload test |
| GAP-027 — Blind ground-truth annotation and post-run evaluation | P1 | Industrial design complete; no schema/API/UI/evaluator implementation has started | No for upload validation; yes for GAP-017/GAP-018/GAP-020 quality closure |

## 5. Entry gate for starting controlled uploads

The user may begin a controlled real upload only after all items below are evidenced:

- [x] PR #196 is merged and the exact merge commit `9a686ee1d1a13d658d20123d455bc39674c11ce0` is recorded.
- [x] PR #197 is merged at `5408818ac2fa6615ae54ebe6073fa792f998f2f7`; it closes design only and leaves GAP-027 open.
- [ ] The approved production-release head is merged to `main`, web host production contains that exact SHA, and the production domain resolves to the same deployment.
- [ ] `Upload Foundation Release` applies all upload migrations in dependency order and the schema-verification artifact contains no `false` result.
- [ ] The real R2 multipart probe succeeds: create, upload parts, repeat one part, complete with exact ETags, verify size/hash, delete, and prove absence.
- [ ] The Android preview APK containing `SportReelSourceReader` is built and published only after the database and R2 jobs pass.
- [ ] That exact APK is installed on the target Android phone. An OTA JavaScript update is not sufficient for a new native module.
- [ ] The production operator app can authenticate and reach the production upload endpoints.
- [ ] A small non-critical SD/USB video completes upload, R2 verification, local cleanup evidence, and durable batch readiness before irreplaceable footage is selected.

The first large upload is itself an evidence-producing test for GAP-013/GAP-014. It must not begin with irreplaceable footage until the small controlled smoke passes.

## 6. Detailed open gaps

### GAP-013 — Resumable multipart R2 upload

**Priority:** P0  
**Area:** mobile upload, web host web-api, Cloudflare R2, retry/abort/verification.

**Foundation implemented**

- [x] Tracked database schema stores multipart protocol, upload ID, part size/count, exact part ETags, errors, and completion state.
- [x] Web API implements create, part URL, part record, status, complete, abort, and cleanup-confirmation endpoints.
- [x] Part URLs are limited to one raw key, upload ID, and part number and use short expiry.
- [x] Part size and count enforce R2's 5 MiB non-final minimum and 10,000-part maximum.
- [x] The client records exact returned ETags and ascending part numbers.
- [x] Successful parts are reconciled from durable server state and are not retransmitted after restart.
- [x] Completion verifies final R2 size before source status becomes `verified`.
- [x] Multipart final ETag is not treated as source MD5.
- [x] Deterministic checks cover order, ETags, size mismatch, retry, completion, cleanup, and idempotent start.
- [x] The release workflow contains a real R2 create/retry/complete/hash/delete probe and fails if cleanup fails.

**Still required for experiment entry/closure**

- [ ] The post-merge real R2 probe passes against the configured production-like bucket and its evidence artifact is retained.
- [ ] The exact installed React Native client can read the returned part `ETag`; configure R2 CORS to expose `ETag` only for any browser-based upload client.
- [ ] A real network interruption proves only missing/failed parts are resent.
- [ ] User cancellation calls abort or reconciles in-flight parts truthfully.
- [ ] A stale multipart cleanup process handles abandoned durable sessions in addition to R2's lifecycle.
- [ ] Evidence records R2 key, upload ID prefix, part ledger, retries, final size/hash, abort/cleanup result, release run, and device test.

### GAP-014 — Durable Android source access and restart recovery

**Priority:** P0  
**Area:** Expo SDK 52, Android SAF, SD/USB, process restart, memory, phone storage.

**Foundation implemented**

- [x] Compatibility decision is explicit: retain Expo SDK 52 and add a focused Expo local module rather than assuming newer `FileHandle` behavior.
- [x] The native module opens `content://` through `ContentResolver`, verifies seekability, reads from an explicit offset, and limits one read to 64 MiB.
- [x] Default upload parts are 16 MiB; the normal path has no Base64 or complete-file cache copy.
- [x] Descriptors/channels are closed through scoped `use` paths.
- [x] AsyncStorage restores upload identity, completed parts, ETags, and the next missing part.
- [x] Server state remains authoritative during reconciliation.
- [x] The official Expo SAF directory permission path persists the selected tree URI permission where the provider supports it.
- [x] Removed/unavailable/non-seekable sources fail truthfully without deleting completed remote parts.
- [x] App-owned temporary artifacts are deleted only after verification; absence and reclaimed bytes are checked, and the original source URI is preserved.
- [x] Expo autolinking, prebuild, TypeScript, and Android Kotlin compilation pass in deterministic checks.

**Still required for experiment entry/closure**

- [ ] The exact generated APK is installed on the target phone.
- [ ] A small SD/USB upload proves the selected provider grants usable persistent access.
- [ ] A representative 4K file proves phone storage does not grow by the complete source size.
- [ ] Network loss, force-close, restart, SD removal, reconnection, and completion are exercised on the installed build.
- [ ] Selecting a different file with the same name is rejected by stable size/source identity evidence.
- [ ] The physical selection retest proves unchecked external files are not uploaded.
- [ ] Memory and temporary-storage measurements are attached with device/build ID, URI class, restart log, part ledger, and final R2 size.

### GAP-015 — Durable batch/session/athlete manifest and verified-run gate

**Priority:** P0  
**Area:** upload model, the database, mobile session state, R2 keys, pipeline admission.

**Foundation implemented**

- [x] Every new upload has a durable `source_uploads` row with immutable storage key and server-only service-role writes.
- [x] RLS is enabled for upload, part, batch, and dedup audit tables.
- [x] `client_upload_id` prevents duplicate multipart source creation and duplicate batch membership after lost responses/concurrent retries.
- [x] `upload_batches` records intended, actual, verified, and cleanup-pending counts.
- [x] The app/server can recover a unique active/ready batch after restart instead of trusting only React state.
- [x] Pipeline start is rejected before run creation unless all intended sources are size-matched verified and cleanup-complete.
- [x] The exact input manifest is frozen before dispatch.
- [x] Dispatch carries authoritative batch and pipeline run IDs, and R2 processing remains scoped to `raw/<batch_id>/`.
- [x] Filename reuse cannot overwrite another source; generated R2 keys remain immutable.
- [x] Exact byte-identical verified sources are reconciled by SHA-256, first-successful verification time, and deterministic canonical selection.
- [x] Older exact duplicates remain pipeline-ineligible and are retained in storage (never deleted): RAW is permanent.
- [x] Re-exported/recompressed/perceptually similar files are not auto-deleted by the exact-byte rule.
- [x] Gallery source size is client-declared when available; the weaker legacy fallback is explicitly labeled `r2_head_adopted`.

**Still required for experiment entry/closure**

- [ ] Live upload migrations and RPCs pass post-merge schema verification.
- [ ] A real exact-duplicate upload proves canonical retention, old-key removal, and a complete dedup audit row.
- [ ] A real two-to-three-file batch proves every intended source enters one run exactly once and an unrelated batch remains untouched.
- [ ] The business grouping contract adds optional explicit session, athlete/group, owner/operator, and purpose metadata rather than inferring identity from filenames.
- [ ] One file cannot accidentally belong to two active business sessions.
- [ ] Reset, re-edit, cleanup, and processing isolation are proven against unrelated batches.
- [ ] Evidence includes batch/source rows, size evidence, content hashes, canonical/superseded decision, R2 listing, dispatch payload, frozen input manifest, and isolation result.

### GAP-016 — Dispatch, workflow, run, and operator-status correlation

**Priority:** P0  
**Area:** web host endpoint, GitHub API/Actions, database `pipeline_runs`, mobile status.

**Current state**

- Dispatch acceptance and `workflow_dispatched` state are implemented.
- A 204 proves GitHub accepted an event; it does not prove a workflow run reached terminal truth.

**Remaining closure bar**

- [ ] web host production has the required repository/token variable names and minimum permissions.
- [ ] One controlled app action correlates app response → API → `pipeline_runs` → exact GitHub run ID/URL/attempt/commit → running/progress → terminal state → app status.
- [ ] Queueing is represented as queued, not processing.
- [ ] Forced dispatch failure and forced workflow failure surface durably and recoverably in the app.
- [ ] Stale live status falls back to durable history without rewriting it.
- [ ] Evidence contains production commit, row snapshots, Actions run, logs, and app screenshots.

### GAP-017 — Real perception/tracker quality and identity stability

**Priority:** P0  
**Area:** Ultralytics, BoT-SORT, sidecars, identity, crop authority.

**Current state**

- Production workflow requires perception and defaults to Ultralytics plus BoT-SORT.
- Synthetic schemas/fail-closed checks exist.
- Difficult real footage has not established acceptable fragmentation, identity continuity, or runtime cost.

**Remaining closure bar**

- [ ] Freeze a difficult representative surfing set: distance, spray, occlusion, same-wave surfers, camera motion, entry/exit, and similar athletes.
- [ ] Record detector/tracker model/config, thresholds, stride/input size, FPS, device, camera-motion compensation, and Re-ID setting.
- [ ] Measure raw/stitched tracks, duration distribution, lost/reacquired intervals, ID switches, false split/merge, runtime, memory, and failure rate.
- [ ] Prove one athlete is not silently split and two athletes are not merged.
- [ ] Crop authority uses measured tracker evidence, not an LLM hint alone.
- [ ] Negative real cases block unsafe identity rather than guessing.
- [ ] Evidence contains sidecars, overlays, metrics, tuning record, runtime, and final identity decisions.
- [ ] Quality-closure claims use a frozen GAP-027 ground-truth version and a post-run evaluator that proves blind execution.

### GAP-018 — Cross-source athlete grouping and duplicate control

**Priority:** P0  
**Area:** multiple clips per athlete, canonical identity, reel grouping, duplicate moments/drafts.

**Current state**

- Stable athlete IDs, candidate ledger, duplicate diagnostics, and final-manifest checks exist.
- Durable `cluster_id`/`reel_group_id` lineage and safe real grouping remain incomplete.

**Remaining closure bar**

- [ ] Write a durable run-scoped reel/group ID into draft metadata, candidate ledger, coverage report, and publishable manifest.
- [ ] Trace all source appearances contributing to one primary reel.
- [ ] Merge same-athlete clips only with strong measured evidence; never use filename/label as identity proof.
- [ ] Preserve distinct athletes with similar appearance and distinct actions by the same athlete.
- [ ] Represent the same physical action once across files.
- [ ] Distinguish intentional Parts from duplicate primary outputs.
- [ ] Positive and negative eval fixtures define expected grouping.
- [ ] Real same-athlete and multi-athlete batches prove one primary reel per eligible athlete without crossover.
- [ ] False-merge and false-split rates are computed against a frozen GAP-027 identity graph.

### GAP-019 — 4K/30 visual-quality and performance budget

**Priority:** P0  
**Area:** FFmpeg rendering, 4K output, Actions runtime, R2 transfer.

**Current state**

- Synthetic FFmpeg checks cover vertical 2160×3840, 30 fps, H.264 High Profile, yuv420p, BT.709, silent output, and contain framing.
- Representative generation loss, emergency-crop quality, runtime/cost, output size, and transfer reliability are not measured.

**Remaining closure bar**

- [ ] Verify every final Part with `ffprobe`, including dimensions, frame rate, progressive profile, pixel/color metadata, fast-start, and no audio.
- [ ] Preserve source frame rate and default contain framing without hidden downscale.
- [ ] Record necessity and zoom cap for every tracked crop.
- [ ] Measure VMAF/SSIM or a justified equivalent for representative contain and emergency-crop cases, calibrated by visual review.
- [ ] Record per-stage time, total Actions minutes, CPU/memory, source/output sizes, transfer duration/retries, and cost.
- [ ] Prove workflow timeout headroom and real multipart reliability for large source/output files.
- [ ] Review final files at native resolution.

### GAP-020 — Product-vision real-run proof

**Priority:** P0  
**Area:** analyzer, identity, selection, editor, QA, manifest, app status, visual output.

**Remaining closure bar**

- [ ] Freeze comparison footage and expected athlete/action/wave inventory as an immutable GAP-027 dataset version before execution.
- [ ] Prove the pipeline could not read any human annotation before or during the run.
- [ ] Use the exact production-deployed commit and record all run/batch/build/deployment identifiers.
- [ ] Every eligible athlete receives exactly one primary publishable reel or explicit evidence-backed hard rejection.
- [ ] Every complete usable surf wave appears exactly once or has an explicit hard-reject reason.
- [ ] No reel changes featured athlete, duplicates a physical action, loses a valuable detected moment silently, or cuts an action before its outcome.
- [ ] Every Part is independently understandable, silent, vertical, 4K/30, at most 90 seconds, and technically publishable.
- [ ] Final QA has real evidence and every FAIL blocks approval.
- [ ] Manifest, coverage, candidate/selection ledgers, source/draft/QA traces, media report, durable status, R2 objects, and UI agree.
- [ ] Every final video is visually inspected and all false positives/negatives, identity errors, crop errors, missed moments, and repairs are recorded.
- [ ] A separate post-run evaluator produces identity, false merge/split, selection, coverage, and event metrics against the frozen version.

### GAP-021 — QA-blocked re-edit reaches a terminal verdict

**Priority:** P1  
**Area:** QA task persistence, Review UI, R2 requeue, rerun, max attempts.

**Current state**

- QA-blocked tasks, approval blocking, operator notes, and R2 requeue foundations exist.
- A current real rerun has not proved a terminal PASS, another blocked iteration, or manual reject.

**Remaining closure bar**

- [ ] A final QA FAIL writes one durable blocked request with defects, reasons, source identities, attempt count, and max attempts.
- [ ] Review displays it, blocks approval, and preserves actionable operator notes.
- [ ] Sending notes promotes the same task atomically and creates one correlated pipeline run.
- [ ] Only the intended canonical source/batch is requeued and the next run consumes the request once.
- [ ] Re-edit applies a traceable repair, reruns QA, and reaches PASS, another blocked state, or explicit manual review/reject at max attempts.
- [ ] Workflow failure leaves recoverable truthful task state.
- [ ] Evidence contains keys, task rows, notes, repair trace, run, QA trace, final state, and UI screenshots.

### GAP-022 — Review → Approve → Delivery → Discover → payment fulfillment

**Priority:** P1  
**Area:** approval, immutable storage identity, delivery, Discover, Stripe.

**Remaining closure bar**

- [ ] Review authority is the exact canonical protected R2 key; missing/mismatched/QA-failed/non-publishable inputs block approval.
- [ ] Approval moves/copies the exact object and creates one durable correlated delivery run.
- [ ] Delivery creates the intended protected Discover/preview/payment state without exposing the full unpurchased reel.
- [ ] Checkout uses the correct reel/purchase identity.
- [ ] Webhook verifies the raw-body Stripe signature and fulfills only confirmed paid state.
- [ ] Fulfillment is idempotent under retries/concurrency and does not duplicate purchase, delivery, email, or sold-state transitions.
- [ ] Failed webhook/delivery remains observable/recoverable and access control prevents another user from receiving the reel.
- [ ] Stripe sandbox evidence covers checkout, webhook retries, purchase, fulfillment, protected access, and UI.

### GAP-023 — Production deployment, database migration, and environment parity

**Priority:** P0  
**Area:** web host production, EAS, GitHub Actions, the database, configuration.

**Foundation implemented**

- [x] Upload release workflow enforces migration → schema verification → real R2 probe → Android build order.
- [x] Required upload tables use RLS and server-only service-role writes.
- [x] The workflow records schema/R2/APK artifacts without exposing secret values.
- [x] Release-gate hardening under review adds exact web host commit/alias verification, protected secret-name preflight, a checksum migration ledger, comprehensive schema/RLS/grant verification, biometric-removal execution and runtime scans, exact R2 retry/ETag/hash/delete evidence, production API lifecycle smoke, and authoritative EAS cloud-build metadata.
- [x] The batch-membership migration under review fixes reserved-capacity double counting so the first source does not inflate a pre-created one-file batch from one expected file to two.
- [x] Focused implementation and blocked-state evidence is maintained in `docs/audit/production-release-gate-20260724.md`.

**Still required for experiment entry/closure**

- [ ] The release-gate PR is approved and merged; the protected workflow runs from the resulting exact `main` SHA.
- [ ] web host production is `READY`, contains that exact approved SHA, and the production domain aliases the same deployment ID.
- [ ] Production API smoke passes against that domain with correlated batch/source/session/database state and negative authorization/scope cases.
- [ ] Required web host variable names and independent GitHub Actions secret names exist and preflight passes without revealing values.
- [ ] Every release migration is applied in order, the checksum ledger matches, an idempotent rerun passes, and comprehensive schema/RLS/policy/grant verification contains no `false`.
- [ ] The biometric-removal migration and live no-biometric schema/runtime verification pass; registration, login, profile, Discover, checkout, support, and delivery remain operational.
- [ ] Both real R2 probes pass with exact ETags, retry, ascending completion, size/SHA-256 checks, non-MD5 multipart ETag proof, deletion, and post-delete absence.
- [ ] The exact EAS cloud build ID, commit, profile, runtime version, channel, distribution, APK SHA-256, and artifact identity are retained.
- [ ] That exact APK is installed on the target Android phone; installation and SD/USB behavior remain GAP-014/device evidence.
- [ ] Rollback steps are documented; destructive database recovery remains unverified until the actual database backup/PITR path is dry-validated.

### GAP-024 — Durable feedback/evaluation/learning loop

**Priority:** P2  
**Area:** operator feedback, candidate ledger, replay evals, ranking, historical learning.

**Current state**

- Structured feedback controls, API storage, prompt injection, missed-moment report, and additive editorial scoring exist.
- Durable cross-run decision history and safe replay-driven learning remain incomplete.
- `draft_feedback` affects later Gemini prompts and therefore cannot be reused as blind ground truth.

**Remaining closure bar**

- [ ] Real operator feedback writes the expected row and the next run records exact normalized injected evidence.
- [ ] Feedback links to immutable draft/storage identity, run, athlete/group, and source time window.
- [ ] Candidate and selection decisions are durable/queryable across runs.
- [ ] Operator UI exposes source/track/duplicate/mixed-subject/selection evidence.
- [ ] A versioned real-run evaluation dataset and deterministic graders cover identity, coverage, duplicates, technical compliance, and status truth.
- [ ] GAP-027 ground truth remains separate from monitoring and feedback data; promotion of a finding into replay/training is explicit and reviewed.
- [ ] Model graders are limited to editorial quality after deterministic gates.
- [ ] Ranking/policy changes pass offline replay with no athlete/action recall regression and have version/rollback fields.
- [ ] Monitoring records false positives/negatives, missed moments, QA bypass, duplicates, and operator corrections.

### GAP-025 — API contract drift and legacy route retirement

**Priority:** P2  
**Area:** web-api/mobile TypeScript contracts, compatibility aliases.

**Current state**

- Web API and mobile have typed mirrored contracts but no shared generated source of truth.
- `/api/operator/pipeline/run` remains a compatibility alias without complete retirement evidence.

**Remaining closure bar**

- [ ] Maintain one machine-checkable inventory of every operator route and mobile consumer.
- [ ] Success, partial, authentication, rate-limit, stale-client, and error schemas are explicit.
- [ ] Build/test detects mobile/server drift through a proportionate shared package, generated client/schema, or deterministic mirror comparison.
- [ ] Compatibility aliases have owner, callers, telemetry, and removal condition.
- [ ] Active mobile versions and no-call evidence justify retirement before alias removal.
- [ ] Negative tests cover unknown fields and unsupported old clients.

### GAP-027 — Blind ground-truth annotation and post-run evaluation

**Priority:** P1  
**Area:** raw-source annotation, operator mobile UX, dedicated API/security boundary, dataset versioning, post-run evaluation.  
**Status:** open — design and official-source research are complete; implementation is intentionally blocked.  
**Source of truth:** `docs/ground-truth-annotation-system-design.md`

**Goal**

Create a SportReel-specific, mobile-first human annotation system that establishes immutable truth for raw videos and measures a completed pipeline run without exposing human labels to that run.

**Scope**

- raw verified canonical source videos only;
- anonymous dataset-scoped identity (`SURFER-001`, `SURFER-002`, ...);
- usability and structured reasons;
- primary athlete;
- event start/end/key moments;
- human confidence and `Needs Review`;
- Inbox Zero, immediate autosave, exact resume, one-step undo, progress, auto-advance, and explicit Completed editing;
- append-only revisions, audit trail, validation, freeze, version lineage;
- separate post-run evaluator and deterministic metrics;
- operator/admin access only.

**Explicitly out of scope**

- general-purpose labeling platform;
- live training or prompt injection;
- model-assisted prelabels in the blind queue;
- drafts, generated outputs, Review media, approved reels, or pipeline predictions as annotation input;
- face enrollment, real names, face embeddings, biometric matching, or account ownership inference;
- code, schema, API, route, or UI implementation in the design PR.

**Planning checklist completed**

- [x] Current repository architecture, upload identity, operator boundary, feedback loop, and audit were read.
- [x] Official Google Vertex AI Data Labeling, dataset-versioning, HITL/deprecation, and evaluation-isolation guidance was reviewed.
- [x] Official AWS Ground Truth video, verification/adjustment, save/resume, worker-instruction, and A2I guidance was reviewed.
- [x] Official Azure Machine Learning project, queue, review, consensus, uncertainty, export, and access guidance was reviewed.
- [x] Official Android touch-target, database RLS/secret, and Cloudflare R2 signed-read guidance was reviewed.
- [x] Architecture, logical data model, mobile UX, operator workflow, security model, blind contract, metrics, phases, and migration plan are documented.

**Future implementation checklist**

- [ ] Define explicit server-side operator/admin role claims and allowlist.
- [ ] Create a dedicated non-exposed ground-truth trust domain, schema/roles, API namespace, and secret family.
- [ ] Prove pipeline roles and workflows cannot read ground-truth data or secrets.
- [ ] Register annotation items only from verified canonical `source_uploads` and exact `raw/<batch_id>/...` objects.
- [ ] Implement mobile Inbox, one-pass annotation, immediate idempotent autosave, server cursor/resume, one-step undo, progress, auto-advance, `Needs Review`, and Completed revision flow.
- [ ] Implement versioned taxonomy/instructions, anonymous person lineage, temporal events, append-only revisions, validation, audit trail, and immutable freeze.
- [ ] Implement exact-object short-lived raw `GET` access without bucket listing or non-raw access.
- [ ] Implement a separate evaluator that starts only after durable terminal run/output state.
- [ ] Compute identity accuracy, pairwise precision/recall/F1, false merge/split, primary-athlete accuracy, usability/selection precision/recall, athlete/action/wave coverage, duplicate action, event detection, temporal IoU, and boundary errors.
- [ ] Add positive and negative contract tests, static cross-zone scans, secret/grant inventory, and a label-leak canary.
- [ ] Validate on an installed Android phone with interruption, restart, offline action replay, conflict, review, completion, and revision evidence.
- [ ] Freeze a pilot dataset version and compare it with one correlated production-style terminal run.
- [ ] Keep any promotion to replay/training/feedback explicit, reviewed, versioned, and outside the evaluated run.

**Acceptance criteria**

- [ ] Only authorized operator/admin users can discover or invoke the feature.
- [ ] Only verified canonical raw sources can be annotated; every non-raw/cross-batch/mismatched source request fails closed.
- [ ] The default queue excludes completed and review items and reaches Inbox Zero.
- [ ] Every semantic action is durably autosaved and idempotent; resume returns to the exact item, revision, and playback position.
- [ ] Undo, `Needs Review`, auto-advance, progress, and Completed editing behave correctly on the installed phone.
- [ ] Usability, reasons, anonymous identity, primary athlete, events, and confidence are complete, versioned, and auditable.
- [ ] Frozen dataset versions are immutable, content-addressed, reproducible, and corrected only through successor versions.
- [ ] Pipeline credentials, code, dispatch, workflow inputs, raw metadata, prompts, logs, caches, and artifacts contain no ground-truth data.
- [ ] A canary label proves no leakage before or during the pipeline run.
- [ ] Evaluator rejects non-terminal runs, mutable datasets, source mismatches, and incomplete prediction manifests.
- [ ] One frozen version and one terminal run produce denominated identity, merge/split, selection, coverage, and event metrics plus per-item evidence.
- [ ] Evaluation cannot mutate the run, dataset, or production behavior.
- [ ] Final-head CI/review, production migration verification, security review, and real-device evidence pass.

**Dependencies**

- GAP-013, GAP-014, GAP-015, GAP-016, and GAP-023 closure evidence;
- stable canonical `source_upload_id`, raw key, hash, size, batch, and retention;
- durable terminal pipeline/output correlation;
- product-approved taxonomy/instructions/tolerances;
- explicit operator/admin authorization;
- durable candidate, selection, identity, coverage, and output manifests for evaluation.

**Blocking conditions**

- Do not implement while the upload/infrastructure dependencies above remain open.
- Do not start the GAP-020 quality experiment without a frozen comparison version.
- Do not reuse `draft_feedback` or any feedback path that can influence Gemini/pipeline behavior.
- Do not show prelabels, predictions, draft titles, track clusters, or pipeline decisions to the annotator.
- Do not expose service-role credentials or ground-truth grants to the mobile client or pipeline workflow.
- Do not mark the gap done from schema, CI, mocks, or a design review alone.

**Official references**

The complete official-source list and decision mapping are maintained in `docs/ground-truth-annotation-system-design.md`, including:

- Google Vertex AI Data Labeling, annotation resources, managed video datasets, and dataset versions;
- Google ML dataset/test isolation and Document AI HITL deprecation;
- AWS SageMaker Ground Truth video labeling, verification/adjustment, worker UX, save/resume, and output manifests;
- AWS A2I workflow, instructions, monitoring, workforce, and security;
- Azure Machine Learning labeling projects, queues, review, uncertainty, consensus, export, and labeler access;
- Android mobile accessibility;
- database RLS/secret/API security;
- Cloudflare R2 exact-object presigned access.

## 7. Required experiment artifact bundle

Every production-style experiment must retain one correlated bundle containing:

- repository commit, web host deployment, EAS build/upload, installed-app build identity, workflow run, pipeline run, and batch IDs;
- durable upload batch/source rows, source-size evidence, SHA-256, exact-duplicate audit, multipart part ledger, R2 keys, final size/hash, retry, abort, and cleanup evidence;
- frozen expected athlete/action/wave inventory;
- for quality-closure experiments: frozen GAP-027 dataset version, manifest hash, accepted revision IDs, taxonomy/instruction versions, and blind-boundary proof;
- detector/tracker preflight, sidecars, overlays, and identity/fragmentation summary;
- candidate ledger, selection audit, cross-source group/duplicate lineage, framing decisions, source evidence, draft/repair/QA traces, coverage, and publishable manifest;
- post-run evaluation identity, merge/split, selection, coverage, event, mismatch, denominator, and evaluator-version artifacts;
- ffprobe and visual-quality reports;
- per-stage runtime, resource, size, transfer, retry, and cost metrics;
- durable status, reprocess, delivery, Discover/payment rows when applicable;
- final videos and written visual review;
- observed defects and the next result-loop decision.

The experiment is invalid for closure claims if required artifacts are missing, stale, cannot be tied to the same commit/run/batch/dataset version, or cannot prove that human ground truth was unavailable during pipeline execution.

## 8. Recommended work order after upload release

1. Complete GAP-023's post-merge release evidence and install the generated APK.
2. Execute the small controlled upload smoke, then the real GAP-013/GAP-014 interruption/restart/storage test.
3. Prove GAP-015 with exact duplicate and two-to-three-file batch/isolation evidence; add explicit session/athlete grouping metadata.
4. Prove GAP-016 with one correlated app → API → Actions → the database → app transition.
5. Implement GAP-027 only after those infrastructure/upload dependencies close; validate the mobile workflow and freeze a pilot dataset version.
6. Measure/tune GAP-017, GAP-018, and GAP-019 on separate development footage without exposing the frozen holdout truth to the pipeline.
7. Execute GAP-020 against the frozen GAP-027 version, then run the separate post-run evaluator and review every video/artifact.
8. Exercise GAP-021 to a real terminal QA verdict.
9. Prove GAP-022 end to end through Stripe sandbox and protected delivery.
10. Build GAP-024's durable replay/evaluation/learning loop from reviewed results without merging blind truth into feedback automatically.
11. Automate GAP-025 contract drift detection and retire legacy routes when client evidence permits.

## 9. Audit maintenance rule

Every PR that changes upload, storage, batch semantics, dispatch, status, perception, identity, selection, rendering, QA, Review, Delivery, Discover, payment, deployment, database schema, feedback, annotation, dataset versioning, or evaluation behavior must update this file in the same PR.

A gap can move to **closed** only when every mandatory item has direct evidence, final-head CI/review passed, relevant production deployment/migration is verified, required real-device/service/footage validation passed, and no contradictory audit remains open without explanation.

Do not delete closed history. Move it to a dated **Closed gaps** section with the closing PR, commit, evidence links, and remaining monitoring obligation.
