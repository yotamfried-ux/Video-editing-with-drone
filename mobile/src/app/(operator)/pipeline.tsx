import React, { useCallback, useEffect, useState } from 'react';
import AsyncStorage from '@react-native-async-storage/async-storage';
import { View, StyleSheet, ScrollView, AppState, useWindowDimensions } from 'react-native';
import { showAlert } from '@/shared/lib/alert';
import {
  getRegisteredBrowserFile,
  registerBrowserSourceFile,
} from '@/features/operator/lib/browserSourceReader';
import { useRouter } from 'expo-router';
import { SafeArea } from '@/shared/components/SafeArea';
import { Text } from '@/shared/components/Text';
import { Card } from '@/shared/components/Card';
import { Button } from '@/shared/components/Button';
import { Spacer } from '@/shared/components/Spacer';
import { OperatorNav } from '@/features/operator/components/OperatorNav';
import { PipelineBar } from '@/features/operator/components/PipelineBar';
import { PipelineRunsCard } from '@/features/operator/components/PipelineRunsCard';
import { DeliveryStatusCard } from '@/features/operator/components/DeliveryStatusCard';
import { CleanVideoStorageCard } from '@/features/operator/components/CleanVideoStorageCard';
import { usePipelineStatus } from '@/features/operator/hooks/usePipelineStatus';
import { operatorFetch } from '@/features/operator/lib/operatorApi';
import { uploadLargeFile } from '@/features/operator/lib/multipartUploadClient';
import { waitForConnection } from '@/features/operator/lib/partTransfer';
import { hasIncompleteUploads, isConnectionError, isRetryableUploadError, runQueue, withRetry } from '@/features/operator/lib/uploadQueue';
import { loadUploadSelection, markSelectionVerified, saveUploadSelection, selectionToContinue, type UploadSelection } from '@/features/operator/lib/uploadSelection';
import { countSentBytes, isUploading, useUploads, type UploadFileState, type UploadItemStatus } from '@/features/operator/lib/uploadStore';
import { reserveUploadBatch, uploadedBatchToRun } from '@/features/operator/lib/uploadBatch';
import type {
  OperatorUploadInitResponse,
  PipelineDispatchResponse,
  PipelineResetResponse,
  PipelineRun,
  ReprocessListResponse,
  ReprocessRow,
  UploadVerifyResponse,
} from '@/features/operator/types/contracts';
import { Colors, Spacing, WIDE_BREAKPOINT } from '@/shared/constants/theme';

const STAGES = ['idle', 'downloading', 'analyzing', 'editing', 'qa', 'uploading', 'done'];
const UPLOAD_CONCURRENCY_LIMIT = 3;
const LARGE_UPLOAD_CONCURRENCY_LIMIT = 2; // the parts of both share the connections (partTransfer.ts)
const MAX_UPLOAD_ATTEMPTS = 3;
const UPLOAD_RETRY_BACKOFF_MS = [2000, 5000];
// A video in parts continues where it stopped, so a lost connection is worth waiting for: about ten minutes in all.
const LARGE_UPLOAD_ATTEMPTS = 15;
const LARGE_UPLOAD_BACKOFF_MS = [3000, 10_000, 30_000, 45_000];
const VIDEO_FILE_EXTENSIONS = new Set([
  '.mp4',
  '.mov',
  '.m4v',
  '.avi',
  '.mkv',
  '.webm',
  '.mts',
  '.m2ts',
  '.mpg',
  '.mpeg',
]);

type UploadSession = OperatorUploadInitResponse & {
  mimeType?: string | null;
  storage_key?: string;
  storage_backend?: string;
  client_upload_id?: string;
  upload_status?: string;
};

type UploadInit = UploadSession & {
  uploads?: UploadSession[];
};

const GALLERY_UPLOAD_QUEUE_KEY = 'sportreel:gallery-upload-queue:v1';
const RESTARTED_UPLOAD_ERROR = 'The page was closed during the upload. Select the same video again to continue.';
let galleryUploadPersistenceChain: Promise<void> = Promise.resolve();

function isRestorableGalleryUpload(value: unknown): value is UploadFileState {
  if (!value || typeof value !== 'object') return false;
  const item = value as Partial<UploadFileState>;
  return typeof item.id === 'string'
    && item.id.length > 0
    && typeof item.uri === 'string'
    && item.uri.length > 0
    && typeof item.filename === 'string'
    && item.filename.length > 0
    && typeof item.mimeType === 'string'
    && item.mimeType.length > 0
    && typeof item.clientUploadId === 'string'
    && item.clientUploadId.length > 0
    && item.uploadMode === 'single_put'
    && ['queued', 'initializing', 'uploading', 'failed'].includes(item.status ?? '');
}

function durableGallerySnapshot(items: UploadFileState[]): UploadFileState[] {
  return items
    .filter((item) => (
      item.uploadMode === 'single_put'
      && item.status !== 'verified'
      && typeof item.clientUploadId === 'string'
      && item.clientUploadId.length > 0
    ))
    .map((item) => ({ ...item }));
}

