# SportReel Annotation Studio — Product & Engineering Specification

Status: **APPROVED REQUIREMENTS + IMPLEMENTATION IN PROGRESS; current evidence ledger in §22**  
Date: 2026-10-30  
Target: single-user desktop-first local web application for development and evaluation; **not** public athlete-facing product.  
Repository product contract: [README.md](../../README.md).  
**No reset, deletion, storage migration, production deployment or pipeline execution is authorized by this document.**

## 1. Goals and non-goals

Create a persistent human-reviewed ground-truth catalog of original sport footage, with source timestamps, event inclusion/exclusion, athlete attribution and optional frame-level bounding boxes. Enable blind evaluation of the existing pipeline and later ML training without leaking labels into inference. Support new uploads and full replacement of the operational video batch indefinitely.

Out of scope for MVP: public accounts, payments, automatic face recognition/face embeddings, model training, changing production selection logic, automatic approval of AI-generated labels, cloud multi-user collaboration.

## 2. Deployment and operator workflow

- One operator on a personal computer. Preferred delivery: **localhost web UI** (desktop browser, keyboard and mouse) using existing Next.js/TypeScript and Python capabilities where appropriate. Package for local launch later; no public deployment or always-on hosting required for the UI.
- The UI may use an authenticated backend to access protected R2/database resources; credentials remain server-side, never in the browser. Single-user does not mean unauthenticated public endpoints.
- UI optimized for large screens, Hebrew RTL labels with LTR timecodes/filenames and frame-accurate controls; local cache permitted but not sole durable copy.
- Existing operator mobile application and production pipeline remain independent.

## 3. Storage isolation and durability (P0)

Production R2 prefixes `raw/`, `processed/`, `review/`, `approved/` are mutable *operational state*, not stable ground-truth identity. The existing cleanup service can delete video files under those prefixes. Never store the sole ground-truth copy there.

Proposed:
1. **Protected source archive** in a separate R2 bucket or equivalent independent storage boundary; copy original bytes on catalog admission, verify SHA-256 and size before marking `archived`. Use restricted credentials, deletion protection/retention appropriate to the operator, backups, and periodic restore drills. R2 object immutability/retention must be verified rather than assumed.
2. **Protected annotation database** with isolated schema or separate project and credentials. Pipeline runtime has **no SELECT, INSERT, UPDATE, DELETE** on human labels, athlete mappings, approved datasets or archives; do not inject ground-truth secrets into pipeline CI.
3. **Evaluation service** has read-only access to frozen annotations and read-only pipeline outputs, and writes its own evaluation results. Pipeline sees original footage only, not annotations or evaluator verdicts.
4. **Immutable annotation revisions**: append-only revision records, actor (single operator), timestamps, change reason, schema version, approval/freeze metadata. An approved revision is never silently overwritten; new edits produce a new revision.
5. **Backup and recovery**: scheduled database backups and independent backup/export of annotation metadata; recovery tests and integrity audits. Archiving must fail visibly when incomplete.
6. Store stable `source_id` (UUID) and `sha256` for exact-content deduplication; record many changing `storage_locations` with validity intervals. Never key labels to object path or display filename. Transcodes/crops get derivative IDs and provenance; do not assume hashes remain equal.

## 4. New-upload ingestion and reconciliation (P0)

- Accept existing original videos from `raw/`, `processed/`, legacy prefixes and verified upload metadata; explicitly exclude generated `review/`, `approved/`, previews, etc. Distinguish originals from derivatives by source-upload lineage and verified hash, not folder alone.
- New upload flow: upload completion/verification event -> durable ingestion queue -> hash and metadata extraction -> exact-content dedup -> archive original -> register source -> create thumbnail/proxy -> catalog entry `not_annotated`.
- Support batch import, e.g. 50 videos, with per-file progress, retries, resumable jobs and clear error states. On same bytes: reuse source identity; track new upload occurrence and batch membership. Same filename with different bytes is a different source.
- Reconciliation job periodically discovers verified source uploads missed by events and repairs incomplete catalog entries idempotently. Handle eventual consistency, partial uploads, retries, moves and storage outages.
- When production resets or files move, existing source identity and labels stay unchanged. When operational original is deleted, protected archive remains readable.
- Catalog status: `pending_archive`, `ready`, `not_annotated`, `in_progress`, `needs_review`, `approved`, `archive_error`, `unavailable`; distinguish ingestion state from annotation state.
- Source archive admission policy for future uploads configurable (archive all verified originals versus manually selected); default proposed: archive all admitted sources to prevent accidental loss, with retention/cost dashboard and explicit approval for destructive pruning.

## 5. Annotation data model

Proposed entities:
- `sources`: UUID, sha256, byte size, codec, resolution, fps numerator/denominator, frame count, duration, capture timestamp (if known), ingest state, archive reference, created_at.
- `source_locations`: source_id, provider/bucket/key, kind, observed_at, active, verified checksum.
- `upload_batches` and `batch_sources`: import history and many-to-many batch membership.
- `athletes`: opaque UUID, operator label, optional non-biometric descriptors, notes; avoid face embeddings or automatic cross-video biometric matching.
- `athlete_appearances`: athlete_id, source_id, local track/appearance id, confidence/uncertain flag, manual confirmation; cross-video linkage only with explicit operator confirmation.
- `segments`: source_id, start_frame, end_frame (define inclusive/exclusive consistently), athlete_appearance_id nullable, sport, event_type, inclusion decision (include/exclude/uncertain), reason code, freeform notes, created revision.
- `frame_annotations`: segment/appearance id, frame index, bbox normalized coordinates, visibility/occlusion, interpolation provenance, manual-vs-suggested status.
- `annotation_revisions`: immutable revisions, source_id, parent_revision, author, created_at, approved_at, review state, content digest.
- `dataset_versions` and `dataset_members`: frozen references to exact source hashes and approved revision IDs; split (train/validation/test), grouping and policy metadata.
- `pipeline_predictions`: run ID, pipeline version/commit, source lineage, predicted events/tracks and output artifacts.
- `evaluation_runs` and `evaluation_errors`: evaluator version, dataset version, metrics, matched/unmatched segments, diagnosis and evidence links.

Store canonical timestamps in frames against original video timebase, display as timecode; for variable-frame-rate media store presentation timestamps as needed. Never infer an exact frame from a rounded decimal time alone.

## 6. Annotation editor behavior

Desktop video player with waveform optional, thumbnail filmstrip and zoomable multitrack timeline. Start/end marking via keyboard, per-athlete tracks, colored inclusion/exclusion/uncertain states, direct segment editing, optional bounding-box drawing on frames, playback speed, single-frame stepping, notes, reject reasons, and quick athlete creation/selection.

Suggested keyboard shortcuts: Space play/pause; I mark in; O mark out; arrows frame-step; 1–9 choose athlete; N next unreviewed suggestion; Ctrl/Cmd+S manual save. All shortcuts editable and disabled while typing into fields.

Autosave drafts with optimistic concurrency, offline/error indication and recovery. Approved ground truth requires explicit operator confirmation; AI suggestions are stored in separate suggestion records and **never** silently promoted to approved truth. Track unreviewed footage; absence of a segment is not automatically a negative label. Support marking reviewed time ranges explicitly.

## 7. Evaluation and ML readiness

- Blind evaluation: isolate ground truth from inference, freeze dataset/version and pipeline commit, then run the pipeline on original footage.
- Deterministic matching by source ID, temporal overlap tolerance/IoU and athlete attribution; log ambiguous matches, double counts and reason codes. Report event precision/recall, athlete coverage, identity attribution, temporal accuracy, false positives, false negatives, wrong-athlete events, duplicate reels, output coverage and editing quality separately.
- Split by recording session/athlete where feasible to avoid near-duplicate leakage across train/test; keep a permanently held-out test set. No training on test or blind-evaluation labels.
- Model-training exports (JSONL/COCO-like or task-specific) are generated from **approved** revisions only, with schema versions, provenance, licensing/consent review and reproducible manifests. This spec does not authorize training or biometric identification.
- Error-review screen shows human segment, prediction, corresponding original frames, pipeline outputs, and source-to-render lineage. Preserve historical comparisons across model versions.

## 8. Approved primary UX and supporting screens

The operator selected **A — Precision Annotation Workbench** as the approved primary screen. B (library/batch ingestion) and C (evaluation) remain supporting screens, not competing primary UI designs. Detailed visual polish remains iterative:

**A — Precision Annotation Workbench (recommended)**  
Large source video at top-left; frame-accurate, zoomable multitrack timeline below; right-side form for surfer, event type, include/exclude, notes and bounding boxes. Keyboard-first. Good for intensive labeling.

**B — Library & Batch Triage**  
Card/grid of source thumbnails, upload batch, duration, archive verification, annotation progress, quick filters, next unannotated, bulk operations (non-destructive). Good for ingesting future batches.

**C — Athlete & Evaluation Explorer**  
Athlete directory with appearance galleries and uncertainty flags; side-by-side human-versus-pipeline video/timeline with highlighted misses, wrong identities and duplicates; filter by pipeline run/dataset version. Good for QA and model iteration.

Proposed navigation: Library | Annotate | Athletes | Datasets | Evaluations | Settings. All screens must display source archive integrity and save/sync status where relevant. Precision Studio layout is approved; visual styling can be refined through a local clickable prototype without reopening the architecture decision.

### Example interaction

