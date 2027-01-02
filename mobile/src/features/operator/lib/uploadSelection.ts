import AsyncStorage from '@react-native-async-storage/async-storage';

/**
 * The selection that is being uploaded. After a closed tab, selecting the same videos again continues it: the batch on
 * the server expects exactly these files, so a second batch would leave the first one unfinished for good.
 */
export type UploadSelection = {
  batchId: string;
  files: Array<{ uri: string; filename: string; clientUploadId: string; verified: boolean }>;
};

const KEY = 'sportreel:upload-selection:v1';

/** The saved selection, when the picked videos belong to it and include everything that is still missing. */
export function selectionToContinue(saved: UploadSelection | null, pickedUris: string[]): UploadSelection | null {
  if (!saved || !pickedUris.length || saved.files.every((file) => file.verified)) return null;
  const known = new Set(saved.files.map((file) => file.uri));
  const picked = new Set(pickedUris);
  return pickedUris.every((uri) => known.has(uri)) && saved.files.every((file) => file.verified || picked.has(file.uri))
    ? saved
    : null;
}

let current: UploadSelection | null = null;

const write = () => (current ? AsyncStorage.setItem(KEY, JSON.stringify(current)) : AsyncStorage.removeItem(KEY)).catch(() => undefined);

export async function loadUploadSelection(): Promise<UploadSelection | null> {
  if (current) return current;
  try {
    const saved = JSON.parse((await AsyncStorage.getItem(KEY)) ?? 'null') as UploadSelection | null;
    current = saved && typeof saved.batchId === 'string' && Array.isArray(saved.files) ? saved : null;
  } catch {
    current = null;
  }
  return current;
}

export function saveUploadSelection(selection: UploadSelection | null): Promise<void> {
  current = selection;
  return write();
}

/** Remembers a finished video; the last one closes the selection. */
export function markSelectionVerified(uri: string): Promise<void> {
  if (!current) return Promise.resolve();
  current.files = current.files.map((file) => (file.uri === uri ? { ...file, verified: true } : file));
  if (current.files.every((file) => file.verified)) current = null;
  return write();
}
