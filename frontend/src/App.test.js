import { act, render, screen } from '@testing-library/react';
import App from './App';
import axios from 'axios';

jest.mock('axios');

test('preserves the TraceStory dashboard and paste interface', async () => {
  axios.get.mockResolvedValue({ data: [] });
  render(<App />);
  expect(screen.getByText('TraceStory')).toBeInTheDocument();
  expect(screen.getByRole('button', { name: /Ingest Trace/i })).toBeInTheDocument();
  expect(await screen.findByText('Admin')).toBeInTheDocument();
});

test('retries a failed dashboard refresh without requiring a trace update', async () => {
  jest.useFakeTimers();
  axios.get.mockReset();
  axios.get.mockRejectedValueOnce(new Error('offline')).mockResolvedValue({ data: [] });
  const { unmount } = render(<App />);
  try {
    await act(async () => { await Promise.resolve(); });
    expect(screen.getByText(/Unable to refresh traces/)).toBeInTheDocument();
    await act(async () => { jest.advanceTimersByTime(15000); });
    expect(axios.get).toHaveBeenCalledTimes(2);
    expect(screen.queryByText(/Unable to refresh traces/)).not.toBeInTheDocument();
  } finally {
    unmount();
    jest.useRealTimers();
  }
});
