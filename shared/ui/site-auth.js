let session = null;
let sessionRequest;
const subscribers = new Set();

export class SiteError extends Error {
  constructor(message, status) {
    super(message);
    this.status = status;
  }
}

export async function siteRequest(path, { method = 'GET', body } = {}) {
  const headers = { Accept: 'application/json' };
  if (method !== 'GET') headers['X-CSRF-Token'] = (session ?? await readSession()).csrf;
  if (body !== undefined) headers['Content-Type'] = 'application/json';
  let response;
  try {
    response = await fetch(`/api/site/${path}`, {
      method, headers, credentials: 'same-origin', cache: 'no-store',
      body: body === undefined ? undefined : JSON.stringify(body),
    });
  } catch {
    throw new SiteError('暂时无法连接小站，请重试。');
  }
  const payload = await response.json().catch(() => null);
  if (!response.ok || typeof payload?.error === 'string') {
    throw new SiteError(payload?.error || '操作未完成，请重试。', response.status);
  }
  return payload;
}

function setSession(value) {
  if (!value || typeof value.csrf !== 'string' || !Object.hasOwn(value, 'user')) {
    throw new SiteError('无法读取登录状态，请重试。');
  }
  session = value;
  for (const handler of subscribers) handler(session.user);
  return session;
}

export function readSession({ fresh = false } = {}) {
  if (!fresh && session) return Promise.resolve(session);
  if (!sessionRequest) {
    sessionRequest = siteRequest('session').then(setSession).finally(() => { sessionRequest = null; });
  }
  return sessionRequest;
}

export function watchSession(handler) {
  subscribers.add(handler);
  if (session) handler(session.user);
}

export async function changeSession(action, fields = {}) {
  if (sessionRequest) await sessionRequest;
  try {
    return setSession(await siteRequest(action, { method: 'POST', body: fields }));
  } catch (error) {
    if (error.status === 403) await readSession({ fresh: true }).catch(() => {});
    throw error;
  }
}

