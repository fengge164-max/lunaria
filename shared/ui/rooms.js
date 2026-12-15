const frame = document.querySelector('iframe[data-service]');
const panel = document.querySelector('.page');
const statusText = panel.querySelector('[data-status]');
const retry = panel.querySelector('button');
async function connect() {
  panel.hidden = true;
  retry.hidden = true;
  try {
    const response = await fetch('/api/services/' + frame.dataset.service, {cache:'no-store'});
    if (!response.ok) throw Error();
    const {online,origin} = await response.json();
    if (!online) throw Error();
    const url = new URL(origin);
    const theme = document.documentElement.dataset.theme;
    if (theme === 'light' || theme === 'dark') url.searchParams.set('theme', theme);
    frame.src = url.href;
    frame.hidden = false;
    panel.hidden = true;
  } catch {
    statusText.textContent = '放映室服务暂未就绪，请稍后点击下方按钮重新连接。';
    retry.hidden = false;
    panel.hidden = false;
  }
}
retry.addEventListener('click', connect);
connect();
