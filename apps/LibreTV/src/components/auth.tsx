'use client';

import { createContext, useCallback, useContext, useEffect, useState, type ReactNode } from 'react';
import { useQueryClient } from '@tanstack/react-query';
import { api, redirectToSiteLogin, STATUS_QUERY_KEY } from '@/lib/client-api';
import { useToast } from './toast';

interface AuthContextValue {
  checked: boolean;
  verified: boolean;
  version: string | null;
  openLogin: () => void;
  logout: () => Promise<void>;
}

const AuthContext = createContext<AuthContextValue>({
  checked: false,
  verified: false,
  version: null,
  openLogin: redirectToSiteLogin,
  logout: async () => {},
});

export function useAuth(): AuthContextValue {
  return useContext(AuthContext);
}

export function AuthProvider({ children }: { children: ReactNode }) {
  const [checked, setChecked] = useState(false);
  const [verified, setVerified] = useState(false);
  const [version, setVersion] = useState<string | null>(null);
  const { toast } = useToast();
  const queryClient = useQueryClient();

  useEffect(() => {
    let cancelled = false;
    Promise.all([
      api.session(),
      queryClient.fetchQuery({ queryKey: STATUS_QUERY_KEY, queryFn: api.status }),
    ]).then(([, status]) => {
      if (cancelled) return;
      setVerified(true);
      setVersion(status.version);
    }).catch(() => {}).finally(() => {
      if (!cancelled) setChecked(true);
    });
    return () => { cancelled = true; };
  }, [queryClient]);

  const logout = useCallback(async () => {
    try {
      await api.logout();
      setVerified(false);
      redirectToSiteLogin();
    } catch (err) {
      toast(err instanceof Error ? err.message : '退出登录失败', 'error');
    }
  }, [toast]);

  return (
    <AuthContext.Provider value={{ checked, verified, version, openLogin: redirectToSiteLogin, logout }}>
      {children}
    </AuthContext.Provider>
  );
}
