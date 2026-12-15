'use client';

import { createContext, useCallback, useContext, useEffect, useState, type ReactNode } from 'react';

export type ThemeChoice = 'light' | 'dark';
const STORAGE_KEY = 'libretv-theme';
const COOKIE_NAME = 'lunaria_theme';

interface ThemeContextValue {
  theme: ThemeChoice;
  resolved: ThemeChoice;
  setTheme: (theme: ThemeChoice) => void;
}

const ThemeContext = createContext<ThemeContextValue>({ theme: 'dark', resolved: 'dark', setTheme: () => {} });
export const useTheme = () => useContext(ThemeContext);

function readTheme(): ThemeChoice {
  const cookie = document.cookie.match(/(?:^|;\s*)lunaria_theme=(light|dark)(?:;|$)/)?.[1];
  if (cookie === 'dark' || cookie === 'light') return cookie;
  try {
    const saved = localStorage.getItem(STORAGE_KEY);
    if (saved === 'dark' || saved === 'light') return saved;
    if (saved === 'system') return matchMedia('(prefers-color-scheme: dark)').matches ? 'dark' : 'light';
  } catch { /* Cookies remain available if storage is restricted. */ }
  return 'dark';
}

export function ThemeProvider({ children }: { children: ReactNode }) {
  const [theme, setThemeState] = useState<ThemeChoice>('dark');
  const apply = useCallback((mode: ThemeChoice) => {
    document.documentElement.classList.toggle('dark', mode === 'dark');
    document.documentElement.dataset.theme = mode;
    document.querySelector('meta[name="theme-color"]')?.setAttribute('content', mode === 'light' ? '#f7f5ed' : '#101017');
    setThemeState(mode);
  }, []);

  useEffect(() => {
    const sync = () => apply(readTheme());
    const onStorage = (event: StorageEvent) => { if (event.key === STORAGE_KEY || event.key === null) sync(); };
    const onVisibility = () => { if (!document.hidden) sync(); };
    const store = window.cookieStore;
    const onCookie = (event: Event) => {
      const { changed, deleted } = event as Event & { changed: {name: string}[]; deleted: {name: string}[] };
      if ([...changed, ...deleted].some(cookie => cookie.name === COOKIE_NAME)) sync();
    };
    sync();
    window.addEventListener('storage', onStorage);
    window.addEventListener('pageshow', sync);
    window.addEventListener('focus', sync);
    document.addEventListener('visibilitychange', onVisibility);
    store?.addEventListener('change', onCookie);
    return () => {
      window.removeEventListener('storage', onStorage);
      window.removeEventListener('pageshow', sync);
      window.removeEventListener('focus', sync);
      document.removeEventListener('visibilitychange', onVisibility);
      store?.removeEventListener('change', onCookie);
    };
  }, [apply]);

  const setTheme = useCallback((mode: ThemeChoice) => {
    const domain = location.hostname.endsWith('.saandsa.art') ? '; Domain=.saandsa.art' : '';
    const secure = location.protocol === 'https:' ? '; Secure' : '';
    document.cookie = `${COOKIE_NAME}=${mode}; Path=/; Max-Age=31536000; SameSite=Lax${domain}${secure}`;
    try { localStorage.setItem(STORAGE_KEY, mode); } catch { /* The cookie is still available. */ }
    apply(mode);
  }, [apply]);

  return <ThemeContext.Provider value={{ theme, resolved: theme, setTheme }}>{children}</ThemeContext.Provider>;
}

export function ThemeToggle({ className = 'p-2 rounded-md text-muted hover:text-content hover:bg-hover transition-colors' }: { className?: string }) {
  const { theme, setTheme } = useTheme();
  const next = theme === 'dark' ? 'light' : 'dark';
  const label = next === 'light' ? '切换至浅色模式' : '切换至深色模式';

  return (
    <button
      type="button"
      className={className}
      title={label}
      aria-label={label}
      onClick={() => setTheme(next)}
    >
      {theme === 'dark' ? (
        <svg aria-hidden="true" className="w-5 h-5" fill="none" stroke="currentColor" viewBox="0 0 24 24">
          <path strokeLinecap="round" strokeLinejoin="round" strokeWidth={2} d="M20.354 15.354A9 9 0 018.646 3.646 9.003 9.003 0 0012 21a9.003 9.003 0 008.354-5.646z" />
        </svg>
      ) : (
        <svg aria-hidden="true" className="w-5 h-5" fill="none" stroke="currentColor" viewBox="0 0 24 24">
          <path strokeLinecap="round" strokeLinejoin="round" strokeWidth={2} d="M12 3v1m0 16v1m9-9h-1M4 12H3m15.364 6.364l-.707-.707M6.343 6.343l-.707-.707m12.728 0l-.707.707M6.343 17.657l-.707.707M16 12a4 4 0 11-8 0 4 4 0 018 0z" />
        </svg>
      )}
    </button>
  );
}
