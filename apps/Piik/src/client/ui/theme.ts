// The inline bootstrap sets the first-paint theme. Runtime sync never reuses its URL hint.
export type Theme = "light" | "dark";

const SITE_STORAGE_KEY = "libretv-theme";
const PIIK_STORAGE_KEY = "piik:ui-theme";
const MESSAGE_TYPE = "lunaria-theme";
const MOON_ORIGIN = "https://moon.saandsa.art";
const COOKIE_DOMAIN = "saandsa.art";

function validTheme(value: unknown): Theme | null {
  return value === "light" || value === "dark" ? value : null;
}

function cookieTheme(): Theme | null {
  try {
    return validTheme(document.cookie.match(/(?:^|;\s*)lunaria_theme=([^;]*)/)?.[1]);
  } catch {
    return null;
  }
}

function storedTheme(): Theme | null {
  try {
    return validTheme(window.localStorage.getItem(SITE_STORAGE_KEY));
  } catch {
    return null;
  }
}

let theme: Theme = "dark";
let lastCookie: Theme | null = null;
let lastStored: Theme | null = null;
let parentOrigin: string | null = null;
let initialized = false;
const listeners = new Set<() => void>();

function commitTheme(next: Theme): void {
  const changed = theme !== next;
  theme = next;
  document.documentElement.dataset.theme = next;
  const meta = document.querySelector<HTMLMetaElement>('meta[name="theme-color"]');
  if (meta) meta.content = next === "dark" ? "#101017" : "#f7f5ed";
  if (changed) listeners.forEach(listener => listener());
}

function persistTheme(next: Theme): void {
  const { hostname, protocol } = window.location;
  const shared = hostname === COOKIE_DOMAIN || hostname.endsWith(`.${COOKIE_DOMAIN}`);
  try {
    document.cookie = `lunaria_theme=${next}; Path=/; Max-Age=31536000; SameSite=Lax` +
      (shared ? `; Domain=.${COOKIE_DOMAIN}` : "") + (protocol === "https:" ? "; Secure" : "");
  } catch {
    // Restricted cookies do not prevent a theme change.
  }
  try {
    const storage = window.localStorage;
    for (const key of [SITE_STORAGE_KEY, PIIK_STORAGE_KEY]) {
      if (storage.getItem(key) !== next) storage.setItem(key, next);
    }
  } catch {
    // Restricted storage does not prevent a theme change.
  }
  lastCookie = cookieTheme();
  lastStored = storedTheme();
}

function allowedParentOrigin(origin: string): boolean {
  if (origin === MOON_ORIGIN || origin === `${MOON_ORIGIN}:9443` || origin === window.location.origin) return origin !== "null";
  if (!import.meta.env.DEV) return false;
  try {
    const { hostname, protocol } = new URL(origin);
    return (protocol === "http:" || protocol === "https:") &&
      (hostname === "localhost" || hostname === "127.0.0.1" || hostname === "[::1]");
  } catch {
    return false;
  }
}

function identifyParent(): string | null {
  if (window.parent === window) return null;
  try {
    const origin = window.parent.location.origin;
    if (allowedParentOrigin(origin)) return origin;
  } catch { /* A cross-origin parent cannot be read directly. */ }
  const ancestor = window.location.ancestorOrigins?.[0];
  if (ancestor) return allowedParentOrigin(ancestor) ? ancestor : null;
  try {
    const origin = new URL(document.referrer).origin;
    return allowedParentOrigin(origin) ? origin : null;
  } catch {
    return null;
  }
}

function receiveTheme(event: MessageEvent): void {
  if (window.parent === window || event.source !== window.parent || !allowedParentOrigin(event.origin)) return;
  const next = validTheme(event.data?.theme);
  if (event.data?.type !== MESSAGE_TYPE || !next) return;
  parentOrigin = event.origin;
  persistTheme(next);
  commitTheme(next);
}

function syncTheme(): void {
  const cookie = cookieTheme();
  const stored = storedTheme();
  const next = cookie !== lastCookie && cookie ? cookie : stored !== lastStored ? stored : null;
  lastCookie = cookie;
  lastStored = stored;
  if (next) commitTheme(next);
}

export function applyTheme(next: Theme): void {
  if (!validTheme(next)) return;
  persistTheme(next);
  commitTheme(next);
  if (parentOrigin) window.parent.postMessage({ type: MESSAGE_TYPE, theme: next }, parentOrigin);
}

export function initTheme(preference?: Theme | null, explicitChoice = false): void {
  if (initialized) return;
  initialized = true;
  lastCookie = cookieTheme();
  lastStored = storedTheme();
  parentOrigin = identifyParent();
  window.addEventListener("message", receiveTheme);
  window.addEventListener("focus", syncTheme);
  window.addEventListener("pageshow", syncTheme);
  window.cookieStore?.addEventListener("change", syncTheme);
  window.addEventListener("storage", event => {
    if (event.key === SITE_STORAGE_KEY || event.key === PIIK_STORAGE_KEY || event.key === null) syncTheme();
  });
  commitTheme(validTheme(document.documentElement.dataset.theme) ?? lastCookie ?? lastStored ?? "dark");
  // An explicit native-launch preference is a separate action, not a system theme.
  const launchTheme = explicitChoice ? validTheme(preference) : null;
  if (launchTheme && !validTheme(new URLSearchParams(window.location.search).get("theme"))) {
    persistTheme(launchTheme);
    commitTheme(launchTheme);
  }
}

export function currentThemePreference(): Theme {
  return theme;
}

export function currentTheme(): Theme {
  return theme;
}

export function subscribeTheme(listener: () => void): () => void {
  listeners.add(listener);
  return () => { listeners.delete(listener); };
}
