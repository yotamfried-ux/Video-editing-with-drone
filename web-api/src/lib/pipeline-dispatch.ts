import { NextResponse } from 'next/server';
import { supabaseAdmin } from '@/lib/supabase-admin';
import { githubDispatchError } from '@/lib/github-dispatch-error';
import { cloudRunToken, dispatchRef, isRunnerConfigured, jobTarget, RUNNER_NOT_CONFIGURED } from '@/lib/job-dispatch';
import {
  ACTIVE_RUN_WINDOW_MS,
  dispatchPipelineRun,
  isBlockingRun,
  type ActiveRun,
  type DispatchMode,
  type RunRecord,
  type RunStore,
} from '@/lib/pipeline-dispatch-core';

const runStore: RunStore = {
  async insertRun(row) {
    const { data, error } = await supabaseAdmin.from('pipeline_runs').insert(row).select('id, queued_at').single();
    return { data: (data as RunRecord | null) ?? null, error: error?.message ?? null };
  },
  async listActiveRuns(cutoffIso, excludeId) {
    const { data, error } = await supabaseAdmin.from('pipeline_runs')
      .select('id, queued_at, status, stage, github_run_id')
      .in('status', ['queued', 'running']).gte('queued_at', cutoffIso).neq('id', excludeId);
    return { data: (data as ActiveRun[] | null) ?? null, error: error?.message ?? null };
  },
  async updateRun(id, patch, onlyIfStage) {
    let query = supabaseAdmin.from('pipeline_runs').update(patch).eq('id', id);
    if (onlyIfStage) query = query.eq('stage', onlyIfStage);
    const { error } = await query;
    return { error: error?.message ?? null };
  },
};

/**
 * A 409 response while another pipeline run is active, else null. Runs share the footage folders and the
 * re-edit queue, and Cloud Run starts every dispatch at once, so the operator routes must not overlap them.
 */
export async function activeRunConflict(): Promise<NextResponse | null> {
  const now = Date.now();
  const none = '00000000-0000-0000-0000-000000000000';
  const { data, error } = await runStore.listActiveRuns(new Date(now - ACTIVE_RUN_WINDOW_MS).toISOString(), none);
  if (error) {
    return NextResponse.json({ error: `Could not verify that no pipeline run is active: ${error}` }, { status: 503 });
  }
  const active = (data ?? []).find((run) => isBlockingRun(run, now));
  if (!active) return null;
  return NextResponse.json({
    error: `A pipeline run is already active (${active.id.slice(0, 8)}). Wait for it to finish, then try again.`,
    active_pipeline_run_id: active.id,
  }, { status: 409 });
}

// Route entry point shared by start-raw and reset-raw.
export async function dispatchOperatorPipelineRun(mode: DispatchMode, fullClean = false): Promise<NextResponse> {
  if (!isRunnerConfigured()) return NextResponse.json({ error: RUNNER_NOT_CONFIGURED }, { status: 503 });
  const result = await dispatchPipelineRun({ mode, fullClean }, {
    ...jobTarget(),
    store: runStore,
    fetchImpl: (url, init) => fetch(url, { ...init, signal: AbortSignal.timeout(15000) }),
    describeGithubError: githubDispatchError,
    cloudRunToken,
    ref: dispatchRef(),
    logError: (message, detail) => console.error(message, detail),
  });
  return NextResponse.json(result.body, { status: result.status });
}
