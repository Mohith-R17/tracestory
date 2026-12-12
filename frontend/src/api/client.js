import axios from 'axios';

export const API = process.env.REACT_APP_API_URL || 'http://127.0.0.1:8000/api';
export const api = {
  get: (path, options) => axios.get(`${API}${path}`, options),
  post: (path, payload, options) => axios.post(`${API}${path}`, payload, options),
};