New 10-video upload -> 10 queued ingestion records -> verified archive copies -> 10 cards appear -> operator opens a video -> marks frames covering 00:18.2–00:28.7 as a usable wave -> assigns Surfer #1 -> marks a second failed attempt as exclude -> reviews remaining time or explicitly leaves unreviewed -> approves revision 1 -> later run moves raw to processed and creates reels -> annotations remain unchanged -> evaluator compares predictions with approved revision 1.

## 9. Reset of last production run — separate approval gate

Operator requested returning originals to `raw/` and deleting outputs **from the last run only**. This is NOT authorized for execution by this design document.

Before any reset: identify exact last run ID, frozen batch, source manifests, current raw/processed keys, object hashes and references; ensure no active pipeline; make verified backup/snapshot; show operator an explicit dry-run inventory and deletion manifest. Restore originals idempotently without overwrites; delete only proven outputs owned exclusively by the selected run, after explicit confirmation. Preserve logs, run metadata and audit evidence. Never invoke broad `Clean Video Storage`, `full_clean`, or delete unrelated prior-run/customer assets.

## 10. Acceptance criteria

1. Upload 1, 10, and 50 new videos; every verified source eventually appears exactly once by content, with upload occurrences preserved.
2. Move source between `raw/` and `processed/`; annotations, approved revisions and archive playback remain unchanged.
3. Simulate operational cleanup in an isolated fixture; protected archive and annotation database remain untouched.
4. Simulate interrupted upload, hash mismatch, archive failure and ingestion event loss; recover through reconciliation with visible errors and no false success.
5. Annotate multiple surfers and overlapping events, exclude intervals, mark uncertainty, add bbox, approve and revise; reload retains exact frame positions and revision history.
6. Run pipeline without annotation credentials; verify access denied to Ground Truth.
7. Evaluate against frozen dataset; report correct matches, misses, duplicates and wrong-athlete assignments; repeat produces same results.
8. Prove backup restoration, archive checksum verification and audit logging.
9. No production mutations, new deployments, paid services or destructive reset before explicit approval.

## 11. Open decisions

- Precision Studio approved as primary layout; final styling and detailed interactions to be validated in a clickable local prototype.
- Archive policy/cost ceiling and verified provider retention capabilities.
- Whether the single-user app runs entirely local or uses a local UI with remote protected backend (recommended).
- Source footage consent/retention requirements and whether athlete identity should be session-local by default.
- Exact most-recent run ID and scope for future reset, to be confirmed in a separate dry run.

## 12. Editing Ground Truth — evaluate actual rendered video (approved scope)

**Goal:** assess not just event selection and athlete identity, but whether the *rendered output* frames the correct surfer and preserves useful wave context. This is a distinct third layer: (1) event truth, (2) tracking truth, (3) editing/composition truth.

### 12.1 Coordinate and time lineage

- Preserve a deterministic **edit decision list (EDL)** for every rendered output: `output_id`, `pipeline_run_id`, `source_id` and immutable source hash, output timestamp/frame -> source presentation timestamp/frame mapping, source dimensions, output dimensions, crop rectangle per output frame or time-keyframe, resize/pad/rotation parameters, playback speed and any stabilization transforms.
- Store and version EDL alongside output manifest; make it accessible to evaluator only after pipeline inference. When EDL is absent, use visual frame matching as an explicitly lower-confidence fallback and mark results `unverified_mapping`.
- Ground-truth surfer box is expressed in **source coordinates**. Transform into output coordinates using the actual crop and resize/rotation/padding transform; if a transform is missing, refuse exact center scoring rather than guessing.
- Multiple people and occlusion are expected. Preserve source-frame subject identity and confidence; mark `not_visible`, `occluded` and `unreviewed` separately.

### 12.2 Composition labels and operator controls

- Operator can choose a target framing mode per segment: `geometric_center` or `directional_lead_room`; optionally manually specify a desired normalized target point or desired crop box at selected keyframes.
- Keyframe labels can define desired crop path. Interpolated paths are proposals until reviewed; keep original operator labels and automated proposals separately.
- Editing Review tab in Precision Studio: synchronized **original source + rendered output**, overlay ground-truth athlete box, actual output surfer center, target center/region, crop boundary, safe margins and failure timestamps; click a failure to jump both players to corresponding frames.
- Permit dragging a proposed crop window on original footage, previewing an alternative edit without changing source video or overwriting the production output. Save operator-approved crop examples as new immutable editing revisions.

### 12.3 Metrics and evidence

- **Centering error:** normalized Euclidean distance from actual output surfer center to operator-selected target; report median, p95 and temporal distribution. A target of (0.5,0.5) is used only when geometric centering is selected.
- **Visibility:** percentage of *reviewed* frames with surfer fully visible; separately report partially clipped, completely missing and occluded frames. Do not treat missing detection as definitive disappearance without supporting evidence.
- **Edge violations:** frames where box crosses a configurable safe-area margin; distinguish partial clipping from intentional composition.
- **Tracking continuity:** source-linked identity switches, interruptions and incorrect-athlete output intervals.
- **Crop smoothness:** output crop center/scale velocity, acceleration and jerk, normalized by frame time and resolution; flag abrupt changes with configurable thresholds.
- **Wave context:** human-rated preservation of wave/trajectory and optional future machine-estimated context; do not present unvalidated heuristic as ground truth.
- Produce frame-level evidence and aggregate per segment, output, surfer, run and frozen dataset. Store evaluator version and thresholds with every report.

### 12.4 Evaluation correctness

- Compare outputs only to the **approved, frozen revision** selected for that evaluation run.
- Distinguish annotation coverage from actual quality; exclude unreviewed/uncertain intervals from strict aggregate scoring, and report their proportion.
- Do not optimize model hyperparameters or train on the held-out evaluation/test set. An alternative crop generated by an algorithm is a *proposal*, not a human-approved target.
- Evaluate timing decisions, subject framing, identity continuity and final output artifact quality independently; a correct event with a poor crop must still fail editing quality criteria.

### 12.5 Editing-specific acceptance tests

1. Known synthetic source boxes and crop transforms yield analytically correct output coordinates, including resize, pad and rotation.
2. Deliberately off-center surfer triggers centering deviation; directional lead-room is not incorrectly penalized as off-center.
3. Clipped surfer, identity swap and sudden crop jump are reported with exact output/source timestamps and replayable evidence.
4. Missing EDL is flagged as unverified, never silently treated as exact.
5. Operator adjustment of a crop creates a new approved editing revision without mutating original video, historical labels or production output.
6. Reset or movement of operational files does not change stored source identity, annotations, EDL lineage or archived evaluation reports.

## 13. Claude development handoff

Start with repository discovery and a non-destructive architecture audit. Confirm current upload events, R2 object lifecycle, database schemas, pipeline artifact/EDL provenance, cleanup paths, local dev scripts and existing security boundaries; report evidence and gaps before schema migrations.

Implement in stages with tests and review gates:
1. Protected source archive and catalog source identity, new-upload reconciliation, safe ingestion states and migrations.
2. Local desktop-first Precision Studio (video, multitrack segment editor, athlete identities, bbox keyframes, autosave/revisions, approval).
3. Dataset freezing and blind pipeline evaluation with reproducible reports.
4. Editing Review, EDL capture, source-to-output coordinate transforms, crop metrics and alternative crop preview.
5. End-to-end regression, recovery, authorization-denial and backup-restore tests.

Do not run destructive reset, remove production outputs, change production credentials or deploy paid infrastructure without explicit operator approval. Treat generated UI mockups as conceptual references rather than source assets or implemented screens.

## 14. Existing SportReel product contract — MUST NOT REGRESS

Read repository `README.md` and `docs/operator-pipeline-contract.md` before implementation. The canonical business contract is **one featured athlete per silent, vertical publishable reel**, complete eligible actions, evidence-backed hard rejects, and QA fail-closed. In particular:

- Default framing is **contain**, keeping the entire 4K source frame inside the 9:16 canvas. Source production is 4K/30 and canonical output 2160x3840/30, silent, maximum 90 seconds. Tracked destructive crop/zoom is exceptional and requires evidence-backed necessity; **do not change pipeline defaults** merely to optimize a centering score.
- Therefore editing evaluation must distinguish `contain` from `tracked_crop` and `pad` (if present). For `contain`, measure position and readability within the displayed source region and output canvas separately; do not classify a correct contain render as a crop failure. For tracked crop, calculate actual crop geometry and subject visibility.
- A surfer need not occupy geometric center in every frame; valid context, wave direction and full-source containment matter. An isolated high centering-error score is not grounds to discard a publishable reel.
- Other surfers in frame are expected. Never mark a reel wrong merely because another surfer appears; only target identity switch/attribution is a defect.
- No face enrollment, face embeddings or biometric account matching. Existing mandatory detector/tracker evidence stays mandatory; no Gemini-only fallback.
- Keep operator controls behind existing security boundary, and avoid interfering with upload, reset, approval, payment or delivery flows.

## 15. Implementation-ready UI interaction specification

### 15.1 Navigation and layout

Desktop baseline: 1440x900 viewport, responsive minimum 1280x720, RTL chrome, LTR video timecodes. Top bar shows project name, source name, source archive verified indicator, annotation revision and save status. Left collapsible sidebar: Library, Annotate, Athletes, Datasets, Evaluations, Settings.

