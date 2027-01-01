export function newClientBatchId(now = new Date()): string {
  return `batch_${now.toISOString().replace(/[:.]/g, '-').slice(0, 19)}_${Math.random().toString(36).slice(2, 8)}`;
}

/**
 * Opens one new batch for one selection and reserves its exact file count.
 *
 * The count matters: a batch is sealed the moment every expected file is verified, so without a reservation
 * the first finished file would seal the batch against the rest of the same selection. A finished batch is
 * sealed too, so a new selection never reuses the previous one.
 *
 * Best effort: when the reservation fails the files upload without an explicit batch, and each file reports
 * its own error if the server cannot be reached.
 */
export async function reserveUploadBatch(
  register: (body: { batch_id: string; additional_file_count: number; source_kind: string }) => Promise<unknown>,
  fileCount: number,
): Promise<string | null> {
  const batchId = newClientBatchId();
  try {
    await register({ batch_id: batchId, additional_file_count: fileCount, source_kind: 'gallery' });
    return batchId;
  } catch {
    return null;
  }
}

/** The batch uploaded on this screen, when every one of its videos is verified and it has not been run yet. */
export function uploadedBatchToRun(
  items: Array<{ status: string; batch_id?: string | null }>,
  lastRunBatchId: string | null,
): string | null {
  const batchId = items[0]?.batch_id;
  if (!batchId || batchId === lastRunBatchId) return null;
  return items.every((item) => item.status === 'verified' && item.batch_id === batchId) ? batchId : null;
}
