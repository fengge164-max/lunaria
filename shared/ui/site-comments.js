import { readSession, siteRequest, watchSession } from './site-auth.js';

function el(tag, text, className) {
  const node = document.createElement(tag);
  if (text !== undefined) node.textContent = text;
  if (className) node.className = className;
  return node;
}

function action(text, className, handler) {
  const button = el('button', text, className);
  button.type = 'button';
  button.addEventListener('click', handler);
  return button;
}

const dateFormat = new Intl.DateTimeFormat('zh-CN', { dateStyle: 'medium', timeStyle: 'short' });

export function mountComments(section, openAuth) {
  const heading = section.querySelector('#comments');
  const list = section.querySelector('[data-comment-threads]');
  const status = section.querySelector('[data-comments-status]');
  const errorText = section.querySelector('[data-comments-error]');
  const more = section.querySelector('[data-comments-more]');
  const rootForm = section.querySelector('[data-root-form]');
  const rootBody = rootForm.elements.body;
  const rootError = rootForm.querySelector('[data-form-error]');
  const gate = section.querySelector('[data-comments-gate]');
  const login = gate.querySelector('[data-comment-login]');
  const entries = new Map();
  let threads = [];
  let pagesRead = 0;
  let nextCursor = null;
  let user = null;
  let loading = false;
  let reloadNeeded = false;
  let mutationPending = false;
  let reply = null;
  let replyDraft = null;

  function restoreEntry(id) {
    const entry = entries.get(id);
    (entry?.replyButton ?? entry?.article ?? heading).focus();
  }

  function restoreRoot() {
    (user ? rootBody : login).focus();
  }

  login.addEventListener('click', event => {
    event.preventDefault();
    openAuth({ returnFocus: restoreRoot, afterLogin: restoreRoot });
  });

  function beginReply(id) {
    if (!user) {
      openAuth({ returnFocus: () => restoreEntry(id), afterLogin: () => beginReply(id) });
      return;
    }
    if (mutationPending) return;
    const entry = entries.get(id);
    if (!entry?.replyButton) { restoreEntry(id); return; }
    if (reply?.id === id) { reply.input.focus(); return; }
    closeReply(false);
    const form = el('form', undefined, 'comment-form comment-inline');
    form.method = 'post';
    form.id = `reply-to-${id}`;
    const label = el('label', `回复 @${entry.nickname}`);
    label.id = `reply-label-${id}`;
    label.htmlFor = 'reply-body';
    form.setAttribute('aria-labelledby', label.id);
    const input = el('textarea');
    input.id = label.htmlFor;
    input.name = 'body';
    input.rows = 3;
    input.required = true;
    if (replyDraft?.id === id) input.value = replyDraft.body;
    replyDraft = null;
    const actions = el('div', undefined, 'comment-actions');
    const cancel = action('取消', 'site-button', () => closeReply(true));
    const submit = el('button', '发布回复', 'site-button site-primary');
    submit.type = 'submit';
    const feedback = el('p', undefined, 'site-error');
    feedback.setAttribute('role', 'alert');
    actions.append(cancel, submit);
    form.append(label, input, actions, feedback);
    form.addEventListener('submit', event => {
      event.preventDefault();
      void publish(form, input, feedback, id);
    });
    reply = { id, form, input };
    entry.replyButton.setAttribute('aria-expanded', 'true');
    entry.replyButton.setAttribute('aria-controls', form.id);
    entry.article.append(form);
    input.focus();
  }

  function closeReply(restoreFocus) {
    if (!reply) return;
    const { id, form } = reply;
    reply = null;
    const button = entries.get(id)?.replyButton;
    button?.setAttribute('aria-expanded', 'false');
    button?.removeAttribute('aria-controls');
    form.remove();
    if (restoreFocus) restoreEntry(id);
  }

  function renderEntry(comment) {
    const nickname = comment.nickname || '匿名';
    const article = el('article', undefined, 'comment-entry');
    article.tabIndex = -1;
    article.setAttribute('aria-label', comment.deleted ? '已删除的评论' : `${nickname}的留言`);
    const meta = el('div', undefined, 'comment-meta');
    if (!comment.deleted) meta.append(el('span', nickname, 'comment-name'));
    if (comment.station && !comment.deleted) meta.append(el('span', '站长', 'comment-station'));
    if (comment.created_at !== undefined && comment.created_at !== null) {
      const value = comment.created_at;
      const date = new Date(typeof value === 'number' && value < 1e11 ? value * 1000 : value);
      if (!Number.isNaN(date.getTime())) {
        const formatted = dateFormat.format(date);
        const time = el('time', formatted, 'comment-time');
        time.dateTime = date.toISOString();
        time.title = formatted;
        meta.append(time);
      }
    }
    if (comment.reply_to_nickname && !comment.deleted) meta.append(el('span', `回复 @${comment.reply_to_nickname}`, 'comment-reply-to'));
    article.append(meta, el('p', comment.deleted ? '该评论已删除' : comment.body,
      comment.deleted ? 'comment-body comment-deleted' : 'comment-body'));
    let replyButton;
    let deleteButton;
    if (!comment.deleted) {
      const actions = el('div', undefined, 'comment-actions');
      replyButton = action('回复', 'comment-action', () => beginReply(comment.id));
      replyButton.setAttribute('aria-label', `回复 ${nickname}`);
      replyButton.setAttribute('aria-expanded', 'false');
      actions.append(replyButton);
      if (user && (user.id === comment.author_id || user.role === 'admin')) {
        deleteButton = action('删除', 'comment-action comment-remove', () => void remove(comment));
        deleteButton.setAttribute('aria-label', `删除 ${nickname}的留言`);
        actions.append(deleteButton);
      }
      article.append(actions);
    }
    entries.set(comment.id, { article, replyButton, deleteButton, nickname });
    return article;
  }

  function render() {
    const active = document.activeElement;
    const restoreReplyInput = reply?.form.contains(active);
    const focusedId = [...entries].find(([, entry]) => entry.article.contains(active))?.[0];
    entries.clear();
    const fragment = document.createDocumentFragment();
    for (const root of threads) {
      const thread = el('div', undefined, 'comment-thread');
      thread.append(renderEntry(root));
      if (root.replies.length) {
        const replies = el('ul', undefined, 'comment-replies');
        replies.setAttribute('aria-label', '回复');
        for (const comment of root.replies) {
          const item = el('li');
          item.append(renderEntry(comment));
          replies.append(item);
        }
        thread.append(replies);
      }
      fragment.append(thread);
    }
    if (reply) {
      const entry = entries.get(reply.id);
      if (entry?.replyButton) {
        entry.replyButton.setAttribute('aria-expanded', 'true');
        entry.replyButton.setAttribute('aria-controls', reply.form.id);
        entry.article.append(reply.form);
      } else closeReply(false);
    }
    list.replaceChildren(fragment);
    if (restoreReplyInput && reply) active.focus({ preventScroll: true });
    else if (focusedId !== undefined && !active.isConnected) restoreEntry(focusedId);
  }

  function updateMore() {
    more.hidden = !reloadNeeded && nextCursor === null;
    more.textContent = reloadNeeded ? '重试加载留言' : '加载更多';
    more.setAttribute('aria-disabled', String(loading));
  }

  async function load(reset, pageLimit = 1, focusAdded = false, announce = true) {
    if (loading) return false;
    loading = true;
    list.setAttribute('aria-busy', 'true');
    const pagerHadFocus = document.activeElement === more;
    more.setAttribute('aria-disabled', 'true');
    if (announce) status.textContent = '正在加载留言…';
    errorText.textContent = '';
    try {
      let cursor = reset ? null : nextCursor;
      const result = reset ? [] : [...threads];
      const previousLength = result.length;
      const seen = new Set(result.map(thread => thread.id));
      let count = 0;
      do {
        const query = cursor === null ? '' : `?${new URLSearchParams({ cursor })}`;
        const page = await siteRequest(`comments${query}`);
        if (!Array.isArray(page?.threads) || !(page.next_cursor === null || typeof page.next_cursor === 'string')) {
          throw new Error('无法读取留言，请重试。');
        }
        for (const thread of page.threads) {
          if (!seen.has(thread.id)) {
            seen.add(thread.id);
            result.push(thread);
          }
        }
        cursor = page.next_cursor;
        count++;
      } while (cursor !== null && count < pageLimit);
      threads = result;
      pagesRead = reset ? count : pagesRead + count;
      nextCursor = cursor;
      reloadNeeded = false;
      render();
      status.textContent = threads.length ? '' : '还没有留言，欢迎写下第一条。';
      if (focusAdded && pagerHadFocus && document.activeElement === more) {
        const firstAdded = threads[previousLength];
        if (firstAdded) entries.get(firstAdded.id)?.article.focus();
        else if (nextCursor === null) heading.focus();
      }
      return true;
    } catch (error) {
      reloadNeeded = reset;
      status.textContent = '';
      errorText.textContent = error.message;
      return false;
    } finally {
      loading = false;
      list.removeAttribute('aria-busy');
      updateMore();
    }
  }

  async function reauthenticate(error, target) {
    if (error.status !== 401 && error.status !== 403) return;
    const draft = reply && { id: reply.id, body: reply.input.value };
    const state = await readSession({ fresh: true }).catch(() => null);
    if (state && !state.user) {
      replyDraft = draft;
      openAuth({
        returnFocus: target === undefined ? restoreRoot : () => restoreEntry(target),
        afterLogin: target === undefined ? restoreRoot : () => beginReply(target),
      });
    }
  }

  async function publish(form, input, feedback, target) {
    if (mutationPending || loading) {
      feedback.textContent = '请等当前操作结束后重试。';
      return;
    }
    feedback.textContent = '';
    const body = input.value.trim();
    if (!body || Array.from(body).length > 500) {
      feedback.textContent = body ? '留言最多 500 字。' : '请先写下内容。';
      input.focus();
      return;
    }
    mutationPending = true;
    const button = form.querySelector('[type="submit"]');
    button.disabled = true;
    let result;
    try {
      result = await siteRequest('comments', {
        method: 'POST', body: target === undefined ? { body } : { body, reply_to_id: target },
      });
    } catch (error) {
      feedback.textContent = error.message;
      await reauthenticate(error, target);
    } finally {
      mutationPending = false;
      button.disabled = false;
    }
    if (!result) return;
    input.value = '';
    if (target !== undefined) closeReply(false);
    const refreshed = await load(true, Math.max(pagesRead, 1), false, false);
    status.textContent = refreshed ? (target === undefined ? '留言已发布。' : '回复已发布。') : '已发布，但暂时无法更新留言列表。';
    const published = entries.get(result.id) ?? entries.get(result.root_id);
    if (published) published.article.focus();
    else if (target !== undefined) restoreEntry(target);
    else restoreRoot();
  }

  async function remove(comment) {
    if (mutationPending || loading || !window.confirm('删除这条留言？')) return;
    mutationPending = true;
    const button = entries.get(comment.id)?.deleteButton;
    if (button) button.disabled = true;
    errorText.textContent = '';
    try {
      await siteRequest(`comments/${comment.id}`, { method: 'DELETE' });
    } catch (error) {
      errorText.textContent = error.message;
      if (error.status === 401 || error.status === 403) await readSession({ fresh: true }).catch(() => {});
      return;
    } finally {
      mutationPending = false;
      if (button) button.disabled = false;
    }
    comment.deleted = true;
    render();
    const refreshed = await load(true, Math.max(pagesRead, 1), false, false);
    status.textContent = refreshed ? '留言已删除。' : '已删除，但暂时无法更新留言列表。';
    restoreEntry(comment.id);
  }

  rootForm.addEventListener('submit', event => {
    event.preventDefault();
    void publish(rootForm, rootBody, rootError);
  });
  more.addEventListener('click', () => {
    if (mutationPending) return;
    void load(reloadNeeded, reloadNeeded ? Math.max(pagesRead, 1) : 1, true);
  });
  watchSession(next => {
    const changed = user?.id !== next?.id || user?.role !== next?.role;
    const wasEditing = !next && reply?.form.contains(document.activeElement);
    const editingId = reply?.id;
    user = next;
    rootForm.hidden = !user;
    gate.hidden = Boolean(user);
    if (changed) {
      if (!user) closeReply(false);
      render();
      if (wasEditing) restoreEntry(editingId);
    }
  });
  void load(true);
}
