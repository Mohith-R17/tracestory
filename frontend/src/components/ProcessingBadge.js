import React from 'react';

export function processingLabel(data) {
  if (!data) return 'Accepted';
  if (data.status === 'FAILED' || data.rca_state === 'FAILED') return 'Failed';
  if (data.is_partial || (data.data_revision > data.analysis_revision)) {
    return data.ingestion_state === 'ACCEPTED' ? 'Accepted' : 'Processing';
  }
  if (data.rca_state === 'COMPLETED') {
    return data.explanation_state === 'COMPLETED' && data.summary_state === 'COMPLETED'
      ? 'Explanation Completed' : 'RCA Completed';
  }
  return data.status === 'ACCEPTED' ? 'Accepted' : 'Processing';
}

export default function ProcessingBadge({ data }) {
  const label = processingLabel(data);
  return <span role="status" style={{ color: label === 'Failed' ? '#ef4444' : '#60a5fa', fontSize: '12px', margin: '4px 8px' }}>
    {label}{data?.is_partial ? ' · Partial trace' : ''}
    {data?.explanation_source ? ` · ${data.explanation_source === 'groq' ? 'Groq' : 'Fallback'} explanation` : ''}
    {data?.analysis_outcome === 'healthy' ? ' · Healthy trace' : ''}
    {data?.failed_stage ? ` · ${data.failed_stage}: ${data.error_message || 'Failed'}` : ''}
  </span>;
}
