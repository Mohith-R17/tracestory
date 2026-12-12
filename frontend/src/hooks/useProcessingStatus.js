import { useEffect, useState } from 'react';
import { api } from '../api/client';

export function traceTerminal(data) {
  return data?.status === 'FAILED' || (
    data?.analysis_revision === data?.data_revision && data?.rca_state === 'COMPLETED' &&
    ['COMPLETED', 'FAILED'].includes(data?.enrichment_state)
  );
}

export function processingTerminal(data) {
  if (Array.isArray(data?.traces) && data.traces.length) return data.traces.every(traceTerminal);
  return data?.status === 'FAILED' || traceTerminal(data);
}

export default function useProcessingStatus(path, { intervalMs = 1500, maxPolls = 120, requestTimeoutMs = 10000, revisionHint = '' } = {}) {
  const [snapshot, setSnapshot] = useState({ path: null, data: null, error: null, stopped: false });
  const [restart, setRestart] = useState(0);
  useEffect(() => {
    const reconnect = () => setRestart(value => value + 1);
    window.addEventListener('tracestory:access-changed', reconnect);
    return () => window.removeEventListener('tracestory:access-changed', reconnect);
  }, []);
  useEffect(() => {
    if (!path) return undefined;
    let cancelled = false;
    let timer;
    let timeout;
    let cancelRequest;
    let polls = 0;
    const deadline = Date.now() + intervalMs * maxPolls + requestTimeoutMs;
    setSnapshot({ path, data: null, error: null, stopped: false });
    const poll = async () => {
      polls += 1;
      let terminal = false;
      const controller = new AbortController();
      try {
        const deadlinePromise = new Promise((_, reject) => {
          cancelRequest = () => { controller.abort(); reject(new Error('Status request cancelled')); };
          timeout = setTimeout(cancelRequest, Math.max(1, Math.min(requestTimeoutMs, deadline - Date.now())));
        });
        const { data } = await Promise.race([api.get(path, { signal: controller.signal, timeout: requestTimeoutMs }), deadlinePromise]);
        if (cancelled) return;
        terminal = processingTerminal(data);
        setSnapshot({ path, data, error: null, stopped: terminal || polls >= maxPolls || Date.now() >= deadline });
      } catch (error) {
        if (cancelled) return;
        terminal = [401, 403, 404].includes(error.response?.status);
        setSnapshot(previous => ({ ...previous, path,
          error: error.response?.status === 404 ? null : (error.response?.status === 401 ? 'API access key required.' : 'Status temporarily unavailable. Retry status to reconnect.'),
          stopped: terminal || polls >= maxPolls || Date.now() >= deadline }));
      } finally {
        clearTimeout(timeout); cancelRequest = null;
      }
      if (!terminal && polls < maxPolls && Date.now() < deadline && !cancelled) timer = setTimeout(poll, intervalMs);
    };
    poll();
    return () => { cancelled = true; clearTimeout(timer); clearTimeout(timeout); if (cancelRequest) cancelRequest(); };
  }, [path, intervalMs, maxPolls, requestTimeoutMs, revisionHint, restart]);
  const current = snapshot.path === path ? snapshot : { data: null, error: null, stopped: false };
  return { ...current, retry: () => setRestart(value => value + 1) };
}
