import { changeSession, mountAuthDialog, readSession, siteRequest, watchSession } from '/ui/site-auth.js';
import { mountComments } from '/ui/site-comments.js';

const sections = { watch:'/watch/', tv:'/tv/', tools:'/tools/', guides:'/tools/', 'photo-guide':'/tools/', 'date-guide':'/tools/#date-tool', comments:'/comments/' };
function followBookmark() {
  const key = location.hash.slice(1);
  if (Object.hasOwn(sections, key)) location.replace(sections[key]);
}
if (location.pathname === '/') {
  followBookmark();
  window.addEventListener('hashchange', followBookmark);
}

const openAuth = mountAuthDialog(document.querySelector('#site-auth-dialog'));
const menu = document.querySelector('#moon-menu');
const trigger = menu.querySelector('.moon-entry');
const panel = menu.querySelector('#moon-menu-panel');
const hint = menu.querySelector('.moon-hint');
if (hint) {
  const resetHint = () => hint.removeAttribute('data-dismissed');
  trigger.addEventListener('pointerenter', resetHint);
  trigger.addEventListener('focus', resetHint);
  document.addEventListener('keydown', event => {
    if (event.key === 'Escape' && trigger.matches(':hover, :focus-visible')) {
      hint.toggleAttribute('data-dismissed', true);
    }
  });
}
const name = panel.querySelector('[data-moon-user]');
const login = panel.querySelector('[data-moon-login]');
const register = panel.querySelector('[data-moon-register]');
const admin = panel.querySelector('[data-moon-admin]');
const logout = panel.querySelector('[data-moon-logout]');
const feedback = panel.querySelector('[data-moon-error]');
const comments = document.querySelector('#comments');

function setMenu(open, focusTrigger = false) {
  panel.hidden = !open;
  trigger.setAttribute('aria-expanded', String(open));
  if (focusTrigger) trigger.focus();
  if (open || focusTrigger) hint?.toggleAttribute('data-dismissed', true);
}

trigger.addEventListener('click', () => setMenu(panel.hidden));
menu.addEventListener('keydown', event => {
  if (event.key === 'Escape' && !panel.hidden) {
    event.preventDefault();
    setMenu(false, true);
  }
});
menu.addEventListener('focusout', event => {
  if (event.relatedTarget && !menu.contains(event.relatedTarget)) setMenu(false);
});
document.addEventListener('click', event => {
  if (!panel.hidden && !menu.contains(event.target)) {
    setMenu(false, Boolean(hint) && document.activeElement === document.body);
  }
});
for (const [link, mode] of [[login, 'login'], [register, 'register']]) {
  link.addEventListener('click', event => {
    if (event.button || event.metaKey || event.ctrlKey || event.shiftKey || event.altKey) return;
    event.preventDefault();
    setMenu(false, event.detail === 0);
    openAuth({ mode, returnFocus: event.detail === 0 ? () => trigger.focus() : undefined });
  });
}
logout.addEventListener('click', async () => {
  logout.disabled = true;
  feedback.textContent = '';
  try {
    await changeSession('logout');
    if (!panel.hidden) login.focus();
  } catch (error) {
    feedback.textContent = error.message;
  } finally {
    logout.disabled = false;
  }
});
watchSession(user => {
  name.textContent = user ? (user.nickname || user.username) : '';
  name.hidden = !user;
  if (hint) hint.textContent = user ? '我的账号' : '账号菜单';
  login.hidden = register.hidden = Boolean(user);
  admin.hidden = user?.role !== 'admin';
  logout.hidden = !user;
  feedback.textContent = '';
});
if (comments) mountComments(comments.closest('.comment-section'), openAuth);
const latestLabel = document.querySelector('[data-latest-label]');
const latestSummary = document.querySelector('[data-latest-summary]');
if (latestSummary) {
  siteRequest('comments').then(({ latest_comment, latest_author }) => {
    if (!latest_comment) return;
    const text = latest_comment.replace(/\s+/gu, ' ').trim();
    if (!text) return;
    if (latestLabel && latest_author) latestLabel.textContent = latest_author;
    const characters = Array.from(text);
    latestSummary.textContent = `· ${characters.slice(0, 40).join('')}${characters.length > 40 ? '…' : ''}`;
    latestSummary.hidden = false;
  }).catch(() => {});
}
readSession().catch(error => { feedback.textContent = error.message; });
