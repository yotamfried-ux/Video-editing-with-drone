import { NextRequest, NextResponse } from 'next/server';
import { requireOperator } from '@/lib/operator-auth';
import { enforceRateLimit } from '@/lib/ratelimit';
import { supabaseAdmin } from '@/lib/supabase-admin';
import { dispatchRef, isRunnerConfigured, pipelineJob, RUNNER_NOT_CONFIGURED, runnerUrl, startJob } from '@/lib/job-dispatch';
import { activeRunConflict } from '@/lib/pipeline-dispatch';
import { safeBatchId } from '@/lib/r2-storage';
import {
  assertUploadBatchReady,
  markUploadBatchRunning,
  releaseUploadBatchAfterDispatchFailure,
} from '@/lib/upload-batch-manifest';
import { SourceUploadManifestError } from '@/lib/source-upload-manifest';
import type { PipelineDispatchResponse } from '@/types/operator-contracts';

async function failDispatch(input: {
  batchId: string;
  pipelineRunId: string;
  message: string;
}): Promise<void> {
  await supabaseAdmin
    .from('pipeline_runs')
    .update({
      status: 'dispatch_failed',
      stage: 'dispatch_failed',
      error: input.message,
      finished_at: new Date().toISOString(),
    })
    .eq('id', input.pipelineRunId);

  try {
    await releaseUploadBatchAfterDispatchFailure(input.batchId, input.pipelineRunId);
  } catch (error) {
    console.error('Could not release upload batch after dispatch failure', error);
  }
}

export async function POST(req: NextRequest) {
  if (!requireOperator(req)) return NextResponse.json({ error: 'Unauthorized' }, { status: 401 });
  const limited = await enforceRateLimit(req, 'pipeline-run', 5, 60);
  if (limited) return limited;

  let body: { batch_id?: string } = {};
  try { body = await req.json(); } catch {}
  const requestedBatchId = (body.batch_id ?? '').trim();
  const sanitizedRequestedBatchId = safeBatchId(requestedBatchId);
  if (!requestedBatchId) {
    return NextResponse.json({
      error: 'batch_id is required. The operator app must explicitly identify the verified upload batch to run.',
      batch_id: null,
    }, { status: 400 });
  }
  if (requestedBatchId && sanitizedRequestedBatchId !== requestedBatchId) {
    return NextResponse.json({ error: 'batch_id contains unsupported characters' }, { status: 400 });
  }

  const batchId = sanitizedRequestedBatchId;

  if (!isRunnerConfigured()) return NextResponse.json({ error: RUNNER_NOT_CONFIGURED }, { status: 503 });
  const conflict = await activeRunConflict();
  if (conflict) return conflict;

  let readyBatch: Awaited<ReturnType<typeof assertUploadBatchReady>>;
  try {
    readyBatch = await assertUploadBatchReady(batchId);
  } catch (error) {
    const status = error instanceof SourceUploadManifestError ? error.status : 503;
    return NextResponse.json({
      error: error instanceof Error ? error.message : 'Upload batch readiness check failed',
      batch_id: batchId,
    }, { status });
  }

  const runMeta = {
    requested_by: 'operator_app',
    batch_id: batchId,
    expected_file_count: readyBatch.expectedFileCount,
    input_manifest_frozen: true,
  };
  const { data: run, error: insertError } = await supabaseAdmin
    .from('pipeline_runs')
    .insert({
      source: 'manual',
      status: 'queued',
      stage: 'dispatching',
      progress: 0,
      github_event: 'new-raw-video',
      github_run_url: runnerUrl('pipeline-run.yml'),
      input_files: readyBatch.inputManifest,
      meta: runMeta,
    })
    .select('id')
    .single();

  if (insertError || !run) {
    return NextResponse.json({ error: insertError?.message ?? 'Could not create pipeline run' }, { status: 500 });
  }

  try {
    await markUploadBatchRunning(batchId, run.id);
  } catch (error) {
    const message = error instanceof Error ? error.message : 'Could not lock upload batch';
    await supabaseAdmin
      .from('pipeline_runs')
      .update({
        status: 'dispatch_failed',
        stage: 'dispatch_failed',
        error: message,
        finished_at: new Date().toISOString(),
      })
      .eq('id', run.id);
    const status = error instanceof SourceUploadManifestError ? error.status : 503;
    return NextResponse.json({ error: message, pipeline_run_id: run.id, batch_id: batchId }, { status });
  }

  const dispatched = await startJob(pipelineJob({ runId: run.id, batchId, ref: dispatchRef() }));
  if (!dispatched.ok) {
    await failDispatch({ batchId, pipelineRunId: run.id, message: dispatched.error });
    return NextResponse.json({ error: dispatched.error, pipeline_run_id: run.id, batch_id: batchId }, { status: 502 });
  }

  // Only from `dispatching`: the job may already have started and moved the row on.
  await supabaseAdmin
    .from('pipeline_runs')
    .update({ stage: 'workflow_dispatched' })
    .eq('id', run.id)
    .eq('stage', 'dispatching');

  return NextResponse.json<PipelineDispatchResponse>({
    ok: true,
    pipeline_run_id: run.id,
    batch_id: batchId,
    github_actions_url: runnerUrl('pipeline-run.yml'),
  });
}
