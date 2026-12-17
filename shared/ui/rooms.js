const frame = document.querySelector('iframe[data-service]');
const watch = frame.dataset.service === 'watch';
const panel = document.querySelector(watch ? '.watch-error' : '.page');
const statusText = panel.querySelector('[data-status]');
const retry = panel.querySelector('button');

async function connect() {
  if (retry.hasAttribute('aria-disabled')) return;
  retry.setAttribute('aria-disabled', 'true');
  if (!watch) panel.hidden = retry.hidden = true;
  try {
    const response = await fetch('/api/services/' + frame.dataset.service, {
      cache: 'no-store',
      signal: watch ? AbortSignal.timeout?.(10000) : undefined,
    });
    if (!response.ok) throw Error();
    const { online, origin } = await response.json();
    if (!online) throw Error();
    const url = new URL(origin);
    const theme = document.documentElement.dataset.theme;
    if (theme === 'light' || theme === 'dark') url.searchParams.set('theme', theme);
    frame.src = url.href;
  } catch {
    statusText.textContent = watch ? '暂时连不上放映室' : '放映室服务暂未就绪，请稍后点击下方按钮重新连接。';
    retry.removeAttribute('aria-disabled');
    retry.hidden = panel.hidden = false;
    return;
  }

  if (watch) document.body.classList.add('room-open');
  frame.hidden = false;
  if (panel.contains(document.activeElement)) frame.focus();
  panel.hidden = true;
}

retry.addEventListener('click', connect);
connect();
