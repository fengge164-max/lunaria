(() => {
  const form = document.querySelector('.tv-policy-form');
  if (!form) return;

  const csrfInput = form.querySelector('input[name="csrf"]');

  function syncField(kind) {
    const list = form.querySelector(`.tv-rows[data-kind="${kind}"]`);
    const textarea = form.querySelector(`textarea[name="${kind}"]`);
    if (!list || !textarea) return;
    const lines = [];
    list.querySelectorAll('.tv-row').forEach((row) => {
      if (kind === 'subscription') {
        const url = (row.querySelector('[data-field="url"]')?.value || '').trim();
        if (url) lines.push(url);
        return;
      }
      const name = (row.querySelector('[data-field="name"]')?.value || '').trim();
      const url = (row.querySelector('[data-field="url"]')?.value || '').trim();
      const extra = (row.querySelector('[data-field="extra"]')?.value || '').trim();
      const adult = row.querySelector('[data-field="adult"]')?.checked;
      if (!name && !url && !extra && !adult) return;
      const parts = [name, url];
      if (extra || adult) parts.push(extra);
      if (kind === 'vod' && adult) parts.push('限制级');
      lines.push(parts.join(' | '));
    });
    textarea.value = lines.join('\n');
  }

  function syncAll() {
    syncField('vod');
    syncField('live');
    syncField('subscription');
  }

  function rowTemplate(kind) {
    const row = document.createElement('div');
    row.className = 'tv-row';
    if (kind === 'vod') {
      row.innerHTML = `
        <input type="text" data-field="name" placeholder="名称（如 360）" maxlength="100" aria-label="点播源名称">
        <input type="url" data-field="url" placeholder="接口地址 https://..." maxlength="2048" aria-label="点播源接口地址">
        <input type="url" data-field="extra" placeholder="详情地址（可选）" maxlength="2048" aria-label="点播源详情地址">
        <label class="tv-adult-check"><input type="checkbox" data-field="adult"> 限制级</label>
        <div class="tv-row-actions">
          <button type="button" class="secondary" data-test>测试</button>
          <button type="button" class="danger" data-remove>删除</button>
        </div>
        <span class="tv-row-status" aria-live="polite"></span>`;
    } else if (kind === 'live') {
      row.innerHTML = `
        <input type="text" data-field="name" placeholder="名称" maxlength="100" aria-label="直播源名称">
        <input type="url" data-field="url" placeholder="M3U 地址 https://..." maxlength="2048" aria-label="直播源 M3U 地址">
        <input type="url" data-field="extra" placeholder="XMLTV 节目单（可选）" maxlength="2048" aria-label="XMLTV 节目单地址">
        <div class="tv-row-actions">
          <button type="button" class="secondary" data-test>测试</button>
          <button type="button" class="danger" data-remove>删除</button>
        </div>
        <span class="tv-row-status" aria-live="polite"></span>`;
    } else {
      row.innerHTML = `
        <input type="url" data-field="url" placeholder="订阅地址 https://..." maxlength="2048" aria-label="订阅地址">
        <div class="tv-row-actions">
          <button type="button" class="secondary" data-test>测试</button>
          <button type="button" class="danger" data-remove>删除</button>
        </div>
        <span class="tv-row-status" aria-live="polite"></span>`;
    }
    return row;
  }

  async function runTest(row, kind, button) {
    const url = (row.querySelector('[data-field="url"]')?.value || '').trim();
    const statusEl = row.querySelector('.tv-row-status');
    if (!url) {
      statusEl.className = 'tv-row-status tv-fail';
      statusEl.textContent = '请先填写地址';
      return;
    }
    button.disabled = true;
    statusEl.className = 'tv-row-status record-label';
    statusEl.textContent = '测试中…';
    try {
      const res = await fetch('/api/admin/tv-sources/test-one', {
        method: 'POST',
        headers: {
          'Content-Type': 'application/json',
          'X-CSRF-Token': csrfInput ? csrfInput.value : '',
        },
        body: JSON.stringify({ kind, url }),
      });
      const data = await res.json();
      if (data.ok) {
        const ms = data.ms ? `${data.ms} ms` : '';
        const extra = data.detail || (data.count !== undefined ? `返回 ${data.count} 条` : '');
        statusEl.className = 'tv-row-status tv-ok';
        statusEl.textContent = ['可用', ms, extra].filter(Boolean).join(' · ');
      } else {
        const ms = data.ms ? `${data.ms} ms` : '';
        statusEl.className = 'tv-row-status tv-fail';
        statusEl.textContent = ['不可用', ms, data.error || '请求失败'].filter(Boolean).join(' · ');
      }
    } catch {
      statusEl.className = 'tv-row-status tv-fail';
      statusEl.textContent = '请求失败';
    } finally {
      button.disabled = false;
    }
  }

  form.addEventListener('input', (e) => {
    const list = e.target.closest('.tv-rows');
    if (list) syncField(list.dataset.kind);
  });

  form.addEventListener('change', (e) => {
    const list = e.target.closest('.tv-rows');
    if (list) syncField(list.dataset.kind);
  });

  form.addEventListener('click', (e) => {
    const addBtn = e.target.closest('[data-add-row]');
    if (addBtn) {
      const kind = addBtn.dataset.addRow;
      const list = form.querySelector(`.tv-rows[data-kind="${kind}"]`);
      if (list) {
        const row = rowTemplate(kind);
        list.appendChild(row);
        row.querySelector('input')?.focus();
      }
      return;
    }
    const removeBtn = e.target.closest('[data-remove]');
    if (removeBtn) {
      const row = removeBtn.closest('.tv-row');
      const list = row?.closest('.tv-rows');
      row?.remove();
      if (list) syncField(list.dataset.kind);
      return;
    }
    const testBtn = e.target.closest('[data-test]');
    if (testBtn) {
      const row = testBtn.closest('.tv-row');
      const list = row?.closest('.tv-rows');
      if (row && list) runTest(row, list.dataset.kind, testBtn);
    }
  });

  form.addEventListener('submit', syncAll);
})();
