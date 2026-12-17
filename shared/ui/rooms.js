const frame = document.querySelector('iframe[data-service]');
const panel = document.querySelector('.cinema, .page');
const cinema = panel.matches('.cinema');
const statusText = panel.querySelector('[data-status]');
const retry = panel.querySelector('button');

async function connect(event) {
  if (retry.hasAttribute('aria-disabled')) return;
  retry.setAttribute('aria-disabled', 'true');
  if (cinema && event) statusText.textContent = '正在重新连接…';
  // LibreTV 在探测期间仍隐藏连接面板。
  panel.hidden = retry.hidden = !cinema;
  try {
    const response = await fetch('/api/services/' + frame.dataset.service, {
      cache: 'no-store',
      signal: cinema ? AbortSignal.timeout?.(10000) : undefined,
    });
    if (!response.ok) throw Error();
    const { online, origin } = await response.json();
    if (!online) throw Error();
    const url = new URL(origin);
    const theme = document.documentElement.dataset.theme;
    if (theme === 'light' || theme === 'dark') url.searchParams.set('theme', theme);
    frame.src = url.href;
  } catch {
    statusText.textContent = cinema ? '暂时连不上放映室' : '放映室服务暂未就绪，请稍后点击下方按钮重新连接。';
    retry.removeAttribute('aria-disabled');
    retry.hidden = panel.hidden = false;
    return;
  }

  if (cinema) {
    statusText.textContent = '正在打开放映室…';
    panel.classList.add('projecting');
    // iframe 已在加载。只等面板自身淡出，不等夜景、泼墨或任何循环动画。
    const fade = panel.getAnimations?.().find(animation => animation.animationName === 'dim-cinema');
    if (fade && !document.hidden) {
      // 动画意外暂停时也能进入放映室。
      await Promise.race([fade.finished.catch(() => {}), new Promise(resolve => setTimeout(resolve, 550))]);
    }
    document.body.classList.add('room-open');
  }
  frame.hidden = false;
  if (panel.contains(document.activeElement)) frame.focus();
  panel.hidden = true;
}

retry.addEventListener('click', connect);
connect();