function persistGalleryUploadQueue(items: UploadFileState[]): Promise<void> {
  const snapshot = durableGallerySnapshot(items);
  const write = galleryUploadPersistenceChain
    .catch(() => undefined)
    .then(async () => {
      if (snapshot.length) {
        await AsyncStorage.setItem(GALLERY_UPLOAD_QUEUE_KEY, JSON.stringify(snapshot));
      } else {
        await AsyncStorage.removeItem(GALLERY_UPLOAD_QUEUE_KEY);
      }
    });
  galleryUploadPersistenceChain = write.catch(() => undefined);
  return write;
}

async function restoreGalleryUploadQueue(): Promise<UploadFileState[]> {
  const raw = await AsyncStorage.getItem(GALLERY_UPLOAD_QUEUE_KEY);
  if (!raw) return [];

  try {
    const parsed = JSON.parse(raw) as unknown;
    if (!Array.isArray(parsed)) {
      await AsyncStorage.removeItem(GALLERY_UPLOAD_QUEUE_KEY);
      return [];
    }
    return parsed
      .filter(isRestorableGalleryUpload)
      .map((item) => ({
        ...item,
        status: 'failed' as const,
        progress: 0,
        error: RESTARTED_UPLOAD_ERROR,
      }));
  } catch {
    await AsyncStorage.removeItem(GALLERY_UPLOAD_QUEUE_KEY);
    return [];
  }
}

const STATUS_LABEL: Record<string, string> = {
  pending: 'Waiting for next run',
  queued: 'Re-editing now',
  done: 'Done',
  source_not_found: 'Source not found',
};

const RUN_STATUS_LABEL: Record<string, string> = {
  queued: 'Queued',
  running: 'Running',
  succeeded: 'Succeeded',
  failed: 'Failed',
  no_input: 'No input',
  no_reviewable_drafts: 'No reviewable drafts',
  dispatch_failed: 'Dispatch failed',
};

const UPLOAD_STATUS_LABEL: Record<UploadItemStatus, string> = {
  queued: 'Queued',
  initializing: 'Preparing',
  uploading: 'Uploading',
  verified: 'Verified',
  failed: 'Failed',
};

function terminalStageForRun(run: PipelineRun | null): string {
  if (!run) return 'idle';
  if (run.status === 'succeeded') return 'done';
  if (run.status === 'failed' || run.status === 'dispatch_failed') return 'failed';
  if (run.status === 'no_input') return 'no_input';
  if (run.status === 'no_reviewable_drafts') return 'no_reviewable_drafts';
  return run.stage ?? 'idle';
}

function displayProgressForRun(run: PipelineRun | null): number {
  if (!run) return 0;
  if (run.status === 'succeeded') return 1;
  if (run.progress != null) return run.progress;
  if (['succeeded', 'failed', 'dispatch_failed', 'no_input', 'no_reviewable_drafts'].includes(run.status)) return 1;
  return 0;
}

function latestRunLabel(run: PipelineRun): string {
  return `${RUN_STATUS_LABEL[run.status] ?? run.status} · ${run.id.slice(0, 8)}`;
}

const MULTIPART_BROWSER_THRESHOLD_BYTES = 32 * 1024 * 1024;

function pickBrowserVideoFiles(): Promise<File[]> {
  return new Promise((resolve) => {
    if (typeof document === 'undefined') {
      resolve([]);
      return;
    }
    const input = document.createElement('input');
    input.type = 'file';
    input.multiple = true;
    input.accept = 'video/*,.mp4,.mov,.mkv,.m4v';
    input.style.display = 'none';
    document.body.appendChild(input);
    const cleanup = () => {
      try {
        document.body.removeChild(input);
      } catch {}
    };
    input.onchange = () => {
      const picked = input.files ? Array.from(input.files) : [];
      cleanup();
      resolve(picked);
    };
    input.oncancel = () => {
      cleanup();
      resolve([]);
    };
    input.click();
  });
}

function browserPutWithProgress(
  uploadUrl: string,
  file: File,
  mimeType: string,
  onProgress: (pct: number) => void
): Promise<number> {
  return new Promise((resolve, reject) => {
    const xhr = new XMLHttpRequest();
    xhr.open('PUT', uploadUrl, true);
    xhr.setRequestHeader('Content-Type', mimeType);
    xhr.upload.onprogress = (ev) => {
      if (ev.lengthComputable && ev.total > 0) {
        onProgress(Math.round((ev.loaded / ev.total) * 100));
      }
    };
    xhr.onload = () => resolve(xhr.status);
    xhr.onerror = () => reject(new Error('Network error during browser video upload'));
    xhr.onabort = () => reject(new Error('Browser video upload aborted'));
    xhr.send(file);
  });
}