Precision Studio:
- Main video viewport should occupy most available width. Show bbox overlays with stable color per appearance and selected athlete ID; clicking a box selects that appearance. Overlay visibility toggle must not modify saved labels.
- Below player: synchronized scrubber and zoomable timeline; one track per surfer plus optional global event/review track; overlapping segments allowed. Show event bars, explicit reviewed intervals and unknown/unreviewed areas distinctly.
- Right inspector: selected source and segment, athlete assignment, event kind, decision include/exclude/uncertain, reject reason, notes, bbox/keyframe controls and approval. Collapsible to prioritize footage.
- Video controls: play/pause, frame step, playback speed 0.25x/0.5x/1x/2x, jump to next segment, in/out marks, timecode, zoom timeline, fit timeline, keyboard shortcut help.
- Editing Review: side-by-side synchronized source and final render, source-to-output mapping indicator (verified/unverified), bbox/crop overlays, centering and visibility graphs, jump-to-failure list, proposed crop preview.
- Library: thumbnail grid/table toggle, search, batch/date/status filters, archive verification badge, count of approved/reviewed/unreviewed, `Continue annotation` CTA. Missing thumbnails do not block annotation.

### 15.2 Interaction states and validation

- Press `I` to set start; `O` to set end; create segment only if end > start and both are inside the source duration. Store half-open `[start_frame,end_frame)` interval for constant-FPS sources; for variable-FPS use exact presentation timestamps and indexed frame references.
- An event can overlap other events and have multiple appearance references if supported; the featured athlete must be explicit for athlete-specific evaluation. If unknown, choose `unknown`, never silently guess.
- Bounding box normalized `x,y,w,h` values each within [0,1], with positive width/height and box constrained to image bounds. Source dimensions and rotation are recorded. User can correct a proposed track at keyframes; generated interpolation is visually distinguished from manually confirmed boxes.
- Approve only after operator explicitly reviews the relevant interval and sees unresolved unknown/uncertain counts. Do not force all footage to be annotated before saving partial revisions; approval scope (segment/interval/source) must be explicit.
- Save status: `saving`, `saved`, `offline/pending`, `conflict`, `failed`; unsaved work must not be silently lost. Use local durable draft queue with replay and conflict UI, not local cache as authoritative storage.
- Accessibility: labels for controls, visible focus, contrast, non-color-only meaning, keyboard-only segment workflow, reduced motion where possible.

### 15.3 Example operator journey

Open Library -> select new batch -> source with verified archive -> player loads proxy preserving original timestamp mapping -> choose surfer or create new pseudonymous ID -> I/O segment -> classify wave -> draw bbox on 2–3 keyframes -> optionally request tracking proposal -> review/correct -> mark reviewed time range -> save draft -> approve revision -> freeze dataset -> run blind evaluator later. If source moves from raw to processed at any point, reload shows same source UUID, exact segment frames and approved revision.

## 16. Technical contracts and failure handling

### 16.1 Logical API (adapt paths to actual repo conventions after discovery)

- `GET /annotation/sources?status=&batch=&cursor=` paginated catalog; `GET /annotation/sources/:id` metadata and secure short-lived playback URL for protected archive.
- `POST /annotation/ingestion/reconcile` idempotent operator-only reconciliation trigger; asynchronous job returns job ID/status. Never blindly import generated output prefixes.
- `GET /annotation/sources/:id/revisions`, `POST /annotation/sources/:id/drafts` with expected revision/ETag, `POST /annotation/sources/:id/approve` with expected draft version; server validates frames and identity references.
- `GET/POST /annotation/athletes`, `GET/POST /annotation/datasets`, `POST /annotation/evaluations` (async, immutable version IDs), `GET /annotation/evaluations/:id`.
- `GET /annotation/outputs/:id/edl` and `POST /annotation/edits/:id/proposals` for editing QA. A proposal must never overwrite production output.
- API responses use consistent error codes: `INVALID_INTERVAL`, `INVALID_BBOX`, `VERSION_CONFLICT`, `ARCHIVE_UNVERIFIED`, `SOURCE_UNAVAILABLE`, `PERMISSION_DENIED`, `EDL_UNVERIFIED`, `INGEST_RETRYABLE`. Return human-readable Hebrew messages without exposing internal credentials.
- Pagination and bounded preview generation are mandatory for large collections; no loading 50 full-resolution videos into the browser simultaneously.

### 16.2 DB and ingestion invariants

- Unique index on exact `(sha256, byte_size)` for original content, with a collision/verification fallback; source UUID never changes. Multiple upload occurrences may point to one source.
- Ingestion is idempotent under repeated webhook delivery, batch re-import and reconcile; status transitions are transactional and auditable. Mark `ready` only after archive integrity verification.
- Avoid direct production storage rename as a prerequisite for annotation. Archive and catalog operations must be non-destructive.
- Never place service credentials in `NEXT_PUBLIC_*`, browser bundles, logs or test fixtures. Use least-privilege separate principals; include negative authorization tests.
- Data migrations are reversible where feasible, applied in test environment first, and do not alter production pipeline tables or policies without separate approval.
- Dataset split assignment groups near-duplicate recordings/sessions and linked athlete appearances to prevent leakage; freeze revision/hash manifests.

### 16.3 Explicit evaluation formulas

For a reviewed output frame with verified mapping, transform source bbox through actual EDL geometry to output pixel bbox. Normalize center to `(cx/Wout,cy/Hout)`. For operator target `(tx,ty)`, centering error is `sqrt((cx/Wout-tx)^2+(cy/Hout-ty)^2)`. Report distribution and coverage denominator. Edge violation when transformed bbox intersects operator-configured unsafe margin; visibility uses intersection area with displayed output bounds, while separately tracking occlusion. Crop smoothness uses timestamp-normalized derivatives of crop center/scale, excluding genuine edit cuts; compare only within continuous shots. Record thresholds/config and evaluator version. When evidence is missing, report `NOT_EVALUABLE` rather than a passing metric.

### 16.4 Recommended delivery milestones and definition of done

**M0 — Discovery + plan:** inventory exact repository routes, migrations, workflows, R2 lifecycle and output manifests. Produce gap matrix and implementation plan with file paths, dependencies, risks, tests and estimated complexity. No production changes.

**M1 — Safe local prototype:** clickable Precision Studio with synthetic/mock source and bbox/timeline, keyboard workflow and save states; operator can review layout. No real storage writes.

**M2 — Durable catalog:** isolated archive/database, migration/tests, ingestion/reconcile, source UUID/hash, verified archive playback, recovery/backup tests; test data first.

**M3 — Human annotations:** multitrack segment editing, athlete appearances, bbox keyframes, drafts, approvals, revision history, reviewed coverage, autosave/conflict handling; end-to-end browser tests.

**M4 — Blind evaluation:** dataset freezing, access-denial test for pipeline, source/prediction alignment, reproducible event/tracking metrics and evidence dashboard.

**M5 — Editing QA:** EDL output provenance, source/render sync, contain-vs-crop evaluation, centering/visibility/continuity/smoothness metrics and operator-approved alternative crop proposals.

For each milestone: commit scoped changes to feature branch, run relevant lint/type/unit/integration/E2E tests, attach test logs and sample screenshots, document known limitations, and obtain operator approval before production resource changes. Do not claim `PASS` without execution evidence. Never implement a destructive last-run reset as a side effect of this project.

## 17. Decision log

Approved: single-user desktop-first local interface; Precision Studio as primary annotator; library and evaluation as supporting views; future upload support; immutable independent Ground Truth; temporal/identity/tracking labels; editing-quality assessment of actual renders.

Pending: precise archive service/cost and retention settings; consent and source retention; final visual details; local-only versus localhost UI with protected remote backend; approval of any real cloud resource creation and last-run reset. Claude should make reversible defaults for mock implementation, clearly flag decisions needing authorization, and continue non-destructive work rather than blocking on minor styling choices.

## 18. Multi-sport catalog and sport-aware annotation (approved requirement)

The catalog is **multi-sport by design**; surfing is the initial reference workflow, not a hardcoded system-wide assumption. The existing SportReel README requires sport-specific action definitions with a shared athlete/reel business contract.

### 18.1 Taxonomy and data contracts

- Add a versioned `sports` registry: stable machine key (e.g. `surfing`, `football`, `basketball`, `tennis`), Hebrew/English display names, enabled flag, schema/taxonomy version. Do not rely on translated display strings as identifiers.
- Each source has an explicit `primary_sport_id` or `unknown/unclassified` until reviewed; optional many-to-many `source_sports` supports mixed-sport footage, with sport assignment per segment authoritative when different. Never infer or overwrite operator-confirmed sport from filename or AI guesses.
- Add `sport_event_types` with stable sport-scoped event keys, display labels, optional parent event category and configurable required attributes. Examples: surfing `wave_ride`, `takeoff_attempt`, `paddling`; football `shot`, `pass`, `goal`; basketball `shot`, `assist`, `rebound`; tennis `serve`, `rally`, `point`. These are initial examples, not exhaustive or hardcoded enum restrictions.
- Every segment references a sport and a sport-scoped event type; validate compatibility server-side and in UI. Preserve historical taxonomy version in approved annotation revisions and frozen datasets; retiring an event type must not invalidate existing annotations.
- Keep sport-neutral base entities: sources, athletes, appearances, tracks, segments, boxes, reviewed ranges, revisions, datasets, predictions and evaluations. Sport-specific attributes live in versioned validated extension payloads or normalized tables when justified, not dozens of nullable sport-specific columns.
- Support operator correction of sport labels and bulk classification for uploads, with auditable revisions; do not silently reclassify approved data.

### 18.2 UX and ingestion

