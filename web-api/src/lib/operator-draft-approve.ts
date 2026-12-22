import { NextRequest, NextResponse } from 'next/server';
import { enforceRateLimit } from '@/lib/ratelimit';
import { getFile, moveFile } from '@/lib/google-drive';
import { moveR2Object, r2Basename, shouldUseR2Storage } from '@/lib/r2-storage';
import { dbClient } from '@/lib/database';
import { deliveryJob, isRunnerConfigured, RUNNER_NOT_CONFIGURED, runnerUrl, startJob } from '@/lib/job-dispatch';
import { evaluateDraftReviewPolicy } from '@/lib/draft-review-policy';
import {
  DraftPublishabilityError,
  requireAuthoritativeDraftPublishability,
} from '@/lib/draft-publishability';
import type { ApproveDraftResponse } from '@/types/operator-contracts';

const ACTIVE_REEDIT_STATUSES = ['qa_blocked', 'pending', 'queued'];

async function activeReeditTask(draftName: string) {
  const { data, error } = await dbClient
    .from('reprocess_requests')
    .select('id, draft_name, notes, status, origin, approval_blocked_reasons, attempt_count, max_attempts, last_pipeline_run_id')
    .eq('draft_name', draftName)
    .in('status', ACTIVE_REEDIT_STATUSES)
    .order('created_at', { ascending: false })
    .limit(1);
  if (error) throw error;
  return data?.[0] ?? null;
}

type DeliveryRunPatch = { status?: string; stage?: string; error?: string; finished_at?: string };
type ApproveBody = { file_id?: string; same_athlete_confirmed_for?: string };

