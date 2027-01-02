import { PARALLEL_PARTS, withTransferSlot } from './partTransfer';
import { selectionToContinue } from './uploadSelection';
import { countSentBytes, currentSpeed, summarizeUploads, type UploadFileState } from './uploadStore';

jest.mock('@react-native-async-storage/async-storage', () => ({ getItem: jest.fn(), setItem: jest.fn(), removeItem: jest.fn() }));

const item = (patch: Partial<UploadFileState>): UploadFileState => ({
  id: 'a', uri: 'a', filename: 'a.mp4', mimeType: 'video/mp4', progress: 0, status: 'queued', sourceSizeBytes: 1e9, ...patch,
});

describe('withTransferSlot', () => {
  it('lets six parts travel at once, and frees the slot of a failed one', async () => {
    let now = 0;
    let most = 0;
    const send = (index: number) => withTransferSlot(async () => {
      most = Math.max(most, now += 1);
      await new Promise((resolve) => setTimeout(resolve, 5));
      now -= 1;
      if (index % 3 === 0) throw new Error('lost');
    });
    const results = await Promise.allSettled(Array.from({ length: 30 }, (_, index) => send(index)));
    expect(most).toBe(PARALLEL_PARTS);
    expect(results.filter((result) => result.status === 'fulfilled')).toHaveLength(20);
    await expect(withTransferSlot(async () => 'free')).resolves.toBe('free');
  });
});

describe('selectionToContinue', () => {
  const file = (uri: string, verified: boolean) => ({ uri, filename: uri, clientUploadId: uri, verified });
  const saved = { batchId: 'b', files: [file('1', true), file('2', false), file('3', false)] };

  it('continues with the same videos, or with just the missing ones', () => {
    expect(selectionToContinue(saved, ['1', '2', '3'])).toBe(saved);
    expect(selectionToContinue(saved, ['2', '3'])).toBe(saved);
  });

  it('starts anew for other videos, for a part of the missing ones, and after a finished upload', () => {
    expect(selectionToContinue(null, ['1'])).toBeNull();
    expect(selectionToContinue(saved, ['1', '2', '3', '4'])).toBeNull();
    expect(selectionToContinue(saved, ['2'])).toBeNull();
    expect(selectionToContinue({ batchId: 'b', files: [file('1', true)] }, ['1'])).toBeNull();
  });
});

describe('upload summary', () => {
  it('measures the speed and the time that is left', () => {
    for (let second = 0; second <= 30; second += 1) countSentBytes(2_000_000, second * 1000);
    const speed = currentSpeed(30_000);
    expect(speed).toBeGreaterThan(1_900_000);
    expect(speed).toBeLessThan(2_200_000);
    expect(currentSpeed(60_000)).toBe(0);
    expect(summarizeUploads([item({ status: 'verified' }), item({ progress: 40, status: 'uploading' })], 2_000_000))
      .toEqual({ done: 1, total: 2, percent: 70, speed: '16.0 Mbit/s', timeLeft: 'about 5 min left' });
  });
});
