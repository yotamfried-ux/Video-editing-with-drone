/**
 * Sends the parts of large videos. One connection rarely fills an upload line, so several parts travel at the same time.
 * A browser opens at most six connections to one host, and the six are shared by all videos.
 */
export const PARALLEL_PARTS = 6;
const STALL_MS = 90_000;

let free = PARALLEL_PARTS;
const waiting: Array<() => void> = [];

export async function withTransferSlot<T>(send: () => Promise<T>): Promise<T> {
  if (free > 0) free -= 1;
  else await new Promise<void>((resolve) => waiting.push(resolve)); // the slot is handed over, never counted twice
  try {
    return await send();
  } finally {
    const next = waiting.shift();
    if (next) next();
    else free += 1;
  }
}

/** Waits out a lost connection before a retry, so a short outage does not use up the attempts. */
export async function waitForConnection(ms: number): Promise<void> {
  if (typeof navigator !== 'undefined' && navigator.onLine === false) {
    await new Promise<void>((resolve) => window.addEventListener('online', () => resolve(), { once: true }));
  }
  await new Promise<void>((resolve) => setTimeout(resolve, ms));
}

/** PUTs one part and returns its ETag. Gives up when nothing moves for 90 seconds, so a dead connection is replaced. */
export function putPart(url: string, bytes: Uint8Array, partNumber: number, onSent: (sentBytes: number) => void): Promise<string> {
  return new Promise((resolve, reject) => {
    const xhr = new XMLHttpRequest();
    let timer: ReturnType<typeof setTimeout>;
    const alive = () => {
      clearTimeout(timer);
      timer = setTimeout(() => {
        reject(new Error(`R2 part ${partNumber} timed out: nothing moved for 90 seconds.`));
        xhr.abort();
      }, STALL_MS);
    };
    xhr.open('PUT', url, true);
    xhr.setRequestHeader('Content-Type', 'application/octet-stream');
    xhr.upload.onprogress = (event) => {
      alive();
      onSent(event.loaded);
    };
    xhr.onloadend = () => clearTimeout(timer);
    xhr.onerror = () => reject(new Error(`Network error while sending part ${partNumber}.`));
    xhr.onload = () => {
      if (xhr.status < 200 || xhr.status >= 300) {
        reject(new Error(`R2 part ${partNumber} upload failed with status ${xhr.status}.`));
        return;
      }
      const etag = xhr.getResponseHeader('etag')?.trim();
      if (etag) resolve(etag);
      else reject(new Error(`R2 part ${partNumber} response did not expose the exact ETag.`));
    };
    alive();
    xhr.send(bytes as unknown as XMLHttpRequestBodyInit);
  });
}
