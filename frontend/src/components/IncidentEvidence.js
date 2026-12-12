import React from 'react';

export default function IncidentEvidence({ incident }) {
  if (!incident) return null;
  return <div style={{ color: '#9ca3af', fontSize: '12px', marginTop: '5px' }}>
    {incident.current ? 'Current analysis' : `Historical incident · revision ${incident.analysis_revision ?? 'unknown'}`}
    {!incident.current && ` · ${incident.severity} · ${incident.title}`}
    {incident.stale && ' · Awaiting reanalysis'}
    {incident.processing?.rca_state === 'FAILED' && ' · Reanalysis failed'}
  </div>;
}
