import React from 'react';
import { fireEvent, render, screen, waitFor } from '@testing-library/react';
import axios from 'axios';
import PasteTrace from './PasteTrace';

jest.mock('axios');

test('submits the existing paste interface asynchronously and displays acceptance', async () => {
  axios.post.mockResolvedValue({ data: { ingestion_id: 'i', trace_ids: ['t'], status: 'ACCEPTED' } });
  axios.get.mockResolvedValue({ data: { status: 'ACCEPTED', traces: [] } });
  render(<PasteTrace onIngestSuccess={jest.fn()} onSelectTrace={jest.fn()} />);
  fireEvent.change(screen.getByRole('textbox'), { target: { value: JSON.stringify({ spans: [{
    span_id: 's', trace_id: 't', service_name: 'svc', operation_name: 'op', duration_ms: 1, status: 'OK',
  }] }) } });
  fireEvent.click(screen.getByRole('button', { name: 'Ingest Trace' }));
  expect(await screen.findByRole('status')).toHaveTextContent('Accepted');
  await waitFor(() => expect(axios.post).toHaveBeenCalledTimes(1));
  expect(axios.post.mock.calls[0][0]).toMatch(/\/api\/v2\/ingest$/);
  expect(axios.post.mock.calls[0][1].completed_trace_ids).toEqual(['t']);
  expect(axios.post.mock.calls[0][2].headers['Idempotency-Key']).toBeTruthy();
});
