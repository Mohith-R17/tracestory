import { render, screen } from '@testing-library/react';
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
