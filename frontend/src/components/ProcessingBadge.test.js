import React from 'react';
import { render, screen } from '@testing-library/react';
import ProcessingBadge from './ProcessingBadge';

test.each([
  [{ status: 'ACCEPTED' }, 'Accepted'],
  [{ status: 'PROCESSING', is_partial: true, ingestion_state: 'PROCESSING' }, 'Processing'],
  [{ rca_state: 'COMPLETED', explanation_state: 'PENDING' }, 'RCA Completed'],
  [{ rca_state: 'COMPLETED', explanation_state: 'COMPLETED', summary_state: 'COMPLETED' }, 'Explanation Completed'],
  [{ status: 'FAILED', error_message: 'Invalid data', failed_stage: 'ingestion' }, 'Failed'],
])('displays processing lifecycle %s', (data, label) => {
  render(<ProcessingBadge data={data} />);
  expect(screen.getByRole('status')).toHaveTextContent(label);
});

test('healthy trace shows completed fallback RCA', () => {
  render(<ProcessingBadge data={{ rca_state: 'COMPLETED', summary_state: 'COMPLETED',
    explanation_state: 'COMPLETED', analysis_outcome: 'healthy', explanation_source: 'fallback' }} />);
  expect(screen.getByRole('status')).toHaveTextContent('Explanation Completed');
  expect(screen.getByRole('status')).toHaveTextContent('Healthy trace');
  expect(screen.getByRole('status')).toHaveTextContent('Fallback explanation');
});