- Library displays sport badge, sport filter, `Unclassified` queue and bulk assign action. New footage may have a suggested sport from metadata/model, but suggestion is clearly labeled and requires confirmation.
- Annotation inspector sport selector determines available event types and relevant sport-specific fields. Changing sport warns about incompatible existing event labels and offers explicit remapping; never delete them automatically.
- Segment timeline and athlete identity remain sport-agnostic. Multiple sports can appear in one source; event overlap and athlete attribution remain supported.
- Settings includes sport/event taxonomy administration, with validation, versioning and no-code addition of new sports/event types.

### 18.3 Sport-aware evaluation

- Evaluation config and metrics declare sport/taxonomy version and event matching policy. Shared metrics: timing, athlete identity, track continuity, subject visibility, source/output lineage and technical output QA.
- Sport-specific metrics: surfing wave completeness and wave context; football play/action context; basketball ball/hoop context where annotated; tennis court/ball context where annotated. Do not claim to measure unannotated ball/wave/court context automatically.
- Maintain shared contain-first framing and publishable-reel contract across sports; do not introduce crop changes merely to improve a sport-specific score.
- Split datasets by source/session and athlete as appropriate, stratify by sport where feasible, and report per-sport quality and coverage. Do not aggregate scores across sports without denominators and transparent weighting.
- Existing surfing labels/data remain readable after migration; supply migration/backfill with explicit `unknown` where sport cannot be proven rather than assuming every historical video is surfing.

### 18.4 Acceptance tests

1. Import surfing, football and mixed-sport sources; classify/filter by sport, including unknown.
2. Create sport-specific segments in one source, validate incompatible sport/event pairs are rejected.
3. Add a new sport and event type through configuration without application code changes.
4. Reclassify a draft and preserve audit history; approved historical revisions and frozen datasets remain unchanged.
5. Produce sport-separated evaluation reports, with no cross-sport event matching.
6. Verify legacy surfing annotations and existing pipeline workflows remain backward compatible.

### Phase B implementation impact

Include sport registry, sport-event taxonomy, source and segment sport classification, versioned schemas, sport-aware ingestion/UI filters and evaluation grouping in Phase B's gap matrix and migrations. Prefer schema-driven extensibility over sport-specific forks. Build and test the general contract with surfing and at least one additional sport, without requiring production changes until explicitly approved.

## 19. Implementation notes — M1–M5 (as built)

Product requirements above are unchanged. These are technical adaptations discovered during implementation (see `annotation-studio/` and `docs/annotation-studio/STATUS.md`):

- **Delivery form:** zero-dependency Node 22 service (`node:sqlite`) + vanilla ES-module UI under `annotation-studio/`, bound to `127.0.0.1`, per-install token. The R2 archive and separate database project in §3 are expressed as adapters (`ArchiveStore`, `db.mjs`); only local implementations exist. Creating the real resources still requires operator approval.
- **Revision storage:** an approved revision is one immutable JSON document (`annotation_revisions.content`, schema 1) with a SHA-256 content digest, instead of separate normalized `segments`/`frame_annotations` tables. Segments reference persistent `athlete_id`s; `athlete_appearances` rows are derived per (athlete, source). Normalized projections for training export are produced from frozen revisions (`exportJsonl`).
- **Drafts vs revisions:** drafts are mutable with optimistic `version`; only approval creates a revision. Idempotent when the digest is unchanged.
- **Approval gating:** unresolved counts (`uncertain` segments, `include` with unknown athlete) require explicit `acknowledge_unresolved`; approval also requires `ingest_state='ready'` (verified archive).
- **Intervals:** half-open `[start_frame, end_frame)`; the `O` key marks the *current* frame as included (`end = frame + 1`). Seeking uses mid-frame time `(f+0.5)/fps`. Proxy videos are constant-fps VP9/WebM with the source frame rate.
- **Editing evaluation:** `edl/v1` (shots with linear crop interpolation in source pixels, optional output rotation, optional `subject_track`); `contain` is never scored against a centre target; no EDL or `mapping:"visual_match"` ⇒ `NOT_EVALUABLE`/`unverified_mapping`. The production pipeline does not emit this format yet (separate approval).
- **Evaluator identity mapping:** pipeline athlete keys are mapped to GT athletes by deterministic co-occurrence over temporally matched events; deviations are reported as `wrong_athlete`.

> **Historical implementation snapshot:** This section records Phase B status as documented on 2026-10-31. It is not a current release qualification. Subsequent merged Precision Studio V2 code and outstanding gaps are tracked in **§22**. Do not read the older live-R2 `BLOCKED` statements as contradicting later operator-reported local trials; those trials still require independent evidence.

## 20. Implementation notes — Phase B (infrastructure and pipeline integration)

Status of live infrastructure and real-footage validation: see `docs/annotation-studio/STATUS-PHASE-B.md`. Product requirements are unchanged; technical adaptations:

- **Pluggable backends.** Catalog: SQLite (default) or PostgreSQL (`STUDIO_DB_URL`, role `gt_studio`); archive: local write-once or `R2Archive` (`STUDIO_R2_*`, dedicated bucket). Schema/roles live in `annotation-studio/db/` (never under `database/migrations/`) and are applied only by `npm run migrate` with an admin connection.
- **Isolation is privilege-based.** `service_role` bypasses RLS, so Ground Truth is protected by schema ownership and `REVOKE`s (tested against real PostgreSQL roles), with RLS and append-only triggers as additional fences. The evaluator uses role `gt_evaluator` with access to `frozen_*` views, predictions, and its own results only.
- **Archive deletion protection** cannot be expressed in an R2 token (Object R/W includes delete): use a bucket-lock retention rule on the archive prefix (verified live by a probe before use), a separate Studio token, an independent second copy, and the adapter exposes no delete.
- **Zero-extra-cost infrastructure decision (2026-10-30):** default is local-first (SQLite + local write-once archive) with independent encrypted backups; the PostgreSQL/database schema and the R2 archive remain tested options. A new database project (from $10/month) and metered R2 usage beyond the free tier are not adopted without explicit approval. See `docs/annotation-studio/phase-b/INFRASTRUCTURE-DECISION.md`.
- **`edl/v1` additions:** per-shot `mode`, `source_sha256`/`source`, `keyframes` (piecewise-linear crop in output frames), `subject_track`, and top-level `blends`; reel `mode` may be `mixed`. Cross-dissolve frames are excluded from scoring.
- **`predictions/v1`:** produced from the existing candidate ledger + EDLs; carries `run_id` and the full code commit; the importer rejects exports without them. Rejected candidates are diagnostics (a missed GT event overlapping a pipeline rejection is reported as `pipeline_rejected`).
- **Export is opt-in and observational:** `SPORTREEL_EXPORT_EDL=1`; rendering arguments are unchanged (tested). EDL records are built from the exact values passed to ffmpeg and checked against rendered pixels.

### 20.1 Multi-sport (§18) — as built in PR #312
- **Implemented (SQLite + PostgreSQL `0002_sports.sql`):** `sports` and `sport_event_types` registry (stable machine keys; Hebrew/English labels; `enabled`; per-sport `taxonomy_version`, bumped and audited on every change; rows are never deleted — retiring only hides a type from pickers). `sources.primary_sport_id` (NULL = unclassified, **never backfilled to surfing**; changes are audited with before/after). Per-segment `sport_id` override for mixed footage; the server stamps `resolved_sport_id` into stored content so frozen revisions are self-describing for the blind evaluator. Server-side sport/event compatibility (unclassified sources accept only the legacy keys); per-event-type required attributes (`segment.attrs`). Reclassifying a source with incompatible draft segments is refused with the list; the operator remaps explicitly (nothing is deleted); approved revisions and frozen datasets are untouched. `taxonomy_versions` is pinned on every approved revision and in dataset manifests. Evaluation never matches across sports and reports `by_sport` denominators (`eval-1.1.0`). `predictions/v1` events may carry `sport_id` (per event or per source; the exporter sets it only from the ledger or the operator-set `SPORTREEL_SPORT` — never inferred). New sports/event types are added in **הגדרות ענפים** without code changes. Backup/restore carries the registry.
- **Acceptance tests (§18.4):** (1) classify/filter/bulk incl. unknown, (2) incompatible pairs rejected, (3) new sport via configuration, (4) reclassification keeps audit and history, (5) sport-separated evaluation, (6) legacy data readable — `annotation-studio/tests/sports.test.mjs` (SQLite and PostgreSQL) and browser scenarios in `tests/e2e/workflow.mjs`.
- **NOT implemented (future phase, stated so it is not mistaken for done):** model/metadata **suggested** sport with confirmation (there is no AI sport classifier; every classification is operator-made); many-to-many `source_sports` table (mixed footage is covered by the per-segment override, which §18.1 declares authoritative); dataset **stratification** by sport (splits remain group-aware by session, per-sport coverage is reported in evaluations only); sport-specific quality metrics (wave completeness, play context, ball/hoop/court context) — only shared event timing/identity/visibility metrics exist and the tool does not claim to measure unannotated context; `kind/category` hierarchy beyond `parent_key` storage.

