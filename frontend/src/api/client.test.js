import { API, authorize, setApiKey } from './client';

test('credentials stay in memory and are sent only to the configured API', () => {
  const key = 'test-only-browser-key';
  setApiKey(key);
  expect(authorize({ url: `${API}/traces` }).headers.Authorization).toBe(`Bearer ${key}`);
  expect(authorize({ url: 'https://unrelated.example/traces' }).headers).toBeUndefined();
  expect(window.localStorage.getItem('tracestory_api_key')).toBeNull();
  setApiKey('');
  expect(authorize({ url: `${API}/traces` }).headers.Authorization).toBeUndefined();
});
