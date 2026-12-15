(() => {
  const legacyHash = () => {
    if (window.location.hash !== '#date-tool') return false;
    window.location.replace('/tools/date/#date-tool');
    return true;
  };
  if (legacyHash()) return;
  window.addEventListener('hashchange', legacyHash);

  const list = document.getElementById('tools-list');
  const lede = document.getElementById('tools-lede');
  const state = document.getElementById('tools-state');
  const retry = document.getElementById('tools-retry');

  function element(tag, className, text) {
    const node = document.createElement(tag);
    if (className) node.className = className;
    if (text) node.textContent = text;
    return node;
  }

  function destination(link, builtin) {
    if (typeof link !== 'string') return null;
    if (link === '/tools/date/' && builtin) return { href: link, local: true };
    if (!/^https?:\/\//i.test(link) || /[\s\\\u0000-\u001f\u007f]/u.test(link)) return null;
    try {
      const url = new URL(link);
      if ((url.protocol === 'https:' || url.protocol === 'http:') && url.hostname && !url.username && !url.password) {
        return { href: url.href, local: false };
      }
    } catch { /* Invalid URLs are omitted. */ }
    return null;
  }

  const iconPaths = new Map([
    ['calendar', 'M4 5h16v15H4zM8 3v4m8-4v4M4 10h16m-12 5h2m4 0h2'],
    ['calculator', 'M6 3h12v18H6zM9 6h6v4H9zm0 8h1m4 0h1m-6 3h1m4 0h1'],
    ['clock', 'M21 12a9 9 0 1 1-18 0 9 9 0 0 1 18 0ZM12 7v5l3 2'],
    ['link', 'M10 13l4-4m-6 6-1 1a3 3 0 0 1-4-4l4-4a3 3 0 0 1 4 0m2 8a3 3 0 0 0 4 0l4-4a3 3 0 0 0-4-4l-1 1'],
    ['tool', 'M5 7h14v13H5zM9 7V4h6v3M5 12h14m-9 0v2h4v-2'],
  ]);

  function toolIcon(value) {
    const icon = element('span', 'catalog-icon');
    icon.setAttribute('aria-hidden', 'true');
    const svgNS = 'http://www.w3.org/2000/svg';
    const glyph = document.createElementNS(svgNS, 'svg');
    const path = document.createElementNS(svgNS, 'path');
    glyph.setAttribute('viewBox', '0 0 24 24');
    glyph.setAttribute('fill', 'none');
    glyph.setAttribute('stroke', 'currentColor');
    glyph.setAttribute('stroke-width', '1.5');
    glyph.setAttribute('stroke-linecap', 'round');
    glyph.setAttribute('stroke-linejoin', 'round');
    path.setAttribute('d', iconPaths.get(value) || iconPaths.get('tool'));
    glyph.append(path);
    icon.append(glyph);

    const image = destination(value, false);
    if (image) {
      const img = element('img');
      img.alt = '';
      img.loading = 'lazy';
      img.decoding = 'async';
      img.referrerPolicy = 'no-referrer';
      img.className = 'catalog-icon-image';
      img.addEventListener('load', () => {
        glyph.remove();
        img.classList.add('is-loaded');
      }, { once: true });
      icon.append(img);
      img.src = image.href;
    }
    return icon;
  }

  function toolRow(tool) {
    if (!tool || typeof tool.name !== 'string' || !tool.name.trim()) return null;
    if (tool.open_mode !== 'window' && tool.open_mode !== 'embed') return null;
    const target = destination(tool.link, tool.builtin === true || tool.builtin === 1);
    if (!target) return null;

    const row = element('li', 'catalog-entry');
    const head = element('div', 'catalog-entry-head');
    const icon = toolIcon(tool.icon);
    const copy = element('div', 'catalog-copy');
    copy.append(element('h2', '', tool.name));
    if (typeof tool.description === 'string' && tool.description) copy.append(element('p', '', tool.description));

    const action = element('a', 'secondary', target.local ? '打开工具' : '在新窗口打开');
    action.href = target.href;
    action.setAttribute('aria-label', `${action.textContent}：${tool.name}`);
    if (!target.local) {
      action.target = '_blank';
      action.rel = 'noopener noreferrer';
    }
    head.append(icon, copy, action);
    row.append(head);

    if (tool.open_mode === 'embed' && !target.local) {
      const details = element('details', 'catalog-embed');
      const summary = element('summary', '', '在此页使用');
      const hint = element('p', '', '若工具不允许嵌入或未能加载，请用上方链接在新窗口打开。');
      details.append(summary, hint);
      details.addEventListener('toggle', () => {
        if (!details.open || details.querySelector('iframe')) return;
        const frame = element('iframe', 'catalog-frame');
        frame.title = tool.name;
        frame.setAttribute('sandbox', 'allow-scripts allow-forms');
        frame.referrerPolicy = 'no-referrer';
        frame.src = target.href;
        details.append(frame);
      });
      row.append(details);
    }
    return row;
  }

  async function load() {
    retry.hidden = true;
    state.hidden = false;
    state.textContent = '正在加载工具目录…';
    try {
      const response = await fetch('/api/site/tools', { headers: { Accept: 'application/json' } });
      if (!response.ok) throw new Error('Failed to load catalog');
      const { tools } = await response.json();
      if (!Array.isArray(tools)) throw new Error('Invalid catalog');
      const rows = tools.map(toolRow).filter(Boolean);
      list.replaceChildren(...rows);
      list.hidden = rows.length === 0;
      if (lede) lede.hidden = rows.length === 0;
      state.hidden = rows.length > 0;
      state.textContent = rows.length ? '' : '暂无上传工具敬请期待';
    } catch {
      state.textContent = '工具目录暂时无法加载，请重试。';
      retry.hidden = false;
    }
  }

  retry.addEventListener('click', load);
  void load();
})();
