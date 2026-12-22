import { useCallback, useEffect, useRef, useState } from 'react';
import api, { authEventEmitter } from '../services/api';
import { parseApiError } from '../utils/errorUtils';
import { AuthContext } from './useAuth';

export function AuthProvider({ children }) {
  const [user, setUser] = useState(null);
  const [isInitializing, setIsInitializing] = useState(true);
  const [isLoading, setIsLoading] = useState(false);
  const session = useRef(0);

  const clearSession = useCallback(() => {
    session.current++;
    localStorage.removeItem('access_token');
    setUser(null);
    setIsInitializing(false);
  }, []);

  const checkAuth = useCallback(async () => {
    const current = session.current;
    try {
      if (!localStorage.getItem('access_token')) return;
      const response = await api.get('/accounts/profile/');
      if (current === session.current) setUser(response.data);
    } catch (error) {
      // A temporary loss of connectivity must not end a valid session.
      if (current === session.current && error.response?.status === 401) clearSession();
    } finally {
      setIsInitializing(false);
    }
  }, [clearSession]);

  useEffect(() => {
    checkAuth();
    const interval = setInterval(() => {
      if (document.visibilityState === 'visible') checkAuth();
    }, 30000);
    authEventEmitter.addEventListener('unauthorized', clearSession);
    return () => {
      clearInterval(interval);
      authEventEmitter.removeEventListener('unauthorized', clearSession);
    };
  }, [checkAuth, clearSession]);

  const startSession = (data) => {
    if (!data.tokens?.access || !data.user) throw new Error('The server returned an incomplete session.');
    session.current++;
    localStorage.setItem('access_token', data.tokens.access);
    setUser(data.user);
  };

  const login = async (email, password) => {
    setIsLoading(true);
    try {
      const { data } = await api.post('/accounts/login/', { email, password });
      startSession(data);
      return { success: true };
    } catch (error) {
      return { success: false, error: parseApiError(error, 'Please check your email and password.') };
    } finally {
      setIsLoading(false);
    }
  };

  const logout = async () => {
    clearSession();
    try {
      await api.post('/accounts/logout/');
    } catch {
      // Local logout still takes effect if the API is unreachable.
    }
  };

  const value = {
    user, role: user?.role || null, isInitializing, isLoading,
    login, logout, checkAuth, startSession, setUser,
  };
  return <AuthContext.Provider value={value}>{children}</AuthContext.Provider>;
}
