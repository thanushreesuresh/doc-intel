import { afterEach, expect, it, vi } from 'vitest';
import { api } from './api';
afterEach(() => vi.unstubAllGlobals());

it('preserves the actionable upload error for a failed file', async () => {
  vi.stubGlobal('fetch', vi.fn().mockResolvedValue(Response.json({detail: 'Choose a PDF file.'}, {status: 422})));
  await expect(api('documents')).rejects.toThrow('Choose a PDF file.');
});
it('accepts a bodyless delete response', async () => {
  vi.stubGlobal('fetch', vi.fn().mockResolvedValue(new Response(null, {status: 204})));
  expect(await api('documents/one', {method: 'DELETE'})).toBeUndefined();
});

