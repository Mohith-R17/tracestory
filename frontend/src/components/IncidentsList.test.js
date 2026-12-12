import React from 'react';
import { render, screen } from '@testing-library/react';
import axios from 'axios';
import IncidentsList from './IncidentsList';

jest.mock('axios');

test('stale incident evidence remains visible and is labeled historical', async () => {
  axios.get.mockResolvedValue({ data: [{ trace_id: 'trace', severity: 'HIGH', title: 'Old bottleneck',
    root_cause_service: 'svc', root_cause_operation: 'op', duration_ms: 20,
    created_at: '2026-12-12T00:00:00', analysis_revision: 1, stale: true, current: false,
    processing: { data_revision: 2, rca_state: 'PENDING' } }] });
  render(<IncidentsList onSelectTrace={jest.fn()} />);
  expect(await screen.findByText('Historical HIGH')).toBeInTheDocument();
  expect(screen.getByText(/Awaiting reanalysis/)).toBeInTheDocument();
  expect(screen.getByText('Old bottleneck')).toBeInTheDocument();
});
