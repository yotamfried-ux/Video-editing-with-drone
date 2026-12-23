import { reserveUploadBatch } from './uploadBatch';

describe('reserveUploadBatch', () => {
  it('reserves the whole selection in a new batch every time', async () => {
    const register = jest.fn().mockResolvedValue({ ok: true });
    const first = await reserveUploadBatch(register, 3);
    const second = await reserveUploadBatch(register, 1);
    expect(first).toMatch(/^batch_[A-Za-z0-9_-]+$/);
    expect(second).not.toBe(first);
    expect(register).toHaveBeenNthCalledWith(1, { batch_id: first, additional_file_count: 3, source_kind: 'gallery' });
  });

  it('lets the upload continue without a batch when the reservation fails', async () => {
    expect(await reserveUploadBatch(jest.fn().mockRejectedValue(new Error('offline')), 2)).toBeNull();
  });
});
