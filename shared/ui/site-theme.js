(() => {
  'use strict';
  const root = document.documentElement;
  const key = 'libretv-theme';
  const cookieName = 'lunaria_theme';
  const isTheme = value => value === 'light' || value === 'dark';
  const read = () => {
    const cookie = document.cookie.match(/(?:^|;\s*)lunaria_theme=(light|dark)(?:;|$)/)?.[1];
    if (cookie) return cookie;
    try {
      const saved = localStorage.getItem(key);
      if (isTheme(saved)) return saved;
      if (saved === 'system') return matchMedia('(prefers-color-scheme: dark)').matches ? 'dark' : 'light';
    } catch { /* storage can be unavailable */ }
    return 'dark';
  };
  const save = mode => {
    const domain = location.hostname.endsWith('.saandsa.art') ? '; Domain=.saandsa.art' : '';
    const secure = location.protocol === 'https:' ? '; Secure' : '';
    document.cookie = `${cookieName}=${mode}; Path=/; Max-Age=31536000; SameSite=Lax${domain}${secure}`;
    try { localStorage.setItem(key, mode); } catch { /* cookie is still available */ }
  };
  const send = (frame, mode = root.dataset.theme) => {
    if (!frame?.getAttribute('src')) return;
    const target = new URL(frame.src).origin;
    frame.contentWindow?.postMessage({ type: 'lunaria-theme', theme: mode }, target);
  };
  const refreshButtons = mode => {
    const label = mode === 'dark' ? '切换至浅色模式' : '切换至深色模式';
    document.querySelectorAll('[data-theme-toggle]').forEach(button => {
      button.setAttribute('aria-label', label);
      button.title = label;
    });
    document.querySelector('meta[name="theme-color"]')?.setAttribute('content', mode === 'light' ? '#f7f5ed' : '#101017');
  };
  const apply = (mode, notify = true) => {
    const changed = root.dataset.theme !== mode;
    root.dataset.theme = mode;
    root.classList.toggle('dark', mode === 'dark');
    refreshButtons(mode);
    if (changed && notify) document.querySelectorAll('iframe[data-service="watch"]').forEach(frame => send(frame, mode));
  };
  const sync = () => apply(read());
  sync();
  document.addEventListener('DOMContentLoaded', () => {
    refreshButtons(root.dataset.theme);
    const header = document.querySelector('header.site-head, header.account-head, header.masthead, header.sitebar');
    if (!header || document.body.matches('.lunaria-home')) return;
    const brand = header.querySelector('.sitebar > a[href="/"]');
    if (brand && !brand.querySelector('[lang="en"]')) {
      const signature = document.createElement('i');
      signature.lang = 'en';
      signature.textContent = 'Lunaria';
      brand.append(signature);
    }
    // Reuse each template's existing home/account link and theme control.
    const toggle = header.querySelector('[data-theme-toggle]');
    if (toggle && !header.querySelector('nav') && !document.body.matches('.admin-shell')) {
      const nav = document.createElement('nav');
      nav.className = 'room-nav';
      nav.setAttribute('aria-label', '小站入口');
      const entries = [["/watch/","一起看叭"],["/tv/","STAR TV"],["/tools/","其他工具"],["/daily/","AI 发展日报"]];
      for (const [path, label] of entries) {
        const link = document.createElement('a');
        link.href = path;
        link.textContent = label;
        if (location.pathname.startsWith(path)) {
          link.setAttribute('aria-current', location.pathname === path ? 'page' : 'location');
        }
        nav.append(link);
      }
      toggle.before(nav);
      nav.append(toggle);
      // The date tool and daily fallback already label the section in the nav.
      if (header.matches('.sitebar') && nav.querySelector('[aria-current]')) {
        header.querySelector(':scope > span')?.setAttribute('hidden', '');
      }
    }
    if (getComputedStyle(header).position !== 'sticky') return;
    const syncHeader = () => header.toggleAttribute('data-scrolled', window.scrollY > 0);
    syncHeader();
    window.addEventListener('scroll', syncHeader, { passive: true });
    window.addEventListener('pageshow', syncHeader);
  });
  document.addEventListener('click', event => {
    if (!(event.target instanceof Element) || !event.target.closest('button[data-theme-toggle]')) return;
    const mode = root.dataset.theme === 'dark' ? 'light' : 'dark';
    save(mode);
    apply(mode);
  });
  window.addEventListener('storage', event => { if (event.key === key || event.key === null) sync(); });
  window.addEventListener('pageshow', sync);
  window.addEventListener('focus', sync);
  document.addEventListener('visibilitychange', () => { if (!document.hidden) sync(); });
  window.cookieStore?.addEventListener('change', event => {
    if ([...event.changed, ...event.deleted].some(cookie => cookie.name === cookieName)) sync();
  });
  window.addEventListener('message', event => {
    const mode = event.data?.theme;
    if (event.data?.type !== 'lunaria-theme' || !isTheme(mode)) return;
    const frame = Array.from(document.querySelectorAll('iframe[data-service="watch"][src]')).find(
      item => item.contentWindow === event.source && new URL(item.src).origin === event.origin
    );
    if (!frame) return;
    save(mode);
    apply(mode, false);
  });
  // Capture iframe load (which does not bubble), including room navigations.
  document.addEventListener('load', event => {
    if (event.target instanceof HTMLIFrameElement && event.target.matches('[data-service="watch"]')) send(event.target);
  }, true);
})();