// Accept only an origin-relative path in the TV namespace. Check both the
// original and browser-normalized paths; reject ambiguous encodings in the path.
export function safeTvTarget(value, origin = location.origin) {
  if (!value || value.length > 16384 || /[\u0000-\u001f\u007f\\]/u.test(value)) return null;
  const path = value.split(/[?#]/, 1)[0];
  if (!/^\/tv(?:\/|$)/.test(path) || path.includes('//') || /%(?![0-9a-f]{2})|%(?:2e|2f|5c|25|0[0-9a-f]|1[0-9a-f]|7f)/i.test(path)) return null;
  if (path.split('/').some(segment => segment === '.' || segment === '..')) return null;
  try {
    const url = new URL(value, origin);
    if (url.origin !== origin || !/^\/tv(?:\/|$)/.test(url.pathname)) return null;
    return url.pathname + url.search + url.hash;
  } catch {
    return null;
  }
}

function el(tag, text, className) {
  const node = document.createElement(tag);
  if (text !== undefined) node.textContent = text;
  if (className) node.className = className;
  return node;
}

function field(idPrefix, { name, label, type = 'text', autocomplete }) {
  const wrap = el('div', undefined, 'site-field');
  const input = el('input');
  input.id = `${idPrefix}-${name}`;
  input.name = name;
  input.type = type;
  input.required = true;
  input.autocomplete = autocomplete;
  if (name === 'username') {
    input.autocapitalize = 'none';
    input.spellcheck = false;
  }
  const caption = el('label', label);
  caption.htmlFor = input.id;
  wrap.append(caption, input);
  return { wrap, input };
}

function makeDialogForm(container, onSuccess) {
  const slot = container.querySelector('[data-auth-form]');
  const title = container.querySelector('[data-auth-title]');
  const prefix = title.id;
  const form = el('form', undefined, 'site-auth-form');
  form.method = 'post';
  form.setAttribute('aria-labelledby', prefix);
  const username = field(prefix, { name: 'username', label: '用户名', autocomplete: 'username' });
  const nickname = field(prefix, { name: 'nickname', label: '昵称', autocomplete: 'nickname' });
  const password = field(prefix, { name: 'password', label: '密码', type: 'password', autocomplete: 'current-password' });
  const modes = el('div', undefined, 'site-modes');
  modes.setAttribute('role', 'group');
  modes.setAttribute('aria-label', '选择登录或注册');
  const choices = ['login', 'register'].map(key => {
    const button = el('button', key === 'login' ? '登录' : '注册', 'site-button');
    button.type = 'button';
    button.dataset.mode = key;
    button.addEventListener('click', event => {
      if (auth.mode === key) return;
      // 切换后此按钮会变成 submit，阻止本次点击触发表单校验和提交。
      event.preventDefault();
      auth.setMode(key);
    });
    modes.append(button);
    return button;
  });
  const feedback = el('p', undefined, 'site-error');
  feedback.setAttribute('role', 'alert');
  form.append(username.wrap, nickname.wrap, password.wrap, modes, feedback);
  slot.replaceChildren(form);
  const auth = bindAuthForm(form, choices, onSuccess, next => {
    title.textContent = next === 'register' ? '注册' : '登录';
    for (const button of choices) {
      const active = button.dataset.mode === next;
      button.type = active ? 'submit' : 'button';
      button.classList.toggle('site-primary', active);
      button.setAttribute('aria-pressed', String(active));
    }
  });
  return auth;
}

function bindAuthForm(form, choices, onSuccess, renderMode) {
  const { username, nickname, password } = form.elements;
  const feedback = form.querySelector('[role="alert"]');
  let mode;
  let busy = false;

  function setMode(next) {
    mode = next;
    const registering = next === 'register';
    nickname.parentElement.hidden = !registering;
    nickname.disabled = !registering;
    password.value = '';
    password.autocomplete = registering ? 'new-password' : 'current-password';
    password.minLength = registering ? 6 : 0;
    password.maxLength = 128;
    renderMode(next);
    feedback.textContent = '';
  }
  form.addEventListener('submit', async event => {
    event.preventDefault();
    if (busy) return;
    const fields = Object.fromEntries(new FormData(form));
    fields.username = fields.username.trim();
    if (fields.nickname !== undefined) fields.nickname = fields.nickname.trim();
    busy = true;
    for (const button of choices) button.disabled = true;
    feedback.textContent = '';
    try {
      const result = await changeSession(mode, fields);
      form.reset();
      if (result.user) onSuccess(result.user);
    } catch (error) {
      feedback.textContent = error.message;
    } finally {
      busy = false;
      for (const button of choices) button.disabled = false;
    }
  });
  setMode('login');
  return { form, feedback, setMode, username, get mode() { return mode; } };
}

export function mountAuthDialog(dialog) {
  let context;
  let succeeded = false;
  const auth = makeDialogForm(dialog, () => {
    succeeded = true;
    if (dialog.open) dialog.close();
  });
  dialog.querySelector('[data-auth-close]').addEventListener('click', () => dialog.close());
  dialog.addEventListener('click', event => {
    if (event.target !== dialog) return;
    const bounds = dialog.getBoundingClientRect();
    if (event.clientX < bounds.left || event.clientX > bounds.right ||
        event.clientY < bounds.top || event.clientY > bounds.bottom) dialog.close();
  });
  dialog.addEventListener('close', () => {
    const previous = context;
    context = null;
    auth.form.reset();
    if (succeeded && previous?.afterLogin) previous.afterLogin();
    else previous?.returnFocus?.();
  });
  return ({ returnFocus, afterLogin, mode = 'login' } = {}) => {
    if (dialog.open) return;
    context = { returnFocus, afterLogin };
    succeeded = false;
    auth.setMode(mode);
    dialog.showModal();
    auth.username.focus();
  };
}

function mountAccountPage(page) {
  const params = new URLSearchParams(location.search);
  const target = params.getAll('next').length === 1 ? safeTvTarget(params.get('next')) : null;
  const sessionBox = page.querySelector('[data-account-session]');
  const userText = page.querySelector('[data-account-user]');
  const logout = page.querySelector('[data-account-logout]');
  const feedback = page.querySelector('[data-account-error]');
  const title = page.querySelector('[data-auth-title]');
  const form = page.querySelector('[data-auth-form]');
  const intro = form.querySelector('[data-account-intro]');
  const submit = form.querySelector('[type="submit"]');
  const prompt = form.querySelector('.join span');
  const switchMode = form.querySelector('.join button');
  const eye = form.querySelector('.eye');
  const password = form.elements.password;

  function setTitle(text) {
    title.textContent = text;
    document.title = `${text} · 星月小筑`;
  }
  function showPassword(visible) {
    password.type = visible ? 'text' : 'password';
    eye.setAttribute('aria-label', visible ? '隐藏密码' : '显示密码');
  }
  eye.addEventListener('click', () => showPassword(password.type === 'password'));
  const auth = bindAuthForm(form, [submit, switchMode], () => {
    if (target) location.replace(target);
    else logout.focus();
  }, mode => {
    const registering = mode === 'register';
    const action = registering ? '注册' : '登录';
    setTitle(registering ? '注册账号' : '登录小站');
    if (target) intro.replaceChildren(`${action}后，自动返回 `, el('span', 'STAR TV', 'latin'));
    else intro.textContent = `${action}后，即可在小站留言和回复。`;
    submit.textContent = action;
    prompt.textContent = registering ? '已有账号？' : '还没有账号？';
    switchMode.textContent = registering ? '登录' : '注册';
    showPassword(false);
  });
  if (params.get('mode') === 'register') auth.setMode('register');
  form.hidden = false;

  function setPageMode(mode) {
    auth.setMode(mode);
    const url = new URL(location.href);
    if (mode === 'register') url.searchParams.set('mode', mode);
    else url.searchParams.delete('mode');
    history.replaceState(history.state, '', url);
  }
  switchMode.addEventListener('click', () => {
    setPageMode(auth.mode === 'login' ? 'register' : 'login');
    auth.username.focus();
  });
  let wasSignedIn = false;
  watchSession(user => {
    form.hidden = Boolean(user);
    sessionBox.hidden = !user;
    feedback.textContent = '';
    if (user) {
      setTitle('已登录');
      userText.textContent = user.nickname || user.username;
    } else if (wasSignedIn) setPageMode('login');
    wasSignedIn = Boolean(user);
  });
  readSession().then(({ user }) => {
    if (user && target) location.replace(target);
  }).catch(error => { auth.feedback.textContent = error.message; });
  logout.addEventListener('click', async () => {
    logout.disabled = true;
    feedback.textContent = '';
    try {
      await changeSession('logout');
      auth.username.focus();
    } catch (error) {
      feedback.textContent = error.message;
    } finally {
      logout.disabled = false;
    }
  });
}

const accountPage = document.querySelector('[data-account-page]');
if (accountPage) mountAccountPage(accountPage);
