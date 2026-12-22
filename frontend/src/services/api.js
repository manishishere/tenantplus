import axios from 'axios';

const baseURL = import.meta.env.VITE_API_BASE_URL || '/api';
const api = axios.create({ baseURL, timeout: 60000, withCredentials: true });
export const authEventEmitter = new EventTarget();

const publicAuth = /^\/accounts\/(login|register|logout|password-reset\/\w+|token\/refresh)\/?$/;
api.interceptors.request.use(config => {
  const token = localStorage.getItem('access_token');
  if (token && !publicAuth.test(config.url)) {
    config.headers.Authorization = 'Bearer ' + token;
  } else {
    delete config.headers.Authorization;
  }
  return config;
});

// A rotating refresh cookie can only be used once. Share one refresh across
// simultaneous dashboard requests, and never replay a request after logout.
let refreshing;
async function refreshAccessToken(previousToken) {
  try {
    const { data } = await api.post('/accounts/token/refresh/');
    if (localStorage.getItem('access_token') !== previousToken) {
      throw new Error('Session changed.');
    }
    localStorage.setItem('access_token', data.access);
    return data.access;
  } catch (error) {
    if ([401, 403].includes(error.response?.status) &&
        localStorage.getItem('access_token') === previousToken) {
      localStorage.removeItem('access_token');
      authEventEmitter.dispatchEvent(new Event('unauthorized'));
    }
    throw error;
  } finally {
    refreshing = null;
  }
}

api.interceptors.response.use(response => response, async error => {
  const request = error.config;
  const token = localStorage.getItem('access_token');
  if (error.response?.status !== 401 || !request || request._retry || !token ||
      publicAuth.test(request.url) || !request.headers.Authorization) {
    throw error;
  }
  request._retry = true;
  if (request.headers.Authorization === 'Bearer ' + token) {
    refreshing ??= refreshAccessToken(token);
    await refreshing;
  }
  return api(request);
});

export default api;
