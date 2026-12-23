/**
 * Typed response shapes for operator API routes (GAP-009).
 *
 * There is no shared package/workspace linking web-api and mobile, so this
 * file cannot be imported directly by mobile — it is the web-api-side source
 * of truth. `mobile/src/features/operator/types/contracts.ts` hand-maintains
 * the mobile-side equivalent independently; when a route's response shape
 * changes here, update that file too. Typing each route's `NextResponse.json`
 * calls against these types means web-api's own `tsc --noEmit` catches
 * response-shape drift within web-api itself, even though it cannot catch
 * drift against mobile's copy automatically.
 */

export type OperatorErrorResponse = {
  error: string;
  [key: string]: unknown;
};

// GET /api/operator/pipeline/status
export type PipelineStatusRow = {
  stage: string;
  progress: number;
  meta: Record<string, unknown> | null;
  updated_at: string | null;
};

export type PipelineRunRow = {
  id: string;
  source: string;
  status: string;
  stage: string | null;
  progress: number | null;
  github_run_url: string | null;
  input_files?: unknown;
  output_drafts?: unknown;
  error: string | null;
  meta: Record<string, unknown> | null;
  queued_at: string;
  started_at: string | null;
  finished_at: string | null;
  updated_at: string | null;
};

export type PipelineStatusResponse = {
  status: PipelineStatusRow | null;
  latest_run: PipelineRunRow | null;
  global_live_stale: boolean;
  global_live_stale_reason: string | null;
};

// GET /api/operator/pipeline/runs
export type PipelineRunsResponse = {
  runs: PipelineRunRow[];
};

// POST /api/operator/pipeline/start (and legacy alias /api/operator/pipeline/run)
export type PipelineDispatchResponse = {
  ok: true;
  pipeline_run_id: string;
  batch_id: string | null;
  github_actions_url: string | null;
};

// POST /api/operator/pipeline/reset
export type PipelineResetResponse = {
  ok: true;
  pipeline_run_id: string;
  batch_id: string | null;
  full_clean: boolean;
  github_actions_url: string | null;
};

// POST /api/operator/upload
export type UploadFileResult = {
  uploadUrl: string;
  filename: string;
  source_filename: string;
  mimeType: string;
  batch_id: string;
  storage_backend: 'r2' | 'drive';
  storage_key?: string;
  upload_id?: string;
  client_upload_id?: string;
  upload_status?: string;
};

export type UploadInitResponse = UploadFileResult & {
  uploads: UploadFileResult[];
};

// POST /api/operator/upload/verify
export type UploadVerifyResponse =
  | { ok: true; exists: true; storage_backend: 'drive' }
  | {
      ok: boolean;
      exists: boolean;
      storage_backend: 'r2';
      storage_key: string;
      size: number | null;
      r2_status: number;
    };

// Shared by GET /api/operator/drafts and the reprocess routes.
export type ReprocessRow = {
  id: string;
  draft_name: string | null;
  notes: string;
  status: string;
  origin?: string | null;
  qa_defects?: unknown;
  approval_blocked_reasons?: string[] | null;
  attempt_count?: number | null;
  max_attempts?: number | null;
  last_pipeline_run_id?: string | null;
  created_at: string;
  processed_at?: string | null;
  repair_attempt_id?: string | null;
  repair_output_sha256?: string | null;
  repair_verdict?: unknown;
};

// GET /api/operator/drafts
export type DraftPublishabilityAuthority = {
  storage_object_id: string;
  draft_name: string;
  pipeline_run_id: string | null;
  athlete_key: string | null;
  part_index: number;
  publishable: boolean;
  qa_evidence_recorded: boolean;
  qa_verdict: string | null;
  qa_passed: boolean;
  technical_issues: string[];
  approval_blocked_reasons: string[];
  media_specs_revision: string | null;
  manifest_revision: string;
  updated_at: string;
};

export type DraftRow = {
  id: string;
  name: string;
  created_at: string;
  size: number | null;
  watch_url: string | null;
  storage_backend: 'r2' | 'drive';
  storage_key?: string;
  review_required: boolean;
  approval_blocked: boolean;
  approval_blocked_reasons: string[];
  approval_policy_version: string;
  /** Final QA passed; only a person can say that all clips show one athlete. Approvable with that answer. */
  operator_questions: ('same_athlete' | 'footage')[];
  authoritative_publishability: DraftPublishabilityAuthority | null;
  reedit_task: ReprocessRow | null;
};

export type DraftsResponse = {
  drafts: DraftRow[];
};

// POST /api/operator/drafts/approve
export type ApproveDraftResponse = {
  ok: true;
  storage_move_completed: true;
  delivery_started: true;
  delivery_run_id: string;
  github_actions_url: string | null;
  storage_backend: string;
};

// GET /api/operator/reprocess
export type ReprocessListResponse = {
  requests: ReprocessRow[];
  page?: { limit: number; offset: number; total: number | null };
  summary?: { total: number; by_status: Record<string, number>; qa_blocked_never_attempted: number };
};

// POST /api/operator/reprocess
export type ReprocessSubmitResponse = {
  ok: true;
  request_id: string;
  pipeline_run_id: string;
  github_actions_url: string | null;
};

// GET /api/operator/delivery-status
export type DeliveryRunRow = {
  id: string;
  approved_file_id: string | null;
  approved_file_name: string | null;
  source_video: string | null;
  status: string;
  stage: string;
  github_run_url: string | null;
  discover_reel_id: string | null;
  error: string | null;
  meta: Record<string, unknown> | null;
  approved_at: string;
  started_at: string | null;
  finished_at: string | null;
  updated_at: string | null;
};