export async function approveDraftPost(req: NextRequest) {
  const limited = await enforceRateLimit(req, 'draft-approve', 20, 60);
  if (limited) return limited;

  let body: ApproveBody;
  try { body = await req.json(); } catch { return NextResponse.json({ error: 'Invalid JSON' }, { status: 400 }); }
  let fileId = (body.file_id ?? '').trim();
  if (!fileId) return NextResponse.json({ error: 'file_id required' }, { status: 400 });

  const useR2 = shouldUseR2Storage();
  const storageBackend = useR2 ? 'r2' : 'drive';
  let fileName: string;

  if (useR2) {
    fileName = r2Basename(fileId);
  } else {
    try { fileName = (await getFile(fileId)).name; }
    catch (e) { return NextResponse.json({ error: e instanceof Error ? e.message : 'Drive file lookup failed' }, { status: 502 }); }
  }

  let authority;
  try {
    authority = await requireAuthoritativeDraftPublishability({
      storageObjectId: fileId,
      draftName: fileName,
      sameAthleteConfirmedFor: typeof body.same_athlete_confirmed_for === 'string' ? body.same_athlete_confirmed_for : null,
    });
  } catch (e) {
    if (e instanceof DraftPublishabilityError) {
      return NextResponse.json({
        error: e.message,
        approval_blocked: true,
        authoritative_publishability: e.authority,
        storage_move_completed: false,
        delivery_started: false,
      }, { status: e.status });
    }
    return NextResponse.json({ error: e instanceof Error ? e.message : 'Could not verify publishability' }, { status: 503 });
  }

  let reeditTask: any = null;
  try {
    reeditTask = await activeReeditTask(fileName);
  } catch (e) {
    return NextResponse.json({ error: e instanceof Error ? e.message : 'Could not verify QA re-edit status' }, { status: 500 });
  }

  const taskReasons = Array.isArray(reeditTask?.approval_blocked_reasons) ? reeditTask.approval_blocked_reasons : [];
  const policy = evaluateDraftReviewPolicy({
    name: fileName,
    file_passed_final_qa: true, // requireAuthoritativeDraftPublishability refused anything else above
    review_required: Boolean(reeditTask),
    qa_review_required: Boolean(reeditTask),
    qa_gate: {
      final_verdict: authority.qa_verdict,
      qa_review_required: false,
    },
    approval_blocked_reasons: taskReasons,
  });
  if (policy.approval_blocked) {
    return NextResponse.json({
      error: 'Draft requires review before approval. Send it to re-edit or clear the QA block first.',
      ...policy,
      authoritative_publishability: authority,
      reedit_task: reeditTask,
      storage_move_completed: false,
      delivery_started: false,
    }, { status: 409 });
  }

  // Checked before the move: an approved draft without a delivery would vanish from the Review screen.
  if (!isRunnerConfigured()) {
    return NextResponse.json({ error: RUNNER_NOT_CONFIGURED, storage_move_completed: false, delivery_started: false }, { status: 503 });
  }

  if (useR2) {
    try { fileId = await moveR2Object(fileId, 'approved/'); }
    catch (e) { return NextResponse.json({ error: e instanceof Error ? e.message : 'R2 move failed' }, { status: 502 }); }
  } else {
    const reviewFolder = process.env.REVIEW_FOLDER_ID;
    const approvedFolder = process.env.APPROVED_FOLDER_ID;
    if (!reviewFolder || !approvedFolder) return NextResponse.json({ error: 'REVIEW_FOLDER_ID / APPROVED_FOLDER_ID not configured' }, { status: 503 });
    try { await moveFile(fileId, reviewFolder, approvedFolder); }
    catch (e) { return NextResponse.json({ error: e instanceof Error ? e.message : 'Drive move failed' }, { status: 502 }); }
  }

  const { data: deliveryRun, error: runError } = await dbClient
    .from('delivery_runs')
    .insert({
      approved_file_id: fileId,
      approved_file_name: fileName,
      source_video: fileName,
      status: 'queued',
      stage: useR2 ? 'approved_moved_to_r2' : 'approved_moved_to_drive',
      github_event: 'reel-approved',
      github_run_url: runnerUrl('deliver.yml'),
      meta: {
        requested_by: 'operator_app',
        approved_file_name: fileName,
        storage_backend: storageBackend,
        publishability_manifest_revision: authority.manifest_revision,
        // Only reachable on an unpublishable reel through the operator's own answer (see needsOnlyAthleteConfirmation).
        same_athlete_confirmed_by_operator: !authority.publishable,
      },
    })
    .select('id')
    .single();

  if (runError || !deliveryRun) {
    console.error('delivery run create failed', runError?.message);
    return NextResponse.json({ error: 'Draft moved to APPROVED, but could not create delivery status record.', storage_move_completed: true }, { status: 500 });
  }

  const runId = deliveryRun.id as string;
  async function updateDeliveryRun(fields: DeliveryRunPatch) {
    const { error } = await dbClient.from('delivery_runs').update(fields).eq('id', runId);
    if (error) console.error('delivery run update failed', error.message);
    return error;
  }
  async function failDispatch(message: string, status = 502, moved = true) {
    const error = await updateDeliveryRun({ status: 'dispatch_failed', stage: 'dispatch_failed', error: message, finished_at: new Date().toISOString() });
    return NextResponse.json({ error: error ? `${message} Also failed to persist delivery status.` : message, storage_move_completed: moved, delivery_started: false, delivery_run_id: runId }, { status });
  }

  const dispatched = await startJob(deliveryJob({ runId, fileId, fileName, storageBackend }));
  if (!dispatched.ok) {
    // Definitely not started: put the draft back in Review so it can be approved again.
    if (useR2 && !dispatched.unknown) {
      try {
        await moveR2Object(fileId, 'review/');
        return failDispatch(`${dispatched.error} The draft is back in Review.`, 502, false);
      } catch (e) { console.error('Could not return the draft to Review', e); }
    }
    return failDispatch(dispatched.error);
  }
  // Only while still queued: the delivery job may already be reporting its own progress.
  const { error: updateError } = await dbClient.from('delivery_runs')
    .update({ stage: 'delivery_workflow_dispatched' }).eq('id', runId).eq('status', 'queued');
  if (updateError) console.error('delivery run update failed', updateError.message);
  return NextResponse.json<ApproveDraftResponse>({ ok: true, storage_move_completed: true, delivery_started: true, delivery_run_id: runId, github_actions_url: runnerUrl('deliver.yml'), storage_backend: storageBackend });
}