function filenameFromDocumentUri(uri: string, index: number): string {
  try {
    const decoded = decodeURIComponent(uri.split('?')[0]);
    const candidate = decoded.split('/').filter(Boolean).pop();
    if (candidate && candidate.includes('.')) return candidate;
  } catch {
    // Fall through to a deterministic fallback for an address without a usable file name.
  }
  return `external_footage_${Date.now()}_${index + 1}.mp4`;
}

function fileExtension(filename: string): string {
  const dotIndex = filename.lastIndexOf('.');
  return dotIndex >= 0 ? filename.slice(dotIndex).toLowerCase() : '';
}

function isSupportedVideoFilename(filename: string): boolean {
  return VIDEO_FILE_EXTENSIONS.has(fileExtension(filename));
}

function mimeTypeForFilename(filename: string): string {
  switch (fileExtension(filename)) {
    case '.mov':
      return 'video/quicktime';
    case '.m4v':
      return 'video/x-m4v';
    case '.avi':
      return 'video/x-msvideo';
    case '.mkv':
      return 'video/x-matroska';
    case '.webm':
      return 'video/webm';
    case '.mts':
    case '.m2ts':
      return 'video/mp2t';
    case '.mpg':
    case '.mpeg':
      return 'video/mpeg';
    default:
      return 'video/mp4';
  }
}