export type DeliveryStatusResponse = {
  runs: DeliveryRunRow[];
};

// GET /api/operator/discover-diagnostics
export type DiscoverDiagnosticReel = {
  id: string;
  token: string | null;
  sport: string | null;
  recording_date: string | null;
  stream_uid: string | null;
  status: string | null;
  expires_at: string | null;
  created_at: string | null;
  source_video?: string | null;
  storage_path?: string | null;
};

export type DiscoverDiagnosticSession = {
  recording_date: string | null;
  sport: string;
  reels: DiscoverDiagnosticReel[];
};

export type DiscoverDiagnosticsResponse = {
  ok: true;
  eligibleStatuses: string[];
  activeStatuses: string[];
  reelCount: number;
  activeReelCount: number;
  missingExpiryCount: number;
  expiredActiveCount: number;
  sessions: DiscoverDiagnosticSession[];
  reels: DiscoverDiagnosticReel[];
};

// GET /api/operator/reels
export type OperatorReelRow = {
  id: string;
  token: string | null;
  sport: string | null;
  athlete_desc: string | null;
  status: string;
  expires_at: string;
  recording_date: string | null;
};

export type OperatorReelsResponse = {
  reels: OperatorReelRow[];
};

// POST /api/operator/drafts/feedback
//
// Vocabulary mirrors pipeline/candidate_ledger.py's OPERATOR_FEEDBACK_EVENTS /
// VALUE_LABELS — that module is the source of truth. Keep this list in sync
// with it by hand (no shared package links web-api and the Python pipeline).
export const OPERATOR_FEEDBACK_EVENTS = [
  'APPROVE',
  'REJECT',
  'SEND_TO_REEDIT',
  'MISSING_GOOD_MOMENT',
  'WRONG_ATHLETE',
  'DUPLICATE_ATHLETE',
  'MULTI_PERSON_CLIP',
  'CUT_TOO_EARLY',
  'BAD_CROP',
  'BORING',
  'FALSE_NEGATIVE',
] as const;
export type OperatorFeedbackEvent = (typeof OPERATOR_FEEDBACK_EVENTS)[number];

export const VALUE_LABELS = [
  'FULL_RIDE',
  'SOCIAL_MOMENT',
  'HIGH_FIVE',
  'BIG_TURN',
  'FALL',
  'GOOD_STYLE',
  'CLEAR_ATHLETE',
  'BAD_CROP',
  'WRONG_ATHLETE',
  'DUPLICATE_ATHLETE',
  'DUPLICATE_MOMENT',
  'CUT_TOO_EARLY',
  'BORING',
  'FALSE_NEGATIVE',
] as const;
export type ValueLabel = (typeof VALUE_LABELS)[number];

export type DraftFeedbackRequest = {
  draft_name: string;
  feedback_event: OperatorFeedbackEvent;
  value_labels?: ValueLabel[];
  note?: string;
};

export type DraftFeedbackRow = {
  id: string;
  draft_name: string;
  feedback_event: string;
  value_labels: string[];
  note: string;
  created_at: string;
};

export type DraftFeedbackResponse = {
  ok: true;
  feedback: DraftFeedbackRow;
};

// GET /api/operator/support
export type OperatorSupportTicket = {
  id: string;
  message: string;
  status: string;
  operator_reply: string | null;
  created_at: string;
};

export type OperatorSuggestion = {
  id: string;
  message: string;
  created_at: string;
};

export type OperatorSupportResponse = {
  tickets: OperatorSupportTicket[];
  suggestions: OperatorSuggestion[];
};

// /api/operator/storage/clean
export type StorageCleanInventory = {
  r2_video_objects: number;
  r2_video_bytes: number;
  r2_video_by_prefix: Record<string, number>;
  r2_non_video_objects: number;
  r2_unscoped_video_objects: number;
  r2_incomplete_multipart: number;
  stored_reels_videos: number;
  paid_videos_kept: number;
  stored_reels_non_video: number;
  protected_bucket_counts: Record<string, number>;
  total_removable: number;
};

export type StorageCleanActiveState = {
  source_uploads_active: number;
  upload_batches_active: number;
  reprocess_requests_active: number;
  reels_active: number;
  live_pipeline_runs: number;
  live_running_batches: number;
  paid_reels: number;
};

export type StorageCleanStatus = 'running' | 'succeeded' | 'failed' | 'abandoned';

export type StorageCleanRun = {
  run_id: string;
  status: StorageCleanStatus;
  phase: string;
  progress: { initial_total: number; deleted: number; remaining: number };
  totals: { r2_deleted: number; multipart_aborted: number; reels_removed: number };
  before: StorageCleanInventory | null;
  after: StorageCleanInventory | null;
  active_state_before: StorageCleanActiveState | null;
  active_state_after: StorageCleanActiveState | null;
  neutralized: Record<string, number> | null;
  failures: string[];
  error: string | null;
  message: string;
};

// GET /api/operator/storage/clean
export type StorageCleanPreviewResponse = {
  inventory: StorageCleanInventory;
  active_state: StorageCleanActiveState;
  latest_run: StorageCleanRun | null;
};

// POST /api/operator/storage/clean
export type StorageCleanRequest = {
  confirmation?: string;
  run_id?: string;
};
export type StorageCleanResponse = StorageCleanRun;
