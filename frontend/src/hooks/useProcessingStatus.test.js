import { act, renderHook } from '@testing-library/react';
import { api } from '../api/client';
import useProcessingStatus from './useProcessingStatus';

jest.mock('../api/client', () => ({ api: { get: jest.fn() } }));
const complete = { status: 'EXPLANATION_COMPLETED', data_revision: 1, analysis_revision: 1,
  rca_state: 'COMPLETED', enrichment_state: 'COMPLETED' };
const flush = () => act(async () => { await Promise.resolve(); });

beforeEach(() => { jest.useFakeTimers(); api.get.mockReset(); });
afterEach(() => { jest.useRealTimers(); });

test('polls accepted work and stops on terminal completion', async () => {
  api.get.mockResolvedValueOnce({ data: { status: 'ACCEPTED' } }).mockResolvedValue({ data: complete });
  const { result } = renderHook(() => useProcessingStatus('/traces/t/processing', { intervalMs: 100 }));
  await flush();
  expect(result.current.data.status).toBe('ACCEPTED');
  await act(async () => { jest.advanceTimersByTime(100); });
  expect(result.current.stopped).toBe(true);
  await act(async () => { jest.advanceTimersByTime(1000); });
  expect(api.get).toHaveBeenCalledTimes(2);
});

test('stops on failed work', async () => {
  api.get.mockResolvedValue({ data: { status: 'FAILED' } });
  const { result } = renderHook(() => useProcessingStatus('/ingestions/i'));
  await flush();
  expect(result.current.stopped).toBe(true);
});

test('bounds network failures and allows manual retry', async () => {
  api.get.mockRejectedValue(new Error('offline'));
  const { result } = renderHook(() => useProcessingStatus('/ingestions/i', { intervalMs: 10, maxPolls: 2 }));
  await flush();
  await act(async () => { jest.advanceTimersByTime(10); });
  expect(result.current.stopped).toBe(true);
  expect(result.current.error).toMatch(/temporarily unavailable/);
  api.get.mockResolvedValue({ data: complete });
  await act(async () => { result.current.retry(); });
  expect(result.current.error).toBeNull();
});

test('ignores stale responses after selection changes', async () => {
  let resolveOld;
  api.get.mockImplementationOnce(() => new Promise(resolve => { resolveOld = resolve; }))
    .mockResolvedValue({ data: complete });
  const { result, rerender } = renderHook(({ path }) => useProcessingStatus(path), { initialProps: { path: '/old' } });
  rerender({ path: '/new' });
  await flush();
  await act(async () => { resolveOld({ data: { status: 'FAILED' } }); });
  expect(result.current.data.status).toBe('EXPLANATION_COMPLETED');
});

test('usable fallback keeps polling while enrichment is pending', async () => {
  api.get.mockResolvedValue({ data: { ...complete, enrichment_state: 'PENDING', explanation_source: 'fallback' } });
  const { result, unmount } = renderHook(() => useProcessingStatus('/trace'));
  await flush();
  expect(result.current.stopped).toBe(false);
  unmount();
  const calls = api.get.mock.calls.length;
  await act(async () => { jest.advanceTimersByTime(10000); });
  expect(api.get).toHaveBeenCalledTimes(calls);
});

test('never-resolving status requests still exhaust a bounded polling deadline', async () => {
  api.get.mockImplementation(() => new Promise(() => {}));
  const { result } = renderHook(() => useProcessingStatus('/hung', { intervalMs: 10, maxPolls: 2, requestTimeoutMs: 25 }));
  await act(async () => { jest.advanceTimersByTime(25); });
  await act(async () => { jest.advanceTimersByTime(10); });
  await act(async () => { jest.advanceTimersByTime(25); });
  expect(result.current.stopped).toBe(true);
  expect(result.current.error).toMatch(/temporarily unavailable/);
});

test('a newer revision hint restarts a terminal trace query', async () => {
  api.get.mockResolvedValue({ data: complete });
  const { result, rerender } = renderHook(({ revision }) => useProcessingStatus('/trace', { revisionHint: revision }), { initialProps: { revision: 1 } });
  await flush();
  expect(result.current.stopped).toBe(true);
  api.get.mockResolvedValue({ data: { status: 'ACCEPTED', data_revision: 2, analysis_revision: 1 } });
  rerender({ revision: 2 });
  await flush();
  expect(result.current.data.data_revision).toBe(2);
  expect(result.current.stopped).toBe(false);
});
