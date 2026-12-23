export type SourceInspection = {
  uri: string;
  displayName: string;
  sizeBytes: number;
  maxRangeBytes: number;
};

const MAX_BROWSER_RANGE_BYTES = 256 * 1024 * 1024;
const browserFiles = new Map<string, File>();

export function browserSourceKeyForFile(file: File): string {
  return `web-file://${encodeURIComponent(file.name)}?size=${file.size}&mtime=${file.lastModified}`;
}

export function registerBrowserSourceFile(file: File): string {
  const uri = browserSourceKeyForFile(file);
  browserFiles.set(uri, file);
  return uri;
}

export function getRegisteredBrowserFile(uri: string): File | undefined {
  return browserFiles.get(uri);
}

/** Reads a picked file piece by piece, so a video of many gigabytes never has to fit in memory. */
export const browserSourceReader = {
  async inspectSource(uri: string): Promise<SourceInspection> {
    const file = browserFiles.get(uri);
    if (!file) {
      throw new Error(
        'Browser file handle is no longer in tab memory (for example after a page refresh). Re-select the same video file to resume from the last verified R2 part.'
      );
    }
    return {
      uri,
      displayName: file.name,
      sizeBytes: file.size,
      maxRangeBytes: MAX_BROWSER_RANGE_BYTES,
    };
  },
  async readRange(uri: string, offset: number, length: number): Promise<Uint8Array> {
    const file = browserFiles.get(uri);
    if (!file) {
      throw new Error('Browser file handle missing; re-select the same video file to continue.');
    }
    const slice = file.slice(offset, offset + length);
    const buffer = await slice.arrayBuffer();
    return new Uint8Array(buffer);
  },
};
