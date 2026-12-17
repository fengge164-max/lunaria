// 让链接直接重访门户，由服务端探测并跳转到对应的阅读页。
const retry = document.querySelector('.daily-retry');
const label = retry.querySelector('span');
const idle = label.textContent;
retry.addEventListener('click', event => {
  if (event.defaultPrevented || event.ctrlKey || event.metaKey || event.shiftKey || event.altKey) return;
  retry.setAttribute('aria-busy', 'true');
  label.textContent = '正在连接…';
});
window.addEventListener('pageshow', () => {
  retry.removeAttribute('aria-busy');
  label.textContent = idle;
});
