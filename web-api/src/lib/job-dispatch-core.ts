// Starts one pipeline or delivery job, on Cloud Run when a job is configured and otherwise on GitHub Actions.
// No imports, so behaviour tests can run it directly with injected fakes.

export type JobRequest = {
  // Environment of the Cloud Run task (scripts/cloud_run_pipeline_entrypoint.py).
  env: Record<string, string>;
  // The equivalent GitHub call: path below /repos/{repo} and its JSON body.
  github: { path: string; body: Record<string, unknown> };
};

export type JobTarget = {
  cloudRunJob?: string; // projects/{project}/locations/{region}/jobs/{job}
  repo?: string;
  token?: string;
};

export type FetchImpl = (
  url: string,
  init: { method: string; headers: Record<string, string>; body: string },
) => Promise<{ status: number; text(): Promise<string> }>;

export type JobDispatchDeps = JobTarget & {
  fetchImpl: FetchImpl;
  cloudRunToken: () => Promise<string>;
  describeGithubError: (status: number, bodyText: string) => string;
};

// `unknown`: the request may have been accepted, so the caller must not start the same work again.
export type JobDispatchResult = { ok: true } | { ok: false; error: string; unknown: boolean };

export function isJobTargetConfigured(target: JobTarget): boolean {
  return Boolean(target.cloudRunJob || (target.repo && target.token));
}

export async function dispatchJob(job: JobRequest, deps: JobDispatchDeps): Promise<JobDispatchResult> {
  const fail = (error: string, unknown = false): JobDispatchResult => ({ ok: false, error, unknown });
  const reason = (error: unknown) => (error instanceof Error ? error.message : 'unknown error');

  if (deps.cloudRunJob) {
    let accessToken: string;
    try {
      accessToken = await deps.cloudRunToken();
    } catch (error) {
      return fail(`Cloud Run credentials are unavailable: ${reason(error)}`);
    }
    try {
      const res = await deps.fetchImpl(`https://run.googleapis.com/v2/${deps.cloudRunJob}:run`, {
        method: 'POST',
        headers: { Authorization: `Bearer ${accessToken}`, 'Content-Type': 'application/json' },
        body: JSON.stringify({
          overrides: { containerOverrides: [{ env: Object.entries(job.env).map(([name, value]) => ({ name, value })) }] },
        }),
      });
      if (res.status >= 200 && res.status < 300) return { ok: true };
      return fail(`Cloud Run Job dispatch failed (${res.status}): ${(await res.text()).slice(0, 500)}`);
    } catch (error) {
      return fail(`Cloud Run dispatch network error: ${reason(error)}`, true);
    }
  }

  if (!deps.repo || !deps.token) return fail('No pipeline runner is configured');
  try {
    const res = await deps.fetchImpl(`https://api.github.com/repos/${deps.repo}${job.github.path}`, {
      method: 'POST',
      headers: {
        Authorization: `Bearer ${deps.token}`,
        Accept: 'application/vnd.github+json',
        'Content-Type': 'application/json',
      },
      body: JSON.stringify(job.github.body),
    });
    if (res.status === 204) return { ok: true };
    return fail(deps.describeGithubError(res.status, await res.text()));
  } catch (error) {
    return fail(`GitHub dispatch network error: ${reason(error)}`, true);
  }
}

/** One pipeline run. The job reads the batch and its frozen inputs from the durable run row. */
export function pipelineJob(options: {
  runId: string;
  ref: string;
  batchId?: string;
  reset?: boolean;
  fullClean?: boolean;
}): JobRequest {
  const reset = String(options.reset === true);
  const fullClean = String(options.reset === true && options.fullClean === true);
  return {
    env: { PIPELINE_MODE: 'run', TRACKED_RUN_ID: options.runId, RESET: reset, FULL_CLEAN: fullClean },
    github: {
      path: '/actions/workflows/pipeline-run.yml/dispatches',
      body: {
        ref: options.ref,
        inputs: { reset, full_clean: fullClean, batch_id: options.batchId ?? '', pipeline_run_id: options.runId },
      },
    },
  };
}

/** Delivery of one approved reel. */
export function deliveryJob(options: { runId: string; fileId: string; fileName: string; storageBackend: string }): JobRequest {
  return {
    env: {
      PIPELINE_MODE: 'deliver',
      DELIVERY_RUN_ID: options.runId,
      DELIVERY_APPROVED_FILE_ID: options.fileId,
      DELIVERY_APPROVED_FILE_NAME: options.fileName,
    },
    github: {
      path: '/dispatches',
      body: {
        event_type: 'reel-approved',
        client_payload: {
          approved_file_id: options.fileId,
          approved_file_name: options.fileName,
          delivery_run_id: options.runId,
          storage_backend: options.storageBackend,
        },
      },
    },
  };
}
