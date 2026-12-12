import React, { useState } from 'react';
import { setApiKey } from '../api/client';

export default function ApiAccess() {
  const [key, setKey] = useState('');
  const [saved, setSaved] = useState(false);
  return <form onSubmit={event => { event.preventDefault(); setApiKey(key); setKey(''); setSaved(true); }}
    style={{ padding: '10px 0', color: '#9ca3af', display: 'flex', gap: '10px', alignItems: 'center' }}>
    <label htmlFor="workspace-access-key">API access key</label>
    <input id="workspace-access-key" type="password" autoComplete="off" value={key} onChange={event => { setKey(event.target.value); setSaved(false); }} />
    <button type="submit">Connect</button>
    <span>{saved ? 'Access updated for this tab.' : 'Enter your workspace key. Explicit loopback local mode needs no key.'}</span>
  </form>;
}
