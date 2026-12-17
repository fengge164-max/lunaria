// 保留服务端提供的首页链接，无需等待夜景模块即可使用导航。
const brand = document.querySelector('.inner-head > a.mast-name');
if (brand) {
  const header = brand.parentElement;
  const mast = document.createElement('div');
  mast.className = 'mast';
  mast.innerHTML = `
    <div class="moon-menu">
      <button class="moon-entry" type="button" aria-label="小站账号菜单"
              aria-expanded="false" aria-controls="moon-menu-panel">
        <svg viewBox="0 0 24 24" aria-hidden="true"><path d="M20.9 14.4A9.1 9.1 0 0 1 9.6 3.1a9.1 9.1 0 1 0 11.3 11.3Z"/></svg>
      </button>
      <div class="moon-panel" id="moon-menu-panel" hidden>
        <a href="/account/">小站账号</a>
        <button type="button" data-theme-toggle>
          <span class="to-light">切换至浅色模式</span>
          <span class="to-dark">切换至深色模式</span>
        </button>
      </div>
    </div>`;
  brand.replaceWith(mast);
  mast.append(brand);

  const nav = document.createElement('nav');
  nav.className = 'room-nav';
  nav.setAttribute('aria-label', '小站入口');
  nav.innerHTML = `
    <a href="/watch/">一起看叭</a>
    <a href="/tv">STAR TV</a>
    <a href="/tools/">其他工具</a>
    <a href="/daily/">AI日报</a>`;
  const isAccount = /^\/account\/?$/.test(location.pathname);
  const next = new URLSearchParams(location.search).getAll('next');
  const tvLogin = isAccount && next.length === 1 && /^\/tv(?:[/?#]|$)/.test(next[0]);
  const path = tvLogin ? '/tv/' : location.pathname;
  for (const link of nav.querySelectorAll('a')) {
    const base = link.pathname === '/tv' ? '/tv/' : link.pathname;
    if (path === base.slice(0, -1) || path.startsWith(base)) {
      link.setAttribute('aria-current', !tvLogin && path === base ? 'page' : 'location');
    }
  }
  header.append(nav);

  const menu = mast.querySelector('.moon-menu');
  const trigger = menu.querySelector('.moon-entry');
  const panel = menu.querySelector('.moon-panel');
  const account = panel.querySelector('a');
  const theme = panel.querySelector('[data-theme-toggle]');

  function setOpen(open) {
    // 账号页可能原地切换登录/注册，打开时取最新的 mode 和 next。
    if (open && isAccount) account.href = '/account/' + location.search;
    panel.hidden = !open;
    trigger.setAttribute('aria-expanded', String(open));
  }
  function dismiss() {
    setOpen(false);
    trigger.focus({ preventScroll: true });
  }
  trigger.addEventListener('click', () => setOpen(panel.hidden));
  trigger.addEventListener('keydown', event => {
    if (event.key !== 'ArrowDown') return;
    event.preventDefault();
    setOpen(true);
    account.focus();
  });
  menu.addEventListener('keydown', event => {
    if (event.key !== 'Escape' || panel.hidden) return;
    event.preventDefault();
    dismiss();
  });
  // 主题由 site-theme.js 在 document 上统一处理，保留事件冒泡。
  theme.addEventListener('click', dismiss);
  function closeOutside(event) {
    if (!panel.hidden && !menu.contains(event.target)) setOpen(false);
  }
  document.addEventListener('pointerdown', closeOutside);
  document.addEventListener('focusin', closeOutside);
  window.addEventListener('blur', () => setOpen(false));
}

// 夜景自带减弱动态效果、主题和画布尺寸监听。加载失败仍保留可用的纯色页面。
import('/ui/night-scene.js').catch(error => console.warn('夜景加载失败', error));


// 先挂载独立画布，夜景、泼墨和放映室各自加载，不互等。
function innerSplash(view) {
  const canvas = document.createElement('canvas');
  canvas.id = 'splash';
  canvas.setAttribute('aria-hidden', 'true');
  view.prepend(canvas);
  const reduced = matchMedia('(prefers-reduced-motion: reduce)');
  const root = document.documentElement;
  let controller, started, exitTimer, loading = false;
  let openedAt = null;
  const roomOpen = () => document.body.classList.contains('room-open');
  const enabled = () => root.dataset.theme !== 'light' && !reduced.matches;

  function stop() {
    clearTimeout(exitTimer);
    canvas.classList.remove('ink-exit');
    controller?.abort();
    controller = null;
  }
  function fadeOut() {
    if (canvas.classList.contains('ink-exit')) return;
    canvas.classList.add('ink-exit');
    exitTimer = setTimeout(stop, 720);
  }
  async function sync() {
    if (!enabled()) return stop();
    if (roomOpen()) {
      // 只让刚开始的墨迹淡出。慢连接和重试时，不把旧画布叠到播放器上。
      openedAt ??= performance.now();
      if (controller && performance.now() - started < 1200 && !document.hidden) {
        fadeOut();
      } else stop();
      return;
    }
    openedAt = null;
    if (canvas.classList.contains('ink-exit')) stop();
    if (controller || loading) return;
    loading = true;
    try {
      const { mount } = await import('/ui/splash.js');
      if (!enabled()) return;
      // 模块与 iframe 并行到达时仍画首帧，但不在影片开始后补播迟到的开场。
      if (roomOpen()) {
        if (document.hidden || openedAt === null || performance.now() - openedAt > 400) return;
        fadeOut();
      }
      controller = new AbortController();
      mount(canvas, { signal: controller.signal, entryBurst: true });
      started = performance.now();
    } catch (error) {
      stop();
      console.warn('泼墨加载失败', error);
    } finally {
      loading = false;
    }
  }
  const observer = new MutationObserver(sync);
  observer.observe(root, { attributes: true, attributeFilter: ['data-theme'] });
  observer.observe(document.body, { attributes: true, attributeFilter: ['class'] });
  reduced.addEventListener('change', sync);
  sync();
}
const view = document.querySelector('.inner-night > .first-view');
if (view && !document.getElementById('splash')) innerSplash(view);
