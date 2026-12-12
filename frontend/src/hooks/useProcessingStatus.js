import { useEffect, useState } from 'react';
import { api } from '../api/client';

export function traceTerminal(data) {
  return data?.status === 'FAILED' || (
    data?.analysis_revision === data?.data_revision && data?.rca_state === 'COMPLETED' &&
    ['COMPLETED', 'FAILED'].includes(data?.enrichment_state)
  );
}

export function processingTerminal(data) {
  if (data?.status === 'FAILED') return true;
  return Array.isArray(data?.traces)
    ? data.status === 'COMPLETED' && data.traces.every(traceTerminal)
    : traceTerminal(data);
}

export default function useProcessingStatus(path, { intervalMs = 1500, maxPolls = 120 } = {}) {
  const [snapshot, setSnapshot] = useState({ path: null, data: null, error: null, stopped: false });
  const [restart, setRestart] = useState(0);
  useEffect(() => {
    if (!path) return undefined;
    const controller = new AbortController();
    let timer;
    let polls = 0;
    setSnapshot({ path, data: null, error: null, stopped: false });
    const poll = async () => {
      polls += 1;
      let terminal = false;
      try {
        const { data } = await api.get(path, { signal: controller.signal });
        if (controller.signal.aborted) return;
        terminal = processingTerminal(data);
        setSnapshot({ path, data, error: null, stopped: terminal || polls >= maxPolls });
      } catch (error) {
        if (controller.signal.aborted) return;
        // Missing processing metadata is normal for pre-upgrade traces.
        terminal = error.response?.status === 404;
        setSnapshot(previous => ({ ...previous, path,
          error: terminal ? null : 'Status temporarily unavailable. Retry status to reconnect.',
          stopped: terminal || polls >= maxPolls }));
      }
      if (!terminal && polls < maxPolls && !controller.signal.aborted) {
        timer = setTimeout(poll, intervalMs);
      }
    };
    poll();
    return () => { controller.abort(); clearTimeout(timer); };
  }, [path, intervalMs, maxPolls, restart]);
  const current = snapshot.path === path ? snapshot : { data: null, error: null, stopped: false };
  return { ...current, retry: () => setRestart(value => value + 1) };
}
