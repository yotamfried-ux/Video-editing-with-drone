// Hand-maintained mirror of web-api/src/types/operator-contracts.ts.
// There is no shared package/workspace linking this app and web-api, so these
// types cannot be imported directly — when a route's response shape changes
// in web-api/src/types/operator-contracts.ts, update the matching type here.

export type OperatorErrorResponse = {
  error: string;
};

export type PipelineStatus = {
  stage: string;
  progress: number;
  meta: Record<string, unknown> | null;
  updated_at: string | null;
};

export type PipelineStatusResponse = {
  status: PipelineStatus | null;
  latest_run?: PipelineRun | null;
  global_live_stale?: boolean;
  global_live_stale_reason?: string | null;
};

export type PipelineRunSource = 'manual' | 'upload' | 'reset' | 'reprocess' | 'drive_watcher' | string;
export type PipelineRunStatus = 'queued' | 'running' | 'succeeded' | 'failed' | 'no_input' | 'no_reviewable_drafts' | 'dispatch_failed' | string;

export type PipelineRun = {
  id: string;
  source: PipelineRunSource;
  status: PipelineRunStatus;
  stage: string | null;
  progress: number | null;
  github_run_url: string | null;
  input_files?: unknown;
  output_drafts?: unknown;
  error: string | null;
  meta?: Record<string, unknown> | null;
  queued_at: string;
  started_at: string | null;
  finished_at: string | null;
  updated_at: string | null;
};

export type PipelineRunsResponse = {
  runs: PipelineRun[];
};

export type PipelineDispatchResponse = {
  ok: true;
  pipeline_run_id: string;
  batch_id?: string | null;
  github_actions_url?: string | null;
};

export type PipelineResetResponse = PipelineDispatchResponse & {
  full_clean: boolean;
};

export type OperatorUploadInitResponse = {
  uploadUrl: string;
  filename: string;
  batch_id?: string | null;
  client_upload_id?: string;
  upload_status?: string;
};

// POST /api/operator/upload/verify
export type UploadVerifyResponse = {
  ok: boolean;
  exists: boolean;
  storage_backend?: 'r2' | 'drive';
  size?: number | null;
  storage_key?: string;
  r2_status?: number;
};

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
};

export type ReprocessListResponse = {
  requests: ReprocessRow[];
};

export type ReprocessSubmitResponse = {
  ok: true;
  request_id: string;
  pipeline_run_id: string;
  github_actions_url?: string | null;
};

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
  review_required?: boolean;
  approval_blocked?: boolean;
  approval_blocked_reasons?: string[];
  approval_policy_version?: string;
  operator_questions?: ('same_athlete' | 'footage')[];
  authoritative_publishability?: DraftPublishabilityAuthority | null;
  reedit_task?: ReprocessRow | null;
};

export type DraftsResponse = {
  drafts: DraftRow[];
};

export type ApproveDraftResponse = {
  ok?: true;
  drive_move_completed?: boolean;
  storage_move_completed?: boolean;
  delivery_started: boolean;
  delivery_run_id: string;
  github_actions_url?: string | null;
};

export type DeliveryRunStatus = 'queued' | 'running' | 'discover_published' | 'succeeded' | 'failed' | 'dispatch_failed' | string;

export type DeliveryRun = {
  id: string;
  approved_file_id?: string | null;
  approved_file_name: string | null;
  source_video: string | null;
  status: DeliveryRunStatus;
  stage: string;
  github_run_url?: string | null;
  discover_reel_id: string | null;
  error: string | null;
  meta?: Record<string, unknown> | null;
  approved_at: string;
  started_at?: string | null;
  finished_at?: string | null;
  updated_at: string | null;
};

export type DeliveryStatusResponse = {
  runs: DeliveryRun[];
};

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

export type SupportReplyResponse = {
  ok: true;
};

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

// Vocabulary mirrors pipeline/candidate_ledger.py's OPERATOR_FEEDBACK_EVENTS /
// VALUE_LABELS (that module is the source of truth) via
// web-api/src/types/operator-contracts.ts.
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

export type DraftFeedbackRequest = {
  draft_name: string;
  feedback_event: OperatorFeedbackEvent;
  value_labels?: string[];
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

export type OperatorAnalyticsSummary = {
  todayRevenue: number;
  weekRevenue: number;
  monthRevenue: number;
  totalReels: number;
  soldReels: number;
  expiredReels: number;
  funnelViewed: number;
  funnelCheckout: number;
  funnelPaid: number;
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

export type StorageCleanPreviewResponse = {
  inventory: StorageCleanInventory;
  active_state: StorageCleanActiveState;
  latest_run: StorageCleanRun | null;
};

export type StorageCleanRequest = { confirmation?: string; run_id?: string };
export type StorageCleanResponse = StorageCleanRun;
