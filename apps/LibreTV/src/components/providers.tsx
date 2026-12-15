'use client';

import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { useEffect, useState, type ReactNode } from 'react';
import { ToastProvider } from './toast';
import { AuthProvider } from './auth';
import { ThemeProvider } from './theme';
import { GlobalDownloadManager } from './download-manager';
import { applySiteTVPolicy, useAppStore, hydrateLiveProbeResults } from '@/lib/store';
import { api, STATUS_QUERY_KEY } from '@/lib/client-api';
import { applyPersonalDefaults } from '@/lib/subscription-sync';

export function Providers({ children }: { children: ReactNode }) {
  const [queryClient] = useState(
    () =>
      new QueryClient({
        defaultOptions: {
          queries: { retry: 1, refetchOnWindowFocus: false, staleTime: 60_000 },
        },
      })
  );

  useEffect(() => {
    let disposed = false;
    let pending: Promise<unknown> | undefined;
    const controller = new AbortController();
    const hydration = Promise.resolve(useAppStore.persist.rehydrate());
    void hydration.then(() => hydrateLiveProbeResults()).catch(() => {});
    const refreshPolicy = () => {
      if (pending) return;
      const status = () => queryClient.fetchQuery({ queryKey: STATUS_QUERY_KEY, queryFn: api.status });
      const signal = AbortSignal.any([controller.signal, AbortSignal.timeout(8_000)]);
      void hydration.then(status).then((value) => { if (!disposed) applyPersonalDefaults(value); }).catch(() => {});
      pending = hydration.then(async () => {
        const policy = await api.sitePolicy(signal);
        const defaults = policy.configured ? null : await status();
        if (disposed) return;
        applySiteTVPolicy(defaults ? {
          ...policy, vod: defaults.defaultSources, live: defaults.defaultLiveSources,
        } : policy);
      }).catch(() => {}).finally(() => { pending = undefined; });
    };
    refreshPolicy();
    window.addEventListener('focus', refreshPolicy);
    window.addEventListener('pageshow', refreshPolicy);
    return () => {
      disposed = true;
      controller.abort();
      window.removeEventListener('focus', refreshPolicy);
      window.removeEventListener('pageshow', refreshPolicy);
    };
  }, [queryClient]);

  return (
    <QueryClientProvider client={queryClient}>
      <ThemeProvider>
        <ToastProvider>
          {/* 全站常驻：下载事件监听（enqueueDownload）依赖它存在——
              挂在 Header 里会让 /watch 等不渲染 Header 的页面派发的事件凭空丢失 */}
          <GlobalDownloadManager />
          <AuthProvider>{children}</AuthProvider>
        </ToastProvider>
      </ThemeProvider>
    </QueryClientProvider>
  );
}