### 20.2 Permanent RAW and cloud source catalog (2026-10-31)
- **RAW is permanent.** Original source videos under `raw/` are never moved, replaced or deleted by any code path. "Processed" is a small marker object under `metadata/source_state/` pinned to the object's size and ETag; Reset/rerun forgets markers; exact-upload dedup excludes a duplicate from a run but never deletes it; web-API cleanup is restricted to derived outputs (`review/ approved/ pending_* previews/`); the shared R2 helper refuses `raw/` and `processed/` videos outright (`ProtectedSourceError`). Legacy sources that exist only under `processed/` are recovered by verified **copy** only (`scripts/raw_recovery.py`, SHA-256 must match the durable record, never overwrites, apply gated by an explicit confirmation). `scripts/test_raw_source_protection_contract.py` inventories every deletion call site in the repository and fails on any new, unreviewed one. **Limit:** this is code-level protection; a holder of the pipeline's read/write R2 key can still delete by hand — enable a Cloudflare bucket lock for hard enforcement.
- **Cloud catalog.** The Studio can list, view and label SportReel's existing R2 videos in place (`server/cloud.mjs`): read-only client (GET/HEAD only, no write-capable method), credentials stay in the local server, video reaches the browser through the authenticated `/media` route with Range support, a frame-exact proxy is built locally (never in the bucket), identity is `sha256+size` from the durable record and must be re-verified from the bytes before Ground Truth can be approved. Ground Truth stays in the local SQLite database.
- **Not implemented / not verified:** live R2 listing and a real-footage read-only test (no R2 access from the build environment — **BLOCKED**); metadata auto-sync from database (a JSON/CSV export is used instead, to keep production credentials out of the Studio); automatic copy of cloud originals to a second device (the Studio reads in place; backing up R2 itself is a separate decision).


> **Implementation note:** The V2 interface, ownership model, BOX QA and OCC are now present in merged source code. **Design approval and code presence are not proof of full qualification.** §21 remains the normative target; consult §22 for what has and has not been verified at the current HEAD.

## 21. Approved Precision Studio V2 — manual owner catalog, track QA and usable UX (2026-10-31)

**Operator approval:** The operator approved the interactive Precision Studio V2 prototype and explicitly required a quick manual answer to **"Which surfer does this video belong to?"** as part of cataloging, independently of creating any event. This section is normative for future implementation and supersedes earlier *proposed UI layout/wording* in §§8 and 15 where inconsistent. It does **not** supersede footage/source security, the production pipeline contract, approved revision immutability, blinded evaluation, or the v1 annotation-guideline semantics. The approved interactive prototype is stored at [docs/annotation-studio/design/precision-studio-v2-approved.html](../annotation-studio/design/precision-studio-v2-approved.html) with a **synthetic footage placeholder**, not real SportReel footage. See [PRECISION-STUDIO-V2-IMPLEMENTATION.md](../annotation-studio/design/PRECISION-STUDIO-V2-IMPLEMENTATION.md) for detailed UI/data/API/test contracts.

### 21.1 A video belongs to a surfer — manual catalog ownership (P0)

