import { githubDispatchError } from '@/lib/github-dispatch-error';
import {
  dispatchJob,
  isJobTargetConfigured,
  type JobDispatchResult,
  type JobRequest,
  type JobTarget,
} from '@/lib/job-dispatch-core';

export { deliveryJob, pipelineJob } from '@/lib/job-dispatch-core';

export const RUNNER_NOT_CONFIGURED =
  'No pipeline runner is configured. Set CLOUD_RUN_PIPELINE_JOB (or GITHUB_DISPATCH_TOKEN and GITHUB_REPO) on the web service.';

export function jobTarget(): JobTarget {
  return {
    cloudRunJob: (process.env.CLOUD_RUN_PIPELINE_JOB ?? '').trim() || undefined,
    repo: process.env.GITHUB_REPO || undefined,
    token: process.env.GITHUB_DISPATCH_TOKEN || undefined,
  };
}

export const dispatchRef = () => process.env.GITHUB_DISPATCH_REF || 'main';

/** Where the operator can follow the run; null on Cloud Run, whose console needs a Google account. */
export function runnerUrl(workflow: 'pipeline-run.yml' | 'deliver.yml'): string | null {
  const { cloudRunJob, repo } = jobTarget();
  return cloudRunJob || !repo ? null : `https://github.com/${repo}/actions/workflows/${workflow}`;
}

export const isRunnerConfigured = () => isJobTargetConfigured(jobTarget());

/** Access token of the web service's own service account (needs run.jobs.runWithOverrides on the job). */
export async function cloudRunToken(): Promise<string> {
  const res = await fetch(
    'http://metadata.google.internal/computeMetadata/v1/instance/service-accounts/default/token',
    { headers: { 'Metadata-Flavor': 'Google' }, signal: AbortSignal.timeout(5000), cache: 'no-store' },
  );
  if (!res.ok) throw new Error(`metadata server returned ${res.status}`);
  const { access_token: token } = (await res.json()) as { access_token?: string };
  if (!token) throw new Error('metadata server returned no token');
  return token;
}

export function startJob(job: JobRequest): Promise<JobDispatchResult> {
  return dispatchJob(job, {
    ...jobTarget(),
    fetchImpl: (url, init) => fetch(url, { ...init, signal: AbortSignal.timeout(15000) }),
    cloudRunToken,
    describeGithubError: githubDispatchError,
  });
}
