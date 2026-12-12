import axios from 'axios';

export const API = process.env.REACT_APP_API_URL || 'http://127.0.0.1:8000/api';
let accessKey = '';
export function setApiKey(value) {
  accessKey = value.trim();
  window.dispatchEvent(new Event('tracestory:access-changed'));
}
export function authorize(config) {
  if (config.url === API || config.url?.startsWith(`${API}/`)) {
    config.headers = config.headers || {};
    if (accessKey) config.headers.Authorization = `Bearer ${accessKey}`;
    else delete config.headers.Authorization;
    config.timeout = config.timeout || 15000;
  }
  return config;
}
axios.interceptors?.request?.use(authorize);
export const api = {
  get: (path, options) => axios.get(`${API}${path}`, { timeout: 15000, ...options }),
  post: (path, payload, options) => axios.post(`${API}${path}`, payload, { timeout: 15000, ...options }),
};
