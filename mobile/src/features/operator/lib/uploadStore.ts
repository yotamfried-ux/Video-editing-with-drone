import { create } from 'zustand';

export type UploadItemStatus = 'queued' | 'initializing' | 'uploading' | 'verified' | 'failed';
export type UploadMode = 'single_put' | 'multipart';

export type UploadFileState = {
  id: string;
  uri: string;
  filename: string;
  mimeType: string;
  sourceSizeBytes?: number;
  clientUploadId?: string;
  progress: number;
  status: UploadItemStatus;
  batch_id?: string | null;
  error?: string | null;
  uploadMode?: UploadMode;
  attempt?: number;
};

type Update<T> = T | ((current: T) => T);

/** The upload lives here and not in a screen, so it goes on, and stays visible, while the operator uses other screens. */
type UploadStore = {
  items: UploadFileState[];
  batchId: string | null;
  bytesPerSecond: number;
  setItems: (next: Update<UploadFileState[]>) => void;
  setBatchId: (batchId: string | null) => void;
};

export const useUploads = create<UploadStore>((set) => ({
  items: [],
  batchId: null,
  bytesPerSecond: 0,
  setItems: (next) => set((state) => ({ items: typeof next === 'function' ? next(state.items) : next })),
  setBatchId: (batchId) => set({ batchId }),
}));

export const isUploading = (items: Array<{ status: string }>) => items.some((item) => ['queued', 'initializing', 'uploading'].includes(item.status));

export type UploadSummary = { done: number; total: number; percent: number; speed: string | null; timeLeft: string | null };

export function summarizeUploads(items: UploadFileState[], bytesPerSecond: number): UploadSummary {
  const size = (item: UploadFileState) => item.sourceSizeBytes ?? 0;
  const total = items.reduce((sum, item) => sum + size(item), 0);
  const sent = items.reduce((sum, item) => sum + size(item) * (item.status === 'verified' ? 1 : item.progress / 100), 0);
  const seconds = bytesPerSecond > 0 ? (total - sent) / bytesPerSecond : null;
  const minutes = seconds === null ? null : Math.max(1, Math.round(seconds / 60));
  return {
    done: items.filter((item) => item.status === 'verified').length,
    total: items.length,
    percent: total ? Math.floor((sent / total) * 100) : 0,
    speed: bytesPerSecond > 0 ? `${((bytesPerSecond * 8) / 1e6).toFixed(1)} Mbit/s` : null,
    timeLeft: minutes === null ? null : minutes < 60 ? `about ${minutes} min left` : `about ${Math.floor(minutes / 60)} h ${minutes % 60} min left`,
  };
}

const WINDOW_MS = 20_000;
let samples: Array<{ at: number; bytes: number }> = [];

/** Bytes that left this browser. The speed is the average of the last 20 seconds. */
export function countSentBytes(bytes: number, now = Date.now()): void {
  if (bytes > 0) samples.push({ at: now, bytes });
}

export function currentSpeed(now = Date.now()): number {
  samples = samples.filter((sample) => now - sample.at <= WINDOW_MS);
  if (!samples.length) return 0;
  const seconds = Math.max(3, (now - samples[0].at) / 1000);
  return samples.reduce((sum, sample) => sum + sample.bytes, 0) / seconds;
}

// While something uploads: measure the speed, let the browser ask before the tab closes, and keep the screen awake,
// because a phone or laptop that goes to sleep stops the upload.
let stop: (() => void) | null = null;

function startGuard(): () => void {
  let lock: { release: () => Promise<void> } | null = null;
  let ended = false;
  const wakeLock = (navigator as unknown as { wakeLock?: { request: (kind: 'screen') => Promise<{ release: () => Promise<void> }> } }).wakeLock;
  const stayAwake = () => {
    if (document.visibilityState !== 'visible') return;
    wakeLock?.request('screen').then((granted) => {
      if (ended) void granted.release();
      else lock = granted;
    }).catch(() => undefined);
  };
  const warn = (event: BeforeUnloadEvent) => { event.preventDefault(); };
  const timer = setInterval(() => useUploads.setState({ bytesPerSecond: currentSpeed() }), 1000);
  window.addEventListener('beforeunload', warn);
  document.addEventListener('visibilitychange', stayAwake);
  stayAwake();
  return () => {
    ended = true;
    clearInterval(timer);
    window.removeEventListener('beforeunload', warn);
    document.removeEventListener('visibilitychange', stayAwake);
    void lock?.release().catch(() => undefined);
    samples = [];
    useUploads.setState({ bytesPerSecond: 0 });
  };
}

if (typeof window !== 'undefined' && typeof document !== 'undefined') {
  useUploads.subscribe((state) => {
    const active = isUploading(state.items);
    if (active && !stop) stop = startGuard();
    else if (!active && stop) {
      const end = stop;
      stop = null;
      end();
    }
  });
}
