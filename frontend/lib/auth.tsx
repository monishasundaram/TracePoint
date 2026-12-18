'use client';

import { createContext, useCallback, useContext, useEffect, useMemo, useState, type ReactNode } from 'react';
import { apiRequest } from '@/lib/api';
import type { TokenResponse, User } from '@/types/api';

interface AuthContextValue {
  token: string | null;
  user: User | null;
  ready: boolean;
  signIn(email: string, password: string): Promise<void>;
  signOut(): Promise<void>;
  acceptSession(session: TokenResponse): void;
}

const AuthContext = createContext<AuthContextValue | null>(null);
let refreshInFlight: Promise<TokenResponse> | null = null;
function refreshSession() {
  if (!refreshInFlight) {
    refreshInFlight = apiRequest<TokenResponse>('/auth/refresh', { method: 'POST' }).finally(() => { refreshInFlight = null; });
  }
  return refreshInFlight;
}

export function AuthProvider({ children }: { children: ReactNode }) {
  const [token, setToken] = useState<string | null>(null);
  const [user, setUser] = useState<User | null>(null);
  const [expiresAt, setExpiresAt] = useState<number | null>(null);
  const [ready, setReady] = useState(false);

  const acceptSession = useCallback((session: TokenResponse) => {
    setToken(session.access_token);
    setUser(session.user);
    setExpiresAt(Date.now() + Math.max(0, session.expires_in) * 1000);
  }, []);

  useEffect(() => {
    let active = true;
    refreshSession()
      .then((session) => { if (active) acceptSession(session); })
      .catch(() => { if (active) { setToken(null); setUser(null); setExpiresAt(null); } })
      .finally(() => { if (active) setReady(true); });
    return () => { active = false; };
  }, [acceptSession]);

  useEffect(() => {
    if (!token || expiresAt === null) return;
    const delay = Math.max(1000, expiresAt - Date.now() - 60_000);
    const timer = window.setTimeout(() => {
      refreshSession()
        .then(acceptSession)
        .catch(() => { setToken(null); setUser(null); setExpiresAt(null); });
    }, delay);
    return () => window.clearTimeout(timer);
  }, [token, expiresAt, acceptSession]);

  const value = useMemo<AuthContextValue>(() => ({
    token,
    user,
    ready,
    acceptSession,
    async signIn(email, password) {
      const session = await apiRequest<TokenResponse>('/auth/login', {
        method: 'POST', body: JSON.stringify({ email, password })
      });
      acceptSession(session);
    },
    async signOut() {
      try { await apiRequest<void>('/auth/logout', { method: 'POST', token }); }
      finally { setToken(null); setUser(null); setExpiresAt(null); }
    }
  }), [token, user, expiresAt, ready, acceptSession]);

  return <AuthContext.Provider value={value}>{children}</AuthContext.Provider>;
}

export function useAuth() {
  const value = useContext(AuthContext);
  if (!value) throw new Error('useAuth must be used inside AuthProvider');
  return value;
}
