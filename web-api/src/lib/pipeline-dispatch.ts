import { NextResponse } from 'next/server';
import { supabaseAdmin } from '@/lib/supabase-admin';
import { githubDispatchError } from '@/lib/github-dispatch-error';
import {
  dispatchPipelineRun,
  type ActiveRun,
  type DispatchMode,
  type RunRecord,
  type RunStore,
} from '@/lib/pipeline-dispatch-core';

// Supabase-backed run store for the shared dispatch service.
const supabaseRunStore: RunStore = {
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

async function getCloudRunAccessToken(): Promise<string> {
  if (process.env.GCP_ACCESS_TOKEN) return process.env.GCP_ACCESS_TOKEN;
  const res = await fetch(
    'http://metadata.google.internal/computeMetadata/v1/instance/service-accounts/default/token',
    { headers: { 'Metadata-Flavor': 'Google' } },
  );
  if (!res.ok) throw new Error(`GCP metadata token failed (${res.status})`);
  const data = (await res.json()) as { access_token?: string };
  if (!data.access_token) throw new Error('GCP metadata response missing access_token');
  return data.access_token;
}

// Route entry point shared by start-raw and reset-raw.
export async function dispatchOperatorPipelineRun(mode: DispatchMode, fullClean = false): Promise<NextResponse> {
  const project = process.env.CLOUD_RUN_PROJECT || 'sportreel-test-lab';
  const region = process.env.CLOUD_RUN_REGION || 'us-central1';
  const job = process.env.CLOUD_RUN_JOB || 'sportreel-pipeline-runner';
  const result = await dispatchPipelineRun({ mode, fullClean }, {
    store: supabaseRunStore,
    fetchImpl: (url, init) => fetch(url, init),
    describeGithubError: githubDispatchError,
    repo: process.env.GITHUB_REPO || '',
    token: process.env.GITHUB_DISPATCH_TOKEN || '',
    ref: process.env.GITHUB_DISPATCH_REF || 'main',
    cloudRun: { project, region, job, getAccessToken: getCloudRunAccessToken },
    logError: (message, detail) => console.error(message, detail),
  });
  return NextResponse.json(result.body, { status: result.status });
}