1. A source video has an explicit, nullable **catalog owner surfer** (\`owner_athlete_id\` or equivalently named schema field) selected *by the human operator*. The default for existing and new sources is **Unassigned**, not inferred from upload metadata, filename, first detected person, a segment's athlete, or camera position. The operator may choose an existing pseudonymous surfer or create one in the same flow.
2. Place a prominent **"שייך לגולש" / Assign to surfer** action on each **Library/Cloud Catalog** video card/row, and in the video header. It must work **before any segments or bounding boxes exist**. Searchable picker, quick-create, explicit Unassigned/Unknown/Needs-review choices, and a visible "שויך ל־גולש X" result; single-click entry, few actions to finish. The catalog owner can be changed after an explicit confirmation, without deleting history.
3. **Exactly one primary catalog owner per source** in V2; a source can separately contain **many visible surfers**. If footage genuinely belongs to multiple people, do not guess a single owner: record unresolved and support multiple appearances/event owners. Future multi-owner requirements must use an explicit additional relation and must not silently broaden this field.
4. **Catalog owner != visible appearance != event's performing surfer != target for a specific edit.** Never propagate ownership automatically to all events, boxes, or pipeline targets. Every event carries its own primary performer; other surfers/bystanders can remain visible, with no forced owner identity. Any proposed "use catalog owner as performer" is a suggestion requiring an operator action.
5. A **Surfer Workspace** must show all **manually assigned videos** (even those with zero segments), linked confirmed/uncertain appearances, video thumbnails, counts and progress, events, and track-QA status. A video may be found by its owner from either direction; filters/search and bulk assign must be safe, scoped, previewed and auditable.
6. Link by immutable **source_id/content identity**, not R2 path, file name or upload position. Store assignment author, time, confidence/verification/review state, reason when reassigning, and append-only audit/revision history. Updates must not rewrite approved annotation revisions or frozen datasets; historical catalog state remains reconstructible. Use optimistic concurrency; provide explicit undo via compensating action.
7. **Migration/backfill:** Preserve existing \`athletes\`, \`athlete_appearances\`, draft segments, keyframes, revisions and source identities. Do not automatically promote existing segment athletes to catalog ownership; show **Unassigned** until operator confirms. Distinguish confirmed/uncertain appearances; cross-video same-person identification remains human-confirmed and non-biometric.
8. Source owner assignment is part of the manual cataloging workflow, **not** a claim that the person is visually verified to perform every marked event.

### 21.2 Box-on-surfer verification across time (P0)

1. Bounding boxes are **candidate spatial annotations**, not self-validating evidence. Preserve normalized source-frame coordinates, exact source-frame mapping, segment association, athlete/appearance identity, visibility and origin (\`manual\`, \`interpolated\`, \`suggested\`); add explicit **human verification provenance** independent of interpolation.
2. On every relevant segment/track, offer an obvious **"סמן גולש" / Draw box**, then **"אמת BOX" / Verify box** workflow directly in the main workbench. Support creating/correcting/resizing a box, zooming/inspecting a high-quality source frame, and identifying the linked surfer from a clear label/color.
3. A candidate BOX must be checked on source frames **at the beginning, during movement, at the end, and at risk points**: occlusion, crossings, abrupt movement, subject exits/returns, low visibility, tracker hand-offs and large coordinate jumps. Sampling density must be configurable and evidenced; a single checked frame never verifies a whole track. Track confidence and coverage are shown separately.
4. Human decisions are explicit per sampled frame/interval: **Correct on surfer**, **Wrong surfer/position — correct**, **Not visible / occluded**, **Cannot determine**. Record reviewer, timestamp, source-frame identifier, correction, and inspected range. Persist these with revision/audit and allow re-review.
5. The UI must render manually confirmed, interpolated, algorithmically proposed and unverified boxes differently (text/icon + style, not color alone). **Interpolation is not AI tracking**, and suggestions are not Ground Truth until independently checked. No metric may call a span "verified" when only endpoints were approved or when an identity switch is unresolved.
6. A confirmed wrong-surfer/crossing/visibility problem creates an actionable **Needs correction** flag and review task, linked to precise frames. Assignment of the video to a catalog owner must **not** make a wrong box pass.
7. Manual box work must never trigger production retraining, pipeline changes, new image biometrics, or automatic same-person recognition. Retain blind evaluation boundaries.

### 21.3 Clear operator-facing state model (P0)

Expose independent, plain-language axes. **Never collapse** them into one generic "status" pill:
- **Video workflow:** \`טרם התחיל\` / \`בעבודה\` / \`דורש בדיקה\` / \`מוכן לאישור\` / \`מאושר\`. Distinguish computed versus operator-requested Needs Review; the operator can flag a video for review even without a segment.
- **Video catalog owner:** \`לא שויך לגולש\` / \`שויך לגולש X\` / \`שיוך לא ודאי — דורש בדיקה\`.
- **Event type and outcome:** What happened, key moments, start/end frames, primary performing surfer, sport-aware type.
- **Event usability:** \`שימושי\` / \`שימושי חלקית\` / \`לא שימושי\` / \`לא בטוח\` with structured reason codes, confidence, incomplete/duplicate/occlusion context. The older \`include/exclude/uncertain\` selection/evaluation field is a **separate explicit decision**, not a substitute for usability. No automatic \`include\` default for newly created segments.
- **BOX track QA:** \`טרם נבדק\` / \`אומת בטווח שנבדק\` / \`דורש תיקון\` / \`לא ניתן לקבוע\`; show inspected-frame count/range and confidence; never assert full-track verification on partial evidence.
- **Save/approval/source identity:** Draft auto-save status; separate human-approved immutable revision; separate SHA-256 source verification and backup availability. "Saved" never means "approved"; "33% inspected" never means "33% of work complete."

Use actionable words, concise explanations and one obvious primary next action at a time. The operator must understand the difference between **which surfer owns the video**, **who performed the action**, **which frames are visually verified**, and **whether the event should enter a training/evaluation set**.

### 21.4 Approved V2 visual/interaction contract (P0/P1)

- **Approved visual direction:** Precision Studio V2, dark navy professional dashboard with restrained cyan/blue actions, readable spacing and clear accessible state chips. Left navigation/library and source list; large **central player** with surfer identity overlays; **right inspector** for selected event, assigned surfer and evidence; bottom synchronized zoomable multitrack timeline, filmstrip frames, event markers and per-surfer track rows. Desktop-first, responsive at 1440x900 and 1920x1080. Hebrew RTL controls, LTR timecodes, accessible text and focus.
- Keep catalog owner assignment visible and reachable in **Library**, **Cloud** and **Video Header**, not hidden inside an event form. The Surfer Workspace displays videos assigned without any event.
- Show quick **Basic** first: choose video owner -> select/create event -> performer -> usability -> decision/reason/confidence -> verify boxes where needed -> save/ready for review. Keep advanced tracking, frame quality, edit-composition, version history and evaluator panels available but collapsed until needed.
- Existing video with segments opens with a clearly selected segment (or an unmistakable "choose segment" entry), not a blank inspector. Existing draft changes and review states are never silently lost. Display logical workflow guidance and keyboard/mouse affordances.
- Preserve player frame precision, multi-track overlap, source-frame-to-proxy mapping, keyboard-first flow, autosave/offline/conflict handling and immutable approvals. Correct \`I/O\` range selection and approval semantics; do not imply that a partial scope was independently approved if the storage records only a whole-document revision.
- Use thumbnail/presence indicators and an easily searchable/filterable **Surfer Video Catalog**. One-step continue/resume and operator-curated queue. Do not show synthetic/test fixtures in the same primary list as 24 real DJI sources unless the operator enables test content.
- Prototype is an **interaction/design reference**, not tested production code. Recreate the visual and behavior faithfully but ensure real source data and accessible controls; no fake operational confirmation.

### 21.5 Video quality is independent of annotation quality (P1)

- Current Studio **proxy** is intentionally low-resolution (approximately 640px width VP9 CRF 38); it does not represent source or final reel quality. Current pipeline render **target** is 2160x3840 with different encoding settings; this alone **does not prove** published reels preserve detail.
- Offer **Quick Preview** and **Inspect Original Quality** options. High-resolution QA frames/proxies must preserve mapping to the exact immutable original/source frames, work with secure local streaming without exposing R2 credentials, and must not mutate RAW.
- Before claiming a reel-quality PASS, compare a real original DJI source frame, Studio proxy and actual published/rendered reel at mapped source/output times, including crop/zoom, subject sharpness, compression, fps and output dimensions. Quality findings go to editing QA, not a mistaken source-label downgrade. Do not deploy pipeline render changes without separate authorization.

### 21.6 Full-spec coverage and final definition of done

Implementation is **not complete** merely because the demo renders or one real video was tagged. Reconcile **all** mandatory requirements in this specification §§1–21 and in \`docs/ground-truth-annotation-system-design.md\`, \`docs/ground-truth-annotation-guidelines-v1.md\` and \`docs/ground-truth-annotation-design-review-addendum-v1.md\` (including owner/performer distinctions, identity uncertainty, usability, reason codes, important moments, partial-action boundaries, annotation sets, physical-action lineage, review workflows, operator cursor, versioned confidence, immutable approval, and blind evaluation). Where an older mobile-first/deployment proposal conflicts with the explicitly approved desktop Local First decision, keep the current approved delivery architecture and preserve the underlying labeling invariant.

**Required acceptance evidence:**
1. A real cloud video (R2 GET/HEAD only) with **no segments** is assigned directly to a real existing pseudonymous surfer; the Surfer Workspace immediately lists the video. Restart returns the same owner with no new event created; changes/reassignment are audited.
2. Another surfer visible in that source does not change the catalog owner, and an event may have a **different performing athlete** from the catalog owner. Assignment does not affect source hash or pipeline.
3. At least two manual box keyframes and generated candidate boxes are inspected at begin/middle/end and at an identity-crossing edge case; a wrong box is caught, corrected, versioned and rechecked. Unreviewed interpolated frames are never marked as verified.
4. Existing saved drafts and revisions, local SQLite, PostgreSQL adapter/role isolation, Cloud R2 catalog, raw-protection paths and pipeline CI remain compatible through an additive and reversible migration. No silent \`include\` or \`approved\` promotions.
5. The operator can complete a full surf video annotation flow, reason about unusable/partial events, mark reviewed coverage, request review and approve immutable Ground Truth only when permitted. Verify exact save/reload/undo/redo and accurate scope.
6. Cross-video owner filtering, bulk assignment with dry preview, search and "Continue" work; no duplicate sources or false cross-person identity merges.
7. Playwright screenshots at 1440x900 and 1920x1080 match the accepted V2 design structure and workflows. Test keyboard, mouse, accessibility, responsiveness and error state.
8. Show a separate **real-world output-quality comparison** or mark it \`NOT_TESTED\` with no unsupported quality guarantee.
9. Provide a requirement-by-requirement traceability matrix with \`PASS\`/\`FAIL\`/\`BLOCKED\`/\`NOT_TESTED\`, executable tests and direct evidence; keep incomplete requirements visible. CI green on final head before merge recommendation.
10. No additional paid services, no destructive cloud actions, no production deployments, no workflow trigger on real uploads, no PR merge without explicit operator approval.

**Change policy:** this is approval to **document V2 as the implementation target**, not permission to write to R2, change production, overwrite existing approved labels, or merge code.


## 22. Current implementation and qualification ledger — 2026-11-02 (living status, not a release claim)

**Authoritative requirements:** §§1–21 of this product specification; [Ground Truth system design](../ground-truth-annotation-system-design.md); [v1 annotation guidelines](../ground-truth-annotation-guidelines-v1.md); [normative design review addendum](../ground-truth-annotation-design-review-addendum-v1.md); and [approved Precision Studio V2 UX contract](../annotation-studio/design/PRECISION-STUDIO-V2-IMPLEMENTATION.md). Section 22 does **not** weaken any normative requirement. It clarifies implementation/evidence and required qualification; a code implementation alone does not imply acceptance.

**Verified repository baseline at this update:** `origin/main` matched commit [`ea73b8647d95f76516c71ec8b8eb61e012196327`](https://github.com/yotamfried-ux/Video-editing-with-drone/commit/ea73b8647d95f76516c71ec8b8eb61e012196327). This includes commits `f8127a6` (V2), `0f7873d` (first hardening) and `a7e6e40` (final hardening). An operator report quoted a different full SHA beginning `ea73b86422d3...`; that SHA **does not resolve to a GitHub commit**. Always re-fetch current `main` and pin evidence to the actual full SHA.

**Qualification vocabulary:** `CODE_PRESENT` means the inspected source includes an implementation; `TEST_PRESENT` means a checked-in test exists but was not executed as part of this documentation audit; `REPORTED_LOCAL_PASS` means operator/agent output claimed a live test without independently accessible raw logs/artifacts; `VERIFIED_PASS` requires executable evidence tied to the exact commit/environment; `FAIL` means a concrete observed code gap or failed check; `NOT_TESTED` means unavailable evidence; `BLOCKED` means a real authorization/environment dependency. The terms are deliberately distinct from the system's annotation statuses.

### 22.1 Evidence-backed implementation matrix

| Requirement / capability | Current status and direct code evidence | What remains before acceptance |
| --- | --- | --- |
| Local-first server, SQLite, immutable approved revisions and R2 source isolation | `CODE_PRESENT`: `annotation-studio/server/app.mjs`, `server/db.mjs`, `server/annotations.mjs`, `server/cloud.mjs`; cloud connector issues GET/HEAD only | Real operator-instance security, source SHA, backups and restore must be checked; no external writes |
| Manual source-video owner assignment (zero-event videos), independent from visible appearances and event performer | `CODE_PRESENT` + `TEST_PRESENT`: `server/catalog_owner.mjs`, `web/js/library.js`, `web/js/cloud.js`, `web/js/others.js`, `tests/owner_catalog.test.mjs` | Real UI save/reopen/restart, filter, bulk, audit and mixed owner/performer identities on isolated GT data |
| Strict owner assignment OCC, including bulk and cloud paths | `CODE_PRESENT` + `TEST_PRESENT`: required numeric `expected_version`, SQL compare-and-swap, `VERSION_CONFLICT`, rollback, UI version submission; `db/migrations/0005_v2_owner_version.sql` | Execute concurrency HTTP/Playwright and SQLite/PostgreSQL parity; investigate cloud-to-source version consistency and API rejection of all missing/malformed versions |
| BOX draw/edit separated from human verification | `CODE_PRESENT` + `TEST_PRESENT`: `web/js/annotate.js` starts new/edited keyframes at `unreviewed`; explicit Confirm/Wrong actions; `tests/box_qa.test.mjs` | Verify actual source frame evidence, identity-crossing behavior, correction history, temporal coverage and no stale approval after changing geometry/performer |
| Precise server-side BOX verification invariant | **`FAIL` / P0 candidate:** in `server/annotations.mjs`, `verified_correct` can be accepted when the only evidence is *a keyframe elsewhere in the segment*, not an actual valid box bound to the frame/athlete/current geometry; the UI can record approval without `curBox` | Remove this fallback; require exact frame-specific real/canonical candidate evidence or a proven source-mapped interpolated candidate **at that frame**, with an explicit human attestation, source/box version and athlete; reject empty, stale, mismatched and out-of-range assertions; test crafted hostile API documents |
| New segment default states | **`FAIL` / P1 candidate:** `web/js/annotate.js:createSegment` defaults dataset decision to `uncertain` correctly, but defaults usability to `usable`, risking premature positive labels | New usability must initially be `uncertain` until human decision; preserve historic records; verify incomplete/partial/not-visible conditions and actual dataset inclusion separation |
| Annotator UI / approved dark V2 workbench, multitrack, library & surfer workspace | `CODE_PRESENT` in `web/js/annotate.js`, `library.js`, `others.js`, `app.css`; approved reference in `docs/annotation-studio/design/precision-studio-v2-approved.html` | `NOT_TESTED` against the original accepted visual baseline on 1440×900 and 1920×1080 in this audit; real-world operator journey and accessibility evidence required |
| Ground Truth draft/approval and unresolved review semantics | `CODE_PRESENT` for revisions/approval in `server/annotations.mjs`; current `unresolved()` checks undecided events and missing performer but does **not** exhaustively establish temporal BOX identity/coverage, usability or review-task closure | Define and enforce scientifically honest approval/ready-to-review gates per scope. No blanket `approved` when mandatory frame/identity evidence is unknown. Explicit exceptional acknowledgement must be auditable, limited, and never mean verified |
| Independent backup & recovery | `CODE_PRESENT` + `TEST_PRESENT`: `server/offsite.mjs`, `scripts/gt-offsite-backup.mjs`, `tests/offsite.test.mjs`; AES-256-GCM encrypts the **logical DB export** | **Security gap:** physical `.sqlite` snapshot and backed-up local original footage are **not encrypted by that AES envelope**. Confirm encrypted-at-rest filesystem or encrypt these files, validate key recovery/ACLs, real restore from independently verified destination and recurring scheduling; different volume IDs alone do not prove separate physical devices |
| Cloud R2 live catalog and DJI 4K trial | `REPORTED_LOCAL_PASS`: operator reported 116 catalog objects (93 `raw/`, 23 `processed/`), source playback, assignment and f20/f60/f99 review | `NOT_TESTED` independently in this audit: no verified live read-only credentials, cloud receipts/source hashes, browser traces or safely retained local qualification artifact; use approved read-only environment and an isolated working GT copy |
| Unit/integration suite | `TEST_PRESENT` including owner, BOX, offsite, API, SQLite and PostgreSQL; latest operator report claims **104/104** local tests | `NOT_TESTED` independently here: rerun exact commands, capture raw exit codes, results and SHA; check PG and role-isolation separately |
| CI / browser E2E | `.github/workflows/annotation-studio-check.yml` runs on matching **pull_request** paths; `tests/e2e/run.mjs`, `workflow.mjs`, `cloud.mjs` use synthetic media/S3 stub | No independent matching GitHub Actions pass on the actual merged `ea73b864...` was established in this audit. Re-run on a new PR and preserve logs/screenshots; synthetic E2E does not prove real 4K annotation accuracy |
| Editing output quality and source-to-reel mapping | `CODE_PRESENT` for proxies/source playback and evaluation paths; Studio proxy is intentionally 640px, VP9 CRF38 | Actual final rendered reel vs original DJI/source frame comparison remains `NOT_TESTED` here. Do not infer published quality from configured 4K/CRF. Never modify production renderer as part of Studio-only work |
| Advanced normative Ground Truth: AnnotationSet/Assignment independent streams, adjudication, cross-file PhysicalActionEntity/ActionOccurrence, person merge/split revision lineage, deterministic matching, multi-label agreement, reproducible freeze | **`NOT_VERIFIED_IMPLEMENTED`**: explicit contracts appear in the normative addendum; a repository code search at this audit found some concepts only in docs. They are *not* waived by V2 UI delivery | Trace each addendum requirement to exact database/API/UI/qualification evidence, implement missing required pieces safely, or report `NOT_IMPLEMENTED` clearly; do not label the entire spec complete |
| Multi-sport expansion: suggested sport (with operator confirmation), `source_sports`, sport-stratified datasets and sport-specific metrics | Prior §20.1 explicitly lists these as not implemented; the per-segment sport override exists | Reconcile actual latest code. Classify whether mandatory for `CATALOG_GO` or for `FULL_SPEC_GO` without silently changing requirements |
| Current user/operator documentation | `STALE`: `docs/annotation-studio/OPERATOR-GUIDE.md` says no cloud connection and describes outdated backup/test behavior; `docs/annotation-studio/STATUS-PHASE-B.md` is a historical snapshot | Update the operator guide to describe optional R2 read-only cloud mode, encrypted logical backup vs unencrypted physical/assets, Windows startup, version-safe assignment, actual QA, and independent recovery; preserve old Phase B logs as historical, not current qualification |

### 22.2 P0/P1 corrective work discovered during audit

1. **P0 — box truthfulness.** Change the API/content validator and the UI so `verified_correct` is impossible without an actual validated box **at the exact source frame**, tied to the proper segment, performer and box/track version. Never accept an unrelated segment keyframe as proof. Identity crossing, uncertain visibility, occlusion, edited boxes and stale verification must fail closed, with explicit user correction path. Tests must try to bypass the UI.
2. **P0 — backup confidentiality and recoverability.** Logical JSON in `.enc` is encrypted, but direct `VACUUM INTO` SQLite snapshots and local archive copies are not. Ensure every sensitive artifact on removable/offsite media is protected by verified encryption (or independently verified full-device encryption with explicit documentation and permission). Do not silently upload raw private footage to new destinations; never place encryption keys in GitHub or in public reports. Demonstrate full disaster recovery from the independent physical target. Establish recurring schedule and observable stale/failure notification.
3. **P0/P1 — honest approval semantics.** Do not equate saved, user-marked verified sample, source ownership, usable, GT inclusion, review completion, approval, or dataset freeze. Enforce required identity/box/frame/coverage evidence before claiming a **verified** annotation; allow explicit incomplete/review states when ground truth cannot be determined.
4. **P1 — new label defaults.** New `usability` begins `uncertain`, and GT `decision` remains `uncertain`. Distinct event performer/visible person/catalog owner remain unchanged. Migrate only if a historic value is provably an unreviewed default; otherwise preserve existing decisions.
5. **P1 — operator journey.** Improve quick catalog owner picker and per-surfer video library, pre-segment ownership, video/segment/track states, box drag corrections, reviewed interval visualization and original-quality inspection. Visually compare at both viewport sizes and do a real 4K mouse/keyboard test on an isolated copy.
6. **P1 — R2 catalog and asset lineage.** Prove cloud source identity and exact source-to-proxy/frame transform with real variable-fps/rotation/occlusion edge cases or report explicit limitations; separate cloud catalog readiness from any `processed/` to `raw/` recovery authorization.
7. **P1/P2 — remaining original norms.** Complete requirements traceability, frozen version manifests, independent annotation streams, review/adjudication, lineage/identity changes, actual pipeline evaluation, future upload resilience, multi-sport behavior, and exports without introducing unsafe scope creep. Requirements not available for this operator's immediate one-person cataloging can be `FULL_SPEC_GO` blockers while a strictly defined pilot may still be permitted.

### 22.3 Two independent acceptance decisions

**`CATALOG_GO` — permission to begin human labeling of real sources on the operator workstation.** All items below are mandatory and require direct evidence:
- Startup and stable authenticated local server; R2 configured with demonstrable GET/HEAD-only permissions and no RAW mutation; source manifest reconciled; source read failures and 23 historical `processed/` objects distinctly flagged.
- At least one *real source* from each relevant edge-case class (single surfer, multiple surfers/crossing, occlusion, 4K quality inspection, weird fps/rotation where present) goes through Library/Cloud -> owner assignment without event -> Surfer Workspace -> event + performer -> usability/reasons/uncertain -> frame-exact BOX QA -> draft save -> restart/reopen -> review/approval only where supported. Perform on a **disposable isolated GT copy**, not existing approved labels.
- A deliberately wrong-box/wrong-surfer case and malformed direct API submission are rejected or marked Needs Correction; no phantom verification, stale geometry approval, partial temporal approval or implicit positive usability/GT inclusion.
- Simulated concurrent single/bulk/cloud assignment produces 400/409 as appropriate, with atomic rollback, preserved history and UI recovery.
- Fresh independently verified confidential backup of real **Ground Truth state**, separate physical-media evidence, documented key recovery, clean isolated restore, and a known scheduler/monitoring state. No unencrypted sensitive database/video artifacts on removable storage without authorized device-level protection.
- Clean executable unit/integration/PG/security/Playwright results plus source/box/owner invariant checks on **final SHA**, with accessible 1440×900 and 1920×1080 UI. No mandatory CI job missing/cancelled. Actual real-footage smoke logs and private screenshots stored securely locally, not committed.
- No destructive or irreversible operation on R2 or approved local data; operator explicitly reviews the last `GO/NO-GO` report before converting the first real label from draft to approved.

**`FULL_SPEC_GO` — normative full specification proven** means all applicable requirements from §§1–22 and the design/guideline/addendum corpus have a linked pass proof, including independent annotation, lineage, evaluation and editing metrics, or a documented operator-approved scope amendment. A real-video demonstration and 104 synthetic/unit tests alone cannot satisfy this gate.

A `CATALOG_GO` is **not** a statement that tracking AI is accurate, that an uninspected frame is Ground Truth, or that final published reels preserve 4K. When important evidence is missing, return `NO-GO` or a precise operator-facing `BLOCKED` and continue safe implementation/testing on a separate branch.

### 22.4 Independent evidence deliverables / operating policy

A future implementing agent MUST generate the following, on a branch/PR and after every changed HEAD:
1. `docs/annotation-studio/qualification/REQUIREMENTS-MATRIX.md`: requirement ID -> normative section -> code path -> test -> SHA -> actual result (`PASS`/`FAIL`/`BLOCKED`/`NOT_TESTED`) -> reviewer -> timestamp; include every requested V2 feature, not only regressions.
2. `docs/annotation-studio/qualification/CATALOG-READINESS.md`: direct real-source/local evidence, verified 4K frame transforms, ownership/BOX QA, backup/restore provenance, screenshots redacted/private, operator workflow timing and explicit `CATALOG_GO` or `NO-GO`.
3. `docs/annotation-studio/qualification/FULL-SPEC-READINESS.md`: remaining normative implementation and evaluated scientific/data semantics, exact gaps, proof, distinct `FULL_SPEC_GO` or `NO-GO`.
4. `docs/annotation-studio/qualification/CI-AND-SECURITY.md`: full final SHA, real commands/exit codes, CI URLs, checks, threat boundaries and open security findings. A green unrelated web host check is not substitute for Studio/PG/Playwright.
5. Run a genuine operator-style acceptance with read-only footage and isolated GT, measure actual UI behavior, and document any human verification the agent cannot honestly simulate. Keep credentials, tokens, names and private frames out of public repository.

**Authority:** this section documents current evidence and remediation scope. It does *not* authorize R2 changes, public publication of source/GT samples, writes to existing approved labels, production deployment, cloud-cost changes, destructive cleanup, or merge of implementation PRs without explicit operator approval. Documentation-only status updates may be prepared in a separate reviewable PR.

### 22.5 Update — qualification branch, 2026-11-02 (behaviour changes; requirements unchanged)

The following changes the system's **behaviour** to meet §§21–22 as written. No requirement was relaxed. Evidence and per-requirement status live in [`docs/annotation-studio/qualification/`](../annotation-studio/qualification/REQUIREMENTS-MATRIX.md).

- **BOX evidence contract (§21.2, §22.2-1):** `box_verifications` is an append-only per-frame decision log, and only the latest entry per (segment, frame) is in force. A positive decision carries the `bbox` it attests and the `athlete_id`. It is accepted only if a keyframe exists at that exact frame with identical geometry, the segment's current performer matches, and the box is visible. Editing geometry or changing the performer requires an explicit `unreviewed` entry with an `invalidation` reason. Legacy unbound entries are neutralized on read, and approved revisions are untouched. Track QA is derived on the server (`GET /api/sources/:id/states`). It reports required checkpoints (start/middle/end, movement, large jumps, visibility changes, crossings), a configurable maximum unchecked gap (`track_qa_policy`), the checked range and the event-span share. `verified_in_checked_range` requires at least two positive frames and every checkpoint resolved.
- **Approval (§22.2-3):** a box whose latest decision is `wrong_performer` blocks approval and cannot be acknowledged. Uncertain decision, undecided usability, include without a performer, and partial/unusable without a reason can be approved only with `acknowledge_unresolved`. The scope, the acknowledged items and the per-segment track QA are recorded with the approval in the audit log. Interval/segment scope is a recorded note; the immutable revision always contains the whole document, as the UI states.
- **Defaults (§22.2-4):** new events start `usability=uncertain` and `decision=uncertain`.
- **Ownership (§21.1):** replacing or removing an existing owner requires `confirm_reassign` (bulk: `confirm_overwrite`), otherwise `409 REASSIGN_CONFIRMATION_REQUIRED`. Stale versions are still reported first as `VERSION_CONFLICT`. Visible surfers can be recorded without an event (`POST /api/sources/:id/appearances`).
- **Backup (§22.2-2):** format `gt-offsite/v2` encrypts every artifact (logical export, SQLite snapshot, footage) with AES-256-GCM and scrypt-derived per-file keys, and blinds object names. Plaintext output requires an explicit full-device-encryption attestation. A different volume on the same physical disk is refused where the disk can be resolved, and reported as `volume_only` otherwise. The library alerts on a failed latest run as well as a missing or stale one. `scripts/install-backup-schedule.ps1` registers a daily Windows run with verification.
- **Restored after V2 regressions:** the per-event sport override and Settings editing (§18), and the evaluation report (per-source errors, sport-separated table).
- **Real-footage qualification:** `scripts/qualify-real-footage.mjs` is operator-run, read-only on R2, works on an isolated home and writes private evidence outside the repository.

**Gate status at this update:** `CATALOG_GO` = **NO-GO (BLOCKED on operator-environment evidence; no open code P0)**; `FULL_SPEC_GO` = **NO-GO**. See [CATALOG-READINESS](../annotation-studio/qualification/CATALOG-READINESS.md) and [FULL-SPEC-READINESS](../annotation-studio/qualification/FULL-SPEC-READINESS.md).

### 22.6 Update — operator qualification run, 2026-11-03 (behaviour changes; requirements unchanged)

- **Key moments stay inside their event.** A key moment (takeoff, peak, landing) can only be set while the playhead is inside the selected event, and clicking it again clears it. Moving or trimming an event removes key moments and boxes that fall outside it, and says so. A draft that already holds such a value is repaired before its next save, with a visible note. Found in real use: one out-of-range key moment made the server refuse every save of the draft.
- **A refused save is never silent.** It shows a persistent banner with the server's reason. The changes stay in the local queue, and the operator chooses "retry" or "load server version". The server's range errors name the frame and the event range.
- **Cloud catalog filter (optional).** `STUDIO_CLOUD_INCLUDE=<text>` lists and counts only objects whose key or name contains the text (e.g. `DJI`). With the filter on, known synthetic test uploads are also left out at sync. Without it, the bucket is catalogued exactly as stored.
- **Backup on a single-disk machine (operator override).** `--allow-same-disk` (`-AllowSameDisk` in the scheduled task) allows a destination on the same physical disk. The run is recorded as `same_*_operator_override`, the Studio shows a warning, and such a backup does not satisfy the CATALOG_GO separate-disk condition.

- **Quick catalog (`#/catalog`, operator request).** A queue with progress, plus three questions per video: owner, sport, and whether the video has events. Each event gets a checklist of every catalog field: type, performer, usability, decision, reason codes when needed, key moments (optional) and BOX. The BOX field is optional when no box is drawn, and must be track-checked once one is. A video with events also needs full reviewed coverage. A chip opens the workbench at that event and tab. Writes go through the existing stores: owner (OCC), sport, and the draft (OCC). The video-level answer is stored in the draft as `catalog_triage`:
  - `no_events` requires `watched_all` and no events, and records full coverage; otherwise the server refuses with `CATALOG_HAS_EVENTS`.
  - `unsure` raises the review request.
  - API: `GET /api/catalog/queue`, `GET /api/catalog/sources/:id`, `POST /api/catalog/sources/:id/triage`.
- **BOX track strip.** The box tab shows zoomed thumbnails of the box along the event (required checkpoints, every drawn box and 12 evenly spaced frames), each decided with one click (✓ ✕ ◌ ?). ✓ on an estimated frame materializes an exact-frame box bound to the decision, so a decision still applies only to the frame it was made on.
- **One cataloguing process (operator request).** The catalog is the only cataloguing entry and the default screen. The marking workbench is its event/BOX step: it is opened from the catalog and highlighted under it, and always offers "back to catalog". Library and cloud remain as source-management tools reached from the catalog header, not as parallel catalogue paths. No field was removed.
- **The catalog shows every catalogued value.**
  - Video level: owner and owner certainty (`needs_review`), primary and additional sports, who else appears (with uncertainty), the events answer, coverage, review request, file identity and approval state.
  - Event level (one card per event): range, type and event sport, performer or primary status, usability, reason codes, decision, the three key moments, the event type's required attributes, BOX (count and checked/total), the physical-action link and notes.
  - Each value opens the workbench at that event and tab.
- **Fixed address.** The login cookie is now persistent (1 year, HttpOnly, SameSite=Strict, server bound to 127.0.0.1), so `http://127.0.0.1:4173/#/catalog` keeps working after a browser restart.
  - The launcher stops an older Studio still listening on the port, so the updated code is what serves. It also prints the code version and creates a desktop shortcut.
  - `GET /api/version` reports the running commit, shown under the menu.
- **Repair of events beyond the video end.** An event whose range runs past the last frame (previously shown only as the generic "טווח פריימים לא תקין") is clamped before saving, with a visible note; it is never dropped.
- **Error detail reaches the operator.** The client shows the server's specific `detail` (which frame, which event) instead of only the generic message.

**Gate status at this update:** `CATALOG_GO` = **NO-GO**: the save P0 needs re-verification on the workstation, the token probe was not run, the backup is on the same disk, and the catalog flow is hard to follow (P1). `FULL_SPEC_GO` = **NO-GO**. See [CATALOG-READINESS](../annotation-studio/qualification/CATALOG-READINESS.md).

### 22.7 Update — hosted on the existing SportReel resources, 2026-11-04 (behaviour changes; requirements unchanged)

- **Database:** the existing database project `sportreel`, separate schema `ground_truth` (migrations 0001–0006 and `roles.sql`). No new database.
  - Applied outside `database/migrations`, so the production migration history is unchanged.
  - Live check: `anon`, `authenticated`, `service_role` and `authenticator` hold no privilege on the schema. A read as `service_role` is refused, `gt_studio` has no delete privilege, and RLS is on every table.
- **Hosting:** a separate web host project (`api/index.js`, `the previous web host configuration`, region `fra1`) running the same request handler in hosted mode:
  - jobs complete within the request;
  - originals are served by 1-hour pre-signed read-only R2 links;
  - no local derivatives;
  - login code sent in a POST body, Secure cookie;
  - only configured hosts accepted;
  - database TLS is `verify-full` with `STUDIO_DB_CA`, otherwise encrypted.
- **Migration:** the local catalog moves once with `scripts/migrate-to-cloud.mjs`, into an empty database only, verified table by table.
- **Secrets:** the database password, login code and R2 key are entered by the operator in database and the web host; they never pass through the repository or chat. Setup steps: `docs/annotation-studio/HOSTED-SETUP.md`.