export default function PipelineScreen() {
  const router = useRouter();
  const wide = useWindowDimensions().width >= WIDE_BREAKPOINT;
  const {
    status,
    latestRun,
    globalLiveStale,
    globalLiveStaleReason,
    loading: statusLoading,
    error: statusError,
    refresh: refreshPipelineStatus,
  } = usePipelineStatus();
  const meta = (status?.meta ?? {}) as Record<string, unknown>;
  const displayStage = globalLiveStale && latestRun ? terminalStageForRun(latestRun) : status?.stage ?? 'idle';
  const displayProgress = globalLiveStale && latestRun ? displayProgressForRun(latestRun) : status?.progress ?? 0;

  const handleOperatorError = useCallback((e: unknown) => {
    const msg = e instanceof Error ? e.message : 'Unknown error';
    if (msg.includes('secret not set')) {
      showAlert('Operator secret required', msg, [
        { text: 'Cancel', style: 'cancel' },
        { text: 'Go to Settings', onPress: () => router.push('/(operator)/settings' as never) },
      ]);
    } else {
      showAlert('Failed', msg);
    }
  }, [router]);

  const [requests, setRequests] = useState<ReprocessRow[]>([]);
  const [triggering, setTriggering] = useState(false);
  const [resetting, setResetting] = useState(false);
  const { items: uploadItems, setItems: setUploadItems, batchId: activeBatchId, setBatchId: setActiveBatchId } = useUploads();
  const [stoppedSelection, setStoppedSelection] = useState<UploadSelection | null>(null);
  const [lastRunId, setLastRunId] = useState<string | null>(null);
  const [runsRefreshKey, setRunsRefreshKey] = useState(0);
  const [lastBatchId, setLastBatchId] = useState<string | null>(null);
  const [restoredServerBatch, setRestoredServerBatch] = useState<{ batch_id: string; expected_file_count: number } | null>(null);

  const restoreReadyServerBatch = useCallback(async () => {
    try {
      const result = await operatorFetch<{ batches: Array<{ batch_id: string; expected_file_count: number; actual_file_count: number; verified_file_count: number }> }>('/api/operator/upload/batch');
      const batches = result.batches ?? [];
      if (batches.length === 1) {
        // A restored ready batch is sealed: it is only a Run Pipeline target. It must never become
        // the upload target, or new picks (including CI test uploads) would reopen a production batch.
        setRestoredServerBatch({ batch_id: batches[0].batch_id, expected_file_count: batches[0].expected_file_count });
      } else {
        setRestoredServerBatch(null);
        if (batches.length === 0 && !useUploads.getState().items.length) setActiveBatchId(null);
      }
    } catch (error) {
      console.warn('SportReel durable batch restore failed', error);
    }
  }, []);

  useEffect(() => {
    void restoreReadyServerBatch();
    const subscription = AppState.addEventListener('change', (state) => {
      if (state === 'active') void restoreReadyServerBatch();
    });
    return () => subscription.remove();
  }, [restoreReadyServerBatch]);

  useEffect(() => {
    let cancelled = false;
    // Coming back to this screen during an upload: it is still running, there is nothing to restore.
    if (useUploads.getState().items.length) return;
    void loadUploadSelection().then((saved) => { if (!cancelled) setStoppedSelection(saved); });
    restoreGalleryUploadQueue()
      .then(async (restored) => {
        if (cancelled || !restored.length) return;
        setUploadItems(restored);
        const restoredBatchId = restored.map((item) => item.batch_id).find(Boolean);
        if (restoredBatchId) setActiveBatchId(restoredBatchId);
        await persistGalleryUploadQueue(restored);
      })
      .catch((error) => {
        console.warn('SportReel gallery upload queue restore failed', error);
      });
    return () => {
      cancelled = true;
    };
  }, []);

  const updateUploadItem = useCallback((id: string, patch: Partial<UploadFileState>) => {
    setUploadItems((items) => {
      const nextItems = items.map((item) => (item.id === id ? { ...item, ...patch } : item));
      void persistGalleryUploadQueue(nextItems).catch((error) => {
        console.warn('SportReel gallery upload queue persistence failed', error);
      });
      return nextItems;
    });
  }, []);

  const loadRequests = useCallback(async () => {
    try {
      const { requests: data } = await operatorFetch<ReprocessListResponse>(
        '/api/operator/reprocess'
      );
      setRequests(data ?? []);
    } catch {
      setRequests([]);
    }
  }, []);

  useEffect(() => {
    loadRequests();
    const t = setInterval(loadRequests, 15000);
    return () => clearInterval(t);
  }, [loadRequests]);

  // Shared by Run pipeline and Reset and rerun so both give the same tracked experience:
  // remember the run id, refresh status and history immediately, and confirm with the id.
  const onRunDispatched = useCallback((runId: string, title: string, detail: string) => {
    setLastRunId(runId);
    setRunsRefreshKey((key) => key + 1);
    void refreshPipelineStatus();
    showAlert(title, `Run ${runId.slice(0, 8)} ${detail} It appears under Recent pipeline runs with live stage, progress and a link to the GitHub run.`);
  }, [refreshPipelineStatus]);

  // One batch, or with null every video that waits in RAW.
  const dispatchRun = async (batchId: string | null) => {
    setTriggering(true);
    try {
      const result = await operatorFetch<{ ok: boolean; pipeline_run_id: string; github_actions_url: string | null }>(
        batchId ? '/api/operator/pipeline/start' : '/api/operator/pipeline/start-raw',
        {
          method: 'POST',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify(batchId ? { batch_id: batchId } : {}),
        },
      );
      if (batchId) {
        setLastBatchId(batchId);
        setActiveBatchId(null);
      }
      onRunDispatched(result.pipeline_run_id, 'Pipeline triggered', 'queued.');
    } catch (error) {
      handleOperatorError(error);
      // A rejected dispatch (e.g. another run is active) is also recorded server-side.
      setRunsRefreshKey((key) => key + 1);
    } finally {
      setTriggering(false);
    }
  };

  // Runs the videos that were just uploaded here. Without them it asks: RAW keeps every original that was never
  // processed, so a run on all of it can be far larger than the operator expects.
  const runPipeline = async () => {
    const uploaded = uploadedBatchToRun(uploadItems, lastBatchId);
    if (uploaded) return dispatchRun(uploaded);
    setTriggering(true);
    let latest: { batch_id: string; expected_file_count: number; updated_at: string | null } | undefined;
    try {
      const { batches } = await operatorFetch<{ batches: Array<NonNullable<typeof latest>> }>('/api/operator/upload/batch');
      latest = batches?.[0];
    } catch (error) {
      handleOperatorError(error);
      return;
    } finally {
      setTriggering(false);
    }
    const batch = latest;
    showAlert(
      'Which videos?',
      batch
        ? `The last upload has ${batch.expected_file_count} video${batch.expected_file_count === 1 ? '' : 's'}${batch.updated_at ? `, from ${new Date(batch.updated_at).toLocaleString()}` : ''}. Everything waiting also includes older videos that were never processed.`
        : 'There is no new upload to run. Everything waiting includes older videos that were never processed.',
      [
        { text: 'Cancel', style: 'cancel' },
        ...(batch ? [{ text: 'Last upload', onPress: () => void dispatchRun(batch.batch_id) }] : []),
        { text: 'Everything waiting', style: 'destructive' as const, onPress: () => void dispatchRun(null) },
      ],
    );
  };

  const confirmReset = () => {
    showAlert('Reset and rerun', 'This deletes the drafts in Review and processes every original video again, which costs money. Full clean also deletes the approved reels. Original videos are kept.', [
      { text: 'Cancel', style: 'cancel' },
      { text: 'Standard reset', onPress: () => resetAndRerun(false) },
      { text: 'Full clean', style: 'destructive', onPress: () => resetAndRerun(true) },
    ]);
  };

  const resetAndRerun = async (fullClean: boolean) => {
    setResetting(true);
    try {
      const result = await operatorFetch<PipelineResetResponse>('/api/operator/pipeline/reset-raw', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ full_clean: fullClean }),
      });
      onRunDispatched(
        result.pipeline_run_id,
        'Reset triggered',
        `queued: source recovery${fullClean ? ' (full clean)' : ''}, then the pipeline.`,
      );
    } catch (error) {
      handleOperatorError(error);
      setRunsRefreshKey((key) => key + 1);
    } finally {
      setResetting(false);
    }
  };

  const uploadAssetToSession = async (item: UploadFileState, session: UploadSession) => {
    if (session.upload_status === 'verified') {
      item.batch_id = session.batch_id;
      updateUploadItem(item.id, {
        status: 'verified',
        progress: 100,
        batch_id: session.batch_id,
        error: null,
      });
      return;
    }
    if (!session.uploadUrl) throw new Error(`Missing upload URL for ${item.filename}`);

    updateUploadItem(item.id, {
      status: 'uploading',
      progress: 0,
      batch_id: session.batch_id,
      error: null,
      filename: session.filename || item.filename,
    });

    const browserFile = getRegisteredBrowserFile(item.uri);
    if (!browserFile) {
      throw new Error('Browser file handle is no longer in memory; re-select the video file to upload.');
    }
    let lastPct = 0;
    const httpStatus = await browserPutWithProgress(
      session.uploadUrl,
      browserFile,
      item.mimeType,
      (pct) => {
        countSentBytes(((pct - lastPct) / 100) * browserFile.size);
        lastPct = pct;
        updateUploadItem(item.id, { progress: pct });
      }
    );
    if (httpStatus >= 300 || httpStatus === 0) {
      throw new Error(`Upload failed with status ${httpStatus}`);
    }

    if (session.storage_key) {
      const verified = await operatorFetch<UploadVerifyResponse>('/api/operator/upload/verify', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ storage_key: session.storage_key }),
      });
      if (!verified.exists) {
        throw new Error(`Upload finished but R2 verification failed for ${session.storage_key}`);
      }
    }

    item.batch_id = session.batch_id;
    updateUploadItem(item.id, { status: 'verified', progress: 100, batch_id: session.batch_id, error: null });
  };

  // Fetched immediately before each upload attempt (never reused across a long
  // queue wait) so a signed URL can't expire before it's used.
  const requestUploadSession = async (item: UploadFileState): Promise<UploadSession> => {
    const clientUploadId = item.clientUploadId
      ?? `gallery_${Date.now()}_${Math.random().toString(36).slice(2, 12)}`;
    item.clientUploadId = clientUploadId;

    let sourceSizeBytes = item.sourceSizeBytes;
    if (!Number.isSafeInteger(sourceSizeBytes) || Number(sourceSizeBytes) <= 0) {
      const browserFile = getRegisteredBrowserFile(item.uri);
      const sz = browserFile?.size ?? 0;
      if (!Number.isSafeInteger(sz) || sz <= 0) {
        throw new Error(`Cannot determine a stable positive source size for ${item.filename}.`);
      }
      sourceSizeBytes = sz;
      item.sourceSizeBytes = sourceSizeBytes;
    }

    const uploadInit = await operatorFetch<UploadInit>(
      '/api/operator/upload',
      {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({
          client_upload_id: clientUploadId,
          filename: item.filename,
          mimeType: item.mimeType,
          size: sourceSizeBytes,
          batch_id: item.batch_id,
        }),
      }
    );
    const session = uploadInit.uploads?.[0] ?? uploadInit;
    if (session.batch_id) {
      item.batch_id = session.batch_id;
      setActiveBatchId(session.batch_id);
    }
    return session;
  };

  const uploadMultipartItem = async (item: UploadFileState): Promise<void> => {
    updateUploadItem(item.id, { status: 'initializing', progress: 0, error: null });
    const result = await uploadLargeFile({
      sourceUri: item.uri,
      filename: item.filename,
      mimeType: item.mimeType,
      batchId: item.batch_id,
      onProgress: (progress) => {
        if (progress.batchId) {
          item.batch_id = progress.batchId;
          setActiveBatchId(progress.batchId);
        }
        updateUploadItem(item.id, {
          status: progress.stage === 'inspecting' || progress.stage === 'starting' ? 'initializing' : progress.stage === 'verified' ? 'verified' : 'uploading',
          progress: Math.round(progress.progress * 100),
          batch_id: progress.batchId ?? item.batch_id,
          error: null,
        });
      },
    });

    item.batch_id = result.batchId;
    setActiveBatchId(result.batchId);
    updateUploadItem(item.id, {
      status: 'verified',
      progress: 100,
      batch_id: result.batchId,
      error: null,
    });
  };

  const uploadItemWithRetry = async (item: UploadFileState): Promise<void> => {
    try {
      if (item.uploadMode === 'multipart') {
        await withRetry(() => uploadMultipartItem(item), {
          maxAttempts: LARGE_UPLOAD_ATTEMPTS,
          backoffMs: LARGE_UPLOAD_BACKOFF_MS,
          shouldRetry: isConnectionError,
          wait: (ms) => {
            updateUploadItem(item.id, { error: 'The connection was lost. Trying again by itself.' });
            return waitForConnection(ms);
          },
        });
        return;
      }

      await withRetry(
        async () => {
          const session = await requestUploadSession(item);
          await uploadAssetToSession(item, session);
        },
        {
          maxAttempts: MAX_UPLOAD_ATTEMPTS,
          backoffMs: UPLOAD_RETRY_BACKOFF_MS,
          onAttempt: (attempt) => updateUploadItem(item.id, { status: 'initializing', progress: 0, error: null, attempt }),
          shouldRetry: isRetryableUploadError,
        }
      );
    } catch (e) {
      const message = e instanceof Error ? e.message : 'Upload failed';
      updateUploadItem(item.id, { status: 'failed', error: message });
      throw e;
    }
  };

  const finishItem = async (item: UploadFileState): Promise<void> => {
    try {
      await uploadItemWithRetry(item);
      await markSelectionVerified(item.uri);
    } catch (error) {
      // The server no longer accepts this batch (for example after the storage was cleaned): the next pick starts anew.
      if ((error as { status?: number }).status === 409) await saveUploadSelection(null);
      throw error;
    }
  };

  const runUploadQueue = (items: UploadFileState[]): Promise<PromiseSettledResult<void>[]> => {
    const concurrencyLimit = items.some((item) => item.uploadMode === 'multipart')
      ? LARGE_UPLOAD_CONCURRENCY_LIMIT
      : UPLOAD_CONCURRENCY_LIMIT;
    return runQueue(items, (item) => finishItem(item), concurrencyLimit);
  };

  const retryUploadItem = async (item: UploadFileState) => {
    try {
      await finishItem(item);
    } catch (e) {
      handleOperatorError(e);
    }
  };

  const retryAllFailedUploads = async () => {
    const failedItems = uploadItems.filter((item) => item.status === 'failed');
    if (!failedItems.length) return;

    try {
      const results = await runUploadQueue(failedItems);
      const stillFailed = results.filter((uploadResult) => uploadResult.status === 'rejected');
      if (stillFailed.length) {
        showAlert('Some uploads still failing', `${stillFailed.length} of ${failedItems.length} file${failedItems.length === 1 ? '' : 's'} failed again. Check your connection and press Retry all failed once it is stable.`);
        return;
      }
      showAlert('Uploaded to queue', `${failedItems.length} previously failed file${failedItems.length === 1 ? '' : 's'} uploaded and verified.`);
    } catch (e) {
      handleOperatorError(e);
    }
  };

  const uploadSelectedItems = async (items: UploadFileState[]) => {
    setStoppedSelection(null);
    const stopped = selectionToContinue(await loadUploadSelection(), items.map((item) => item.uri));
    if (stopped) {
      // The same videos again after the upload was cut: same batch, and nothing that arrived is sent twice.
      for (const item of items) {
        const known = stopped.files.find((file) => file.uri === item.uri);
        item.batch_id = stopped.batchId;
        item.clientUploadId = known?.clientUploadId ?? item.clientUploadId;
        if (known?.verified) Object.assign(item, { status: 'verified', progress: 100 });
      }
      setActiveBatchId(stopped.batchId);
      setUploadItems([...items]);
    } else {
      setUploadItems(items);
      const batchId = await reserveUploadBatch(
        (body) => operatorFetch('/api/operator/upload/batch', { method: 'POST', body: JSON.stringify(body) }),
        items.length,
      );
      for (const item of items) item.batch_id = batchId;
      setActiveBatchId(batchId);
      setUploadItems([...items]);
      await saveUploadSelection(batchId ? {
        batchId,
        files: items.map((item) => ({ uri: item.uri, filename: item.filename, clientUploadId: item.clientUploadId ?? '', verified: false })),
      } : null);
    }

    try {
      // Persist gallery selections before the first network attempt so a
      // process death cannot erase the stable clientUploadId needed for an
      // idempotent retry.
      await persistGalleryUploadQueue(items);
      const results = await runUploadQueue(items.filter((item) => item.status !== 'verified'));
      const failed = results.filter((uploadResult) => uploadResult.status === 'rejected');
      if (failed.length) {
        showAlert('Some uploads failed', `${failed.length} of ${items.length} files failed after automatic part retries. Check the connection, then press Retry all failed.`);
        return;
      }

      showAlert(
        'Uploaded to queue',
        `${items.length} video${items.length === 1 ? ' is' : 's are'} uploaded and verified. Press Run pipeline now when all your videos are in.`
      );
    } catch (e) {
      handleOperatorError(e);
    }
  };

  const uploadFootage = async () => {
    const files = await pickBrowserVideoFiles();
    if (!files.length) return;
    const items: UploadFileState[] = files.map((file, index) => {
      const filename = file.name || `footage_${Date.now()}_${index + 1}.mp4`;
      const mimeType = file.type || mimeTypeForFilename(filename);
      const uri = registerBrowserSourceFile(file);
      const isLarge = file.size >= MULTIPART_BROWSER_THRESHOLD_BYTES;
      return {
        id: `${Date.now()}_${index}_${filename}`,
        uri,
        filename,
        mimeType,
        sourceSizeBytes: file.size,
        clientUploadId: `web_${Date.now()}_${index}_${Math.random().toString(36).slice(2, 12)}`,
        progress: 0,
        status: 'queued',
        batch_id: null,
        error: null,
        uploadMode: isLarge ? 'multipart' : 'single_put',
      };
    });
    await uploadSelectedItems(items);
  };

  const uploadBusy = isUploading(uploadItems);

  const verifiedUploads = uploadItems.filter((item) => item.status === 'verified').length;
  const failedUploadCount = uploadItems.filter((item) => item.status === 'failed').length;
  const uploadsIncomplete = hasIncompleteUploads(uploadItems);
  const busy = triggering || resetting || uploadBusy;

  return (
    <SafeArea width="operator">
      <View style={styles.container}>
        <OperatorNav />
        <ScrollView contentContainerStyle={{ gap: Spacing.md, paddingBottom: Spacing.xl }}>
          <Text variant="display">Pipeline</Text>
          <Text variant="caption" color={statusError ? Colors.danger : Colors.textSecondary}>
            {statusError
              ? `Status unavailable: ${statusError}`
              : statusLoading
              ? 'Loading global live status...'
              : `Global live status · polls every 5s${status?.updated_at ? ` · updated ${new Date(status.updated_at).toLocaleTimeString()}` : ''}`}
          </Text>

          {/* Actions on the left, history on the right; one column on a narrow window. */}
          <View style={[styles.columns, wide && styles.columnsWide]}>
          <View style={[styles.column, wide && styles.columnWide]}>
          <Card bordered style={{ gap: Spacing.md }}>
            <View style={{ gap: Spacing.xs }}>
              <Text variant="title">Global live progress</Text>
              <Text variant="caption" color={Colors.textSecondary}>
                Upload videos, then run the pipeline on them. Reset puts already processed videos back in the queue and runs again.
              </Text>
              {activeBatchId && <Text variant="caption" color={Colors.accent}>Current upload batch: {activeBatchId.slice(0, 24)}</Text>}
              {lastBatchId && !activeBatchId && <Text variant="caption" color={Colors.textSecondary}>Last completed batch: {lastBatchId.slice(0, 24)}</Text>}
            </View>
            <PipelineBar stage={displayStage} progress={displayProgress} />
            {globalLiveStale && latestRun && (
              <View style={styles.staleNotice}>
                <Text variant="caption" color={latestRun.status === 'succeeded' || latestRun.status === 'no_input' || latestRun.status === 'no_reviewable_drafts' ? Colors.success : Colors.danger}>
                  {globalLiveStaleReason ?? `Global live signal is stale; latest run ${latestRun.id.slice(0, 8)} finished with status ${latestRun.status}.`}
                </Text>
                <Text variant="caption" color={Colors.textSecondary}>
                  Showing verified latest run status instead: {latestRunLabel(latestRun)}
                </Text>
              </View>
            )}
            {lastRunId && (
              <Text variant="caption" color={Colors.textSecondary}>
                Last app-triggered run: {lastRunId.slice(0, 8)} · live status below in Recent pipeline runs
              </Text>
            )}

            <Button testID="pipeline-run" label={triggering ? 'Triggering...' : 'Run pipeline now'} onPress={runPipeline} disabled={busy} variant="primary" icon="play" style={{ minHeight: 44 }} />
            <Button
              label={uploadBusy ? `Uploading ${verifiedUploads}/${uploadItems.length}...` : 'Select video files'}
              onPress={uploadFootage}
              testID="pipeline-upload-gallery"
              disabled={busy}
              variant="secondary"
              style={{ minHeight: 44 }}
            />
            {uploadBusy && (
              <Text testID="pipeline-upload-keep-open" variant="caption" color={Colors.textSecondary}>
                You can use other screens and other tabs meanwhile. Keep this tab open until every video is verified. If it closes, select the same videos again and the upload continues.
              </Text>
            )}
            {!uploadBusy && stoppedSelection && (
              <Text testID="pipeline-upload-stopped" variant="caption" color={Colors.accent}>
                {`An upload stopped after ${stoppedSelection.files.filter((file) => file.verified).length} of ${stoppedSelection.files.length} videos. Select the same videos again to continue it.`}
              </Text>
            )}
            <Button testID="pipeline-reset" label={resetting ? 'Resetting...' : 'Reset and rerun'} onPress={confirmReset} disabled={busy} variant="secondary" style={{ minHeight: 44, borderColor: Colors.danger }} />
            {uploadItems.length > 0 && (
              <View style={{ gap: Spacing.sm }}>
                <View style={styles.metaRow}>
                  <Text variant="caption" color={Colors.textSecondary}>Upload batch progress</Text>
                  {failedUploadCount > 0 && (
                    <Button
                      testID="pipeline-retry-all-failed"
                      label={busy ? 'Retrying...' : `Retry all failed (${failedUploadCount})`}
                      onPress={retryAllFailedUploads}
                      disabled={busy}
                      variant="ghost"
                      style={{ minHeight: 34 }}
                    />
                  )}
                </View>
                <Text testID="upload-batch-summary" variant="caption" color={Colors.textSecondary}>
                  {`Batch ${activeBatchId?.slice(0, 24) ?? '—'} · verified ${verifiedUploads}/${uploadItems.length}`}
                </Text>
                {uploadItems.map((item) => (
                  <View key={item.id} style={styles.uploadRow}>
                    <View style={{ flex: 1, gap: 2 }}>
                      <Text variant="caption" color={Colors.textPrimary} numberOfLines={1}>{item.filename}</Text>
                      <Text testID={`upload-item-status-${item.status}`} variant="caption" color={item.status === 'failed' ? Colors.danger : Colors.textSecondary}>
                        {UPLOAD_STATUS_LABEL[item.status]}
                        {item.uploadMode !== 'multipart' && item.attempt && item.attempt > 1 && (item.status === 'initializing' || item.status === 'uploading') ? ` (attempt ${item.attempt}/${MAX_UPLOAD_ATTEMPTS})` : ''}
                        {' · '}{item.progress}%
                        {item.error ? ` · ${item.error}` : ''}
                      </Text>
                    </View>
                    {item.status === 'failed' && (
                      <Button
                        label="Retry"
                        onPress={() => retryUploadItem(item)}
                        variant="ghost"
                        style={{ minHeight: 36 }}
                      />
                    )}
                  </View>
                ))}
              </View>
            )}
          </Card>

          </View>
          <View style={[styles.column, wide && styles.columnWide]}>
          <PipelineRunsCard refreshKey={runsRefreshKey} highlightRunId={lastRunId} />
          <DeliveryStatusCard />

          <Card bordered style={{ gap: Spacing.sm }}>
            <Text variant="title">Global live stages</Text>
            {STAGES.map((s) => {
              const displayStageIndex = STAGES.indexOf(displayStage);
              const isCurrent = displayStage === s;
              const done = displayStageIndex >= 0 && STAGES.indexOf(s) < displayStageIndex;
              return (
                <View key={s} style={styles.stageRow}>
                  <View style={[styles.dot, done && { backgroundColor: Colors.success }, isCurrent && { backgroundColor: Colors.accent }]} />
                  <Text variant="body" color={isCurrent ? Colors.textPrimary : Colors.textSecondary}>{s.toUpperCase()}</Text>
                </View>
              );
            })}
          </Card>

          {requests.length > 0 && (
            <Card bordered style={{ gap: Spacing.sm }}>
              <Text variant="title">Re-edit requests</Text>
              {requests.map((r) => (
                <View key={r.id} style={{ gap: 2 }}>
                  <View style={styles.metaRow}>
                    <Text variant="caption" color={Colors.textPrimary} numberOfLines={1} style={{ flex: 1 }}>{r.draft_name || r.id.slice(0, 8)}</Text>
                    <Text variant="caption" color={Colors.accent}>{STATUS_LABEL[r.status] ?? r.status}</Text>
                  </View>
                  {!!r.notes && <Text variant="caption" color={Colors.textSecondary} numberOfLines={2}>"{r.notes}"</Text>}
                </View>
              ))}
            </Card>
          )}

          {Object.keys(meta).length > 0 && (
            <Card bordered style={{ gap: Spacing.xs }}>
              <Text variant="title">Global live metadata</Text>
              <Text variant="caption" color={Colors.textSecondary}>Metadata from the singleton live signal. Run history above is the durable action log.</Text>
              <Spacer size={Spacing.xs} />
              {Object.entries(meta).map(([k, v]) => (
                <View key={k} style={styles.metaRow}>
                  <Text variant="caption" color={Colors.textSecondary}>{k}</Text>
                  <Text variant="caption" color={Colors.accent}>{String(v)}</Text>
                </View>
              ))}
            </Card>
          )}
          </View>
          </View>

          <CleanVideoStorageCard />
        </ScrollView>
      </View>
    </SafeArea>
  );
}

const styles = StyleSheet.create({
  container: { flex: 1, padding: Spacing.lg },
  columns: { gap: Spacing.md },
  columnsWide: { flexDirection: 'row', alignItems: 'flex-start' },
  column: { gap: Spacing.md },
  columnWide: { flex: 1, minWidth: 0 },
  stageRow: { flexDirection: 'row', alignItems: 'center', gap: Spacing.sm },
  dot: { width: 10, height: 10, borderRadius: 5, backgroundColor: Colors.cardBorder },
  metaRow: { flexDirection: 'row', justifyContent: 'space-between', gap: Spacing.sm },
  uploadRow: {
    flexDirection: 'row',
    alignItems: 'center',
    gap: Spacing.sm,
    borderWidth: 1,
    borderColor: Colors.cardBorder,
    borderRadius: 8,
    padding: Spacing.sm,
  },
  staleNotice: {
    gap: Spacing.xs,
    borderLeftWidth: 3,
    borderLeftColor: Colors.accent,
    paddingLeft: Spacing.sm,
  },
});
