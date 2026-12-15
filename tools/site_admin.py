"""Admin HTML and form actions; the portal verifies the session, role and CSRF."""

import re
import sqlite3
import time
from datetime import datetime
from html import escape
from pathlib import Path
from urllib.parse import urlencode, urlsplit

import site_auth
import site_comments
import site_store
import tv_policy


_TEMPLATE = Path(__file__).resolve().parents[1] / 'apps/portal/admin-home.html'
_SECTIONS = {'users': '用户管理', 'comments': '评论管理', 'tools': '工具管理', 'aihot': 'AIHOT 管理', 'tv-sources': 'TV 源管理'}
_USER_STATUS = {'active': '正常', 'disabled': '已停用'}
_TOOL_STATUS = {'published': '已上架', 'draft': '未上架'}
_ICON_NAMES = ('calendar', 'calculator', 'clock', 'link', 'tool')
_OPEN_MODES = {'window': '在新窗口打开', 'embed': '允许在目录内打开'}
_TOOL_COLUMNS = 'id, name, description, icon, link, open_mode, status, sort_order, builtin'
_ID_LIMIT = (1 << 63) - 1
_PAGE_SIZE = 25


def published_tools(db) -> list[dict]:
    """Return published catalog entries in display order, including built-in tools."""
    with site_store.connect(db) as conn:
        return [dict(row) for row in conn.execute('''
            SELECT id, name, description, icon, link, open_mode, status, sort_order, builtin
            FROM tools WHERE status = ? ORDER BY sort_order, id
        ''', ('published',))]


def _text(value):
    return escape(str(value), quote=True)


def _external_url(value):
    if not isinstance(value, str) or not 1 <= len(value) <= 2048 or not re.match(r'https?://', value, re.I):
        return None
    if any(c.isspace() or c == '\\' or ord(c) < 32 or ord(c) == 127 for c in value):
        return None
    try:
        url = urlsplit(value)
        url.port  # Check the syntax and range when a port is provided.
        if (url.hostname and not any(c in '<>^|%#?@' for c in url.hostname)
                and url.username is None and url.password is None):
            return value
    except ValueError:
        pass
    return None


def _when(value):
    if value is None:
        return '—'
    try:
        return datetime.fromtimestamp(value).strftime('%Y-%m-%d %H:%M')
    except (OverflowError, OSError, ValueError):
        return '—'


def _csrf(csrf):
    return f'<input type="hidden" name="csrf" value="{_text(csrf)}">'


def _form(path, csrf, content):
    return f'<form method="post" action="{path}">{_csrf(csrf)}{content}</form>'


def _button(title, style='secondary', disabled=False):
    return f'<button type="submit" class="{style}"{" disabled" if disabled else ""}>{title}</button>'


def _hidden(name, value):
    return f'<input type="hidden" name="{name}" value="{_text(value)}">'


def _disclosure(title, form, create=False):
    cls = 'admin-details admin-create' if create else 'admin-details'
    return f'<details class="{cls}"><summary>{title}</summary>{form}</details>'


def _options(choices, current):
    return ''.join(f'<option value="{key}"{" selected" if key == current else ""}>{label}</option>'
                   for key, label in choices.items())


def _filter(base, q, status, choices, label):
    return f'''<form action="{base}" method="get" class="admin-filter" role="search">
        <label class="field">{label}<input type="search" name="q" value="{_text(q)}" maxlength="100"></label>
        <label class="field">状态<select name="status">{_options({'': '全部', **choices}, status)}</select></label>
        {_button('筛选')}
    </form>'''


def _paging(base, index, more, q, status, extra=None):
    links = []
    params = {k: v for k, v in {'q': q, 'status': status, **(extra or {})}.items() if v}
    for label, num, show in [('上一页', index - 1, index > 1), ('下一页', index + 1, more)]:
        if show:
            url = _text(f'{base}?{urlencode(dict(params, page=num))}')
            links.append(f'<a href="{url}">{label}</a>')
    return f'<nav class="pager" aria-label="分页">{"".join(links)}<span>第 {index} 页</span></nav>' if links else ''


def _table(rows, labels, empty, table_class=''):
    if not rows:
        return f'<p class="empty-state">{empty}</p>'
    headers = ''.join(f'<th scope="col">{label}</th>' for label in labels)
    cls = f'admin-table {table_class}'.strip()
    return (f'<div class="admin-table-wrap" tabindex="0" role="region" aria-labelledby="section-title">'
            f'<table class="{cls}"><thead><tr>{headers}</tr></thead><tbody>{"".join(rows)}</tbody>'
            '</table></div>')


def _query(query, statuses):
    q = query.get('q', '')[:100].strip()
    status = query.get('status', '')
    raw_page = query.get('page', '')
    index = max(1, int(raw_page)) if re.fullmatch(r'[0-9]{1,6}', raw_page) else 1
    return q, status if status in statuses else '', index


def _user_row(row, actor_id, csrf):
    path = f'/api/admin/users/{row["id"]}'
    name_locked = row['role'] == 'admin'
    protected = name_locked or row['id'] == actor_id
    username = _text(row['username'])
    nickname = _text(row['nickname'])
    name_control = (f'<input value="{username}" readonly>' if name_locked else
                    f'<input name="username" value="{username}" required minlength="3" maxlength="20" autocapitalize="none" spellcheck="false">')
    edit = _disclosure('编辑用户', _form(f'{path}/edit', csrf, f'''
        <div class="edit-fields">
          <label class="field">账号名{name_control}</label>
          <label class="field">昵称<input name="nickname" value="{nickname}" required maxlength="20"></label>
        </div>{_button('保存修改', 'primary')}
    '''))
    password = _disclosure('重设密码', _form(f'{path}/password', csrf, f'''
        <label class="field">新密码<input type="password" name="password" required minlength="6" maxlength="128" autocomplete="new-password"></label>
        <p class="record-label">保存后，该用户需要用新密码重新登录。</p>{_button('保存新密码', 'primary')}
    '''))
    actions = [edit, password]
    if not protected:
        enable = row['status'] == 'disabled'
        actions.append(_form(f'{path}/status', csrf, _hidden('status', 'active' if enable else 'disabled')
                             + _button('启用账号' if enable else '停用账号', 'secondary' if enable else 'danger')))
        actions.append(_disclosure('删除账号', _form(f'{path}/delete', csrf, f'''
            <p>删除后无法恢复。默认保留此账号发布的评论。</p>
            <label class="confirm"><input type="checkbox" name="delete_comments" value="1">同时删除该账号的评论</label>
            <label class="confirm"><input type="checkbox" name="confirm" value="1" required>确认删除账号</label>
            {_button('永久删除账号', 'danger')}
        ''')))
    role = '管理员' if name_locked else '用户'
    status = _USER_STATUS[row['status']]
    if row['needs_password_reset']:
        status += '，待重设密码'
    return f'''<tr>
        <th scope="row">{username}</th><td>{nickname}</td><td>{role}</td><td>{status}</td>
        <td>{_when(row['created_at'])}</td><td>{_when(row['last_login_at'])}</td>
        <td><div class="record-forms">{''.join(actions)}</div></td>
    </tr>'''


_LOG_RANGES = {'': '全部时间', '60': '最近 60 天', '30': '最近 30 天', '7': '最近 7 天'}


def _device_summary(ua):
    if not ua:
        return '—'
    browser = '浏览器'
    if 'Edg/' in ua:
        browser = 'Edge'
    elif 'Chrome/' in ua and 'Chromium/' not in ua:
        browser = 'Chrome'
    elif 'Firefox/' in ua:
        browser = 'Firefox'
    elif 'Safari/' in ua:
        browser = 'Safari'
    os_name = ''
    if 'iPhone' in ua:
        os_name = 'iPhone'
    elif 'iPad' in ua:
        os_name = 'iPad'
    elif 'Android' in ua:
        os_name = 'Android'
    elif 'Windows' in ua:
        os_name = 'Windows'
    elif 'Macintosh' in ua or 'Mac OS X' in ua:
        os_name = 'macOS'
    elif 'Linux' in ua:
        os_name = 'Linux'
    return f'{browser} · {os_name}' if os_name else browser


def _user_subtabs(current):
    list_sel = 'true' if current == 'list' else 'false'
    logs_sel = 'true' if current == 'logs' else 'false'
    return (f'<nav class="user-subtabs" aria-label="用户管理视图">'
            f'<a href="/admin/users/" aria-current="{"page" if current == "list" else "false"}" data-selected="{list_sel}">用户列表</a>'
            f'<a href="/admin/users/?view=logs" aria-current="{"page" if current == "logs" else "false"}" data-selected="{logs_sel}">登录日志</a>'
            f'</nav>')


def _login_log_row(row):
    ua = row['user_agent'] or ''
    device = _text(_device_summary(ua))
    ua_title = f' title="{_text(ua)}"' if ua else ''
    return f'''<tr>
        <th scope="row">{_text(row['username'])}</th>
        <td>{_text(row['nickname'])}</td>
        <td class="mono">{_text(row['ip'])}</td>
        <td{ua_title}>{device}</td>
        <td>{_when(row['created_at'])}</td>
    </tr>'''


def _login_logs(db, query):
    base = '/admin/users/'
    q = query.get('q', '')[:100].strip()
    days = query.get('days', '')
    if days not in _LOG_RANGES:
        days = ''
    raw_page = query.get('page', '')
    index = max(1, int(raw_page)) if re.fullmatch(r'[0-9]{1,6}', raw_page) else 1
    cutoff = int(time.time()) - int(days) * 86400 if days else 0
    where = '''
        l.created_at >= ?
        AND (? = '' OR instr(lower(l.username), lower(?)) > 0
             OR instr(lower(COALESCE(u.nickname, l.nickname)), lower(?)) > 0
             OR instr(lower(l.ip), lower(?)) > 0)
    '''
    params = (cutoff, q, q, q, q)
    with site_store.connect(db) as conn:
        stats_rows = conn.execute(f'''
            SELECT l.username, COUNT(*) AS cnt
            FROM login_logs AS l LEFT JOIN users AS u ON u.id = l.user_id
            WHERE {where}
            GROUP BY l.username
            ORDER BY cnt DESC, l.username ASC
        ''', params).fetchall()
        rows = conn.execute(f'''
            SELECT l.id, l.username, COALESCE(u.nickname, l.nickname) AS nickname,
                   l.ip, l.user_agent, l.created_at
            FROM login_logs AS l LEFT JOIN users AS u ON u.id = l.user_id
            WHERE {where}
            ORDER BY l.created_at DESC, l.id DESC
            LIMIT ? OFFSET ?
        ''', (*params, _PAGE_SIZE + 1, (index - 1) * _PAGE_SIZE)).fetchall()

    total_count = sum(r['cnt'] for r in stats_rows)
    filter_form = f'''<form action="{base}" method="get" class="admin-filter" role="search">
        {_hidden('view', 'logs')}
        <label class="field">账号名 / 昵称 / IP<input type="search" name="q" value="{_text(q)}" maxlength="100"></label>
        <label class="field">时间范围<select name="days">{_options(_LOG_RANGES, days)}</select></label>
        {_button('查询')}
    </form>'''

    pills = ''.join(
        f'<a class="stat-pill" href="{_text(base + "?" + urlencode({k: v for k, v in {"view": "logs", "q": r["username"], "days": days}.items() if v}))}">'
        f'{_text(r["username"])} <span>({r["cnt"]}次)</span></a>'
        for r in stats_rows
    )
    clear_link = f'<a class="clear-filter" href="/admin/users/?view=logs">清空</a>' if (q or days) else ''
    stats_bar = (f'<div class="login-stats">'
                 f'<span class="record-label">当前范围登录统计：</span>'
                 f'<strong>共 {total_count} 次</strong>'
                 f'{pills}{clear_link}</div>')

    empty = ('还没有登录记录。' if total_count == 0 and not q and not days else
             '没有符合条件的登录记录 <a class="clear-filter" href="/admin/users/?view=logs">清空查询</a>')
    return (_user_subtabs('logs')
            + '<p class="record-label">仅记录登录成功及每日首次免密访问 · 全量保存历史记录</p>'
            + filter_form
            + stats_bar
            + _table([_login_log_row(row) for row in rows[:_PAGE_SIZE]],
                     ('账号名', '昵称', 'IP 地址', '设备 / 浏览器', '登录时间'),
                     empty, table_class='admin-table-logs')
            + _paging(base, index, len(rows) > _PAGE_SIZE, q, '', extra={'view': 'logs', 'days': days}))


def _users(db, query, actor_id, csrf):
    if query.get('view') == 'logs':
        return _login_logs(db, query)
    base = '/admin/users/'
    q, status, index = _query(query, _USER_STATUS)
    with site_store.connect(db) as conn:
        rows = conn.execute('''
            SELECT id, username, nickname, role, status, created_at, last_login_at, needs_password_reset
            FROM users
            WHERE (? = '' OR instr(lower(username), lower(?)) > 0 OR instr(lower(nickname), lower(?)) > 0)
            AND (? = '' OR status = ?)
            ORDER BY id DESC LIMIT ? OFFSET ?
        ''', (q, q, q, status, status, _PAGE_SIZE + 1, (index - 1) * _PAGE_SIZE)).fetchall()
    return (_user_subtabs('list')
            + _filter(base, q, status, _USER_STATUS, '账号名或昵称')
            + _table([_user_row(row, actor_id, csrf) for row in rows[:_PAGE_SIZE]],
                     ('账号名', '昵称', '角色', '状态', '注册时间', '最近登录', '操作'), '没有符合条件的用户。')
            + _paging(base, index, len(rows) > _PAGE_SIZE, q, status))


def _comment_row(row, csrf):
    path = f'/api/admin/comments/{row["id"]}'
    who = _text(row['nickname'] or '已注销用户')
    kind = f'回复（主题 #{row["root_id"]}）' if row['root_id'] is not None else '留言'
    deleted = row['deleted_at'] is not None
    actions = ''
    if not deleted:
        reply = _disclosure('回复', _form(f'{path}/reply', csrf, f'''
            <label class="field">回复内容<textarea name="body" rows="3" maxlength="500" required></textarea></label>
            {_button('发布回复', 'primary')}
        '''))
        delete = _disclosure('删除评论', _form(f'{path}/delete', csrf, f'''
            <label class="confirm"><input type="checkbox" name="confirm" value="1" required>确认删除此评论</label>
            {_button('删除评论', 'danger')}
        '''))
        actions = f'<div class="record-forms">{reply}{delete}</div>'
    return f'''<tr>
        <th scope="row">#{row['id']}</th><td>{who}</td><td>{'已删除' if deleted else kind}</td>
        <td><p class="comment-body">{'此评论已删除。' if deleted else _text(row['body'])}</p></td>
        <td>{_when(row['created_at'])}</td><td>{actions}</td>
    </tr>'''


def _comments(db, query, csrf):
    choices = {'visible': '可见', 'deleted': '已删除'}
    base = '/admin/comments/'
    q, status, index = _query(query, choices)
    with site_store.connect(db) as conn:
        total = conn.execute('SELECT COUNT(*) FROM comments').fetchone()[0]
        rows = conn.execute('''
            SELECT c.id, c.root_id, c.body, c.created_at, c.deleted_at, u.nickname
            FROM comments AS c LEFT JOIN users AS u ON u.id = c.author_id
            WHERE (? = '' OR instr(lower(c.body), lower(?)) > 0 OR instr(lower(u.nickname), lower(?)) > 0
                   OR instr(lower(u.username), lower(?)) > 0)
            AND (? = '' OR (c.deleted_at IS NULL AND ? = 'visible') OR (c.deleted_at IS NOT NULL AND ? = 'deleted'))
            ORDER BY c.created_at DESC, c.id DESC LIMIT ? OFFSET ?
        ''', (q, q, q, q, status, status, status, _PAGE_SIZE + 1, (index - 1) * _PAGE_SIZE)).fetchall()
    empty = ('还没有留言' if total == 0 else
             '没有符合条件的留言 <a class="clear-filter" href="/admin/comments/">清除筛选</a>')
    return (_filter(base, q, status, choices, '评论内容、账号名或昵称')
            + _table([_comment_row(row, csrf) for row in rows[:_PAGE_SIZE]],
                     ('编号', '作者', '类型', '内容', '发布时间', '操作'), empty)
            + _paging(base, index, len(rows) > _PAGE_SIZE, q, status))


def _tool_fields(row):
    tool = dict(row) if row is not None else {}
    name = _text(tool.get('name', ''))
    icon = _text(tool.get('icon', ''))
    description = _text(tool.get('description', ''))
    link = _text(tool.get('link', ''))
    link_attrs = 'readonly' if tool.get('builtin') else 'required maxlength="2048" placeholder="https://"'
    mode = (_options(_OPEN_MODES, tool.get('open_mode', 'window')) if not tool.get('builtin') else None)
    mode_control = (f'<label class="field">打开方式<select name="open_mode">{mode}</select></label>' if mode else
                    '<p class="record-label">内置工具在小站内直接打开。</p>')
    status = '' if row is not None else f'<label class="field">状态<select name="status">{_options(_TOOL_STATUS, "draft")}</select></label>'
    return f'''<div class="edit-fields">
        <label class="field">名称<input name="name" value="{name}" required maxlength="60"></label>
        <label class="field">图标<input name="icon" value="{icon}" list="tool-icon-names" maxlength="2048" aria-describedby="tool-icon-help" placeholder="calendar"></label>
        <label class="field full-field">简介<textarea name="description" maxlength="240" rows="2">{description}</textarea></label>
        <label class="field full-field">链接<input name="link" value="{link}" {link_attrs}></label>
        {mode_control}
        {status}
    </div>'''


def _tool_row(row, csrf, first, last):
    path = f'/api/admin/tools/{row["id"]}'
    edit = _disclosure('编辑工具', _form(f'{path}/edit', csrf, _tool_fields(row) + _button('保存修改', 'primary')))
    published = row['status'] == 'published'
    status = _form(f'{path}/status', csrf, _hidden('status', 'draft' if published else 'published')
                   + _button('下架' if published else '上架'))
    move = ''.join(_form(f'{path}/move', csrf, _hidden('direction', direction) + _button(label, disabled=disabled))
                   for direction, label, disabled in [('up', '上移', first), ('down', '下移', last)])
    delete = '' if row['builtin'] else _disclosure('删除工具', _form(f'{path}/delete', csrf, f'''
        <label class="confirm"><input type="checkbox" name="confirm" value="1" required>确认永久删除此工具</label>
        {_button('删除工具', 'danger')}
    '''))
    label = '内置 / ' if row['builtin'] else ''
    return f'''<tr>
        <th scope="row">{_text(row['name'])}</th>
        <td><p class="comment-body">{_text(row['description'])}</p><p class="record-label">{_text(row['link'])}</p></td>
        <td>{label}{_TOOL_STATUS[row['status']]}</td>
        <td><div class="record-forms">{edit}{status}{move}{delete}</div></td>
    </tr>'''


def _tools(db, csrf):
    with site_store.connect(db) as conn:
        rows = conn.execute(f'SELECT {_TOOL_COLUMNS} FROM tools ORDER BY sort_order, id').fetchall()
    create = _disclosure('新增工具', _form('/api/admin/tools/create', csrf, _tool_fields(None)
                                         + _button('新增工具', 'primary')), True)
    names = ''.join(f'<option value="{name}"></option>' for name in _ICON_NAMES)
    icon_help = (f'<p id="tool-icon-help" class="record-label icon-help">图标可用线形图标名称（{"、".join(_ICON_NAMES)}），'
                 '或 HTTP(S) 图片地址。留空使用默认图标。</p>')
    return (f'<datalist id="tool-icon-names">{names}</datalist>' + icon_help + create
            + _table([_tool_row(row, csrf, i == 0, i == len(rows) - 1) for i, row in enumerate(rows)],
                     ('名称', '简介与链接', '状态', '操作'), '目录里还没有工具。'))


def _aihot_item(value):
    url = _external_url(value)
    if url:
        return f'<a href="{_text(url)}" target="_blank" rel="noopener noreferrer">AI 日报 ↗</a>'
    return ('<details class="unconfigured"><summary>AI 日报 ↗</summary>'
            '<p>AIHOT 后台地址未配置</p></details>')


def _aihot(value):
    url = _external_url(value)
    detail = (f'<a class="secondary" href="{_text(url)}" target="_blank" rel="noopener noreferrer">在新窗口打开 AIHOT 管理页</a>'
              if url else '<p>AIHOT 后台地址未配置</p>')
    return f'<div class="aihot-panel">{detail}</div>'


def _tv_vod_row(name='', url='', detail='', adult=False):
    checked = ' checked' if adult else ''
    return f'''<div class="tv-row">
        <input type="text" data-field="name" value="{_text(name)}" placeholder="名称（如 360）" maxlength="100" aria-label="点播源名称">
        <input type="url" data-field="url" value="{_text(url)}" placeholder="接口地址 https://..." maxlength="2048" aria-label="点播源接口地址">
        <input type="url" data-field="extra" value="{_text(detail)}" placeholder="详情地址（可选）" maxlength="2048" aria-label="点播源详情地址">
        <label class="tv-adult-check"><input type="checkbox" data-field="adult"{checked}> 限制级</label>
        <div class="tv-row-actions">
          <button type="button" class="secondary" data-test>测试</button>
          <button type="button" class="danger" data-remove>删除</button>
        </div>
        <span class="tv-row-status" aria-live="polite"></span>
      </div>'''


def _tv_live_row(name='', url='', epg=''):
    return f'''<div class="tv-row">
        <input type="text" data-field="name" value="{_text(name)}" placeholder="名称" maxlength="100" aria-label="直播源名称">
        <input type="url" data-field="url" value="{_text(url)}" placeholder="M3U 地址 https://..." maxlength="2048" aria-label="直播源 M3U 地址">
        <input type="url" data-field="extra" value="{_text(epg)}" placeholder="XMLTV 节目单（可选）" maxlength="2048" aria-label="XMLTV 节目单地址">
        <div class="tv-row-actions">
          <button type="button" class="secondary" data-test>测试</button>
          <button type="button" class="danger" data-remove>删除</button>
        </div>
        <span class="tv-row-status" aria-live="polite"></span>
      </div>'''


def _tv_sub_row(url=''):
    return f'''<div class="tv-row tv-row-sub">
        <input type="url" data-field="url" value="{_text(url)}" placeholder="订阅地址 https://..." maxlength="2048" aria-label="订阅地址">
        <div class="tv-row-actions">
          <button type="button" class="secondary" data-test>测试</button>
          <button type="button" class="danger" data-remove>删除</button>
        </div>
        <span class="tv-row-status" aria-live="polite"></span>
      </div>'''


def _parse_tv_lines(text, kind):
    items = []
    for line in (text or '').splitlines():
        if not line.strip():
            continue
        parts = [part.strip() for part in line.split('|')]
        if kind == 'subscription':
            items.append({'url': parts[0]})
        elif kind == 'vod':
            items.append({'name': parts[0], 'url': parts[1] if len(parts) > 1 else '',
                          'extra': parts[2] if len(parts) > 2 else '',
                          'adult': len(parts) > 3 and parts[3] == '限制级'})
        else:
            items.append({'name': parts[0], 'url': parts[1] if len(parts) > 1 else '',
                          'extra': parts[2] if len(parts) > 2 else ''})
    return items


def _tv_sources(db, csrf, fields):
    config = tv_policy.load(db)
    policy = config or tv_policy.EMPTY
    active = tv_policy.public(config)
    if fields is None:
        fields = {
            'vod': tv_policy.rows_text(policy['vod'], 'detail'),
            'live': tv_policy.rows_text(policy['live'], 'epg'),
            'subscriptions': '\n'.join(sub['url'] for sub in policy['subscriptions']),
            'downloadProxy': '1' if policy['downloadProxy'] else '',
        }
    vod_rows = ''.join(_tv_vod_row(r['name'], r['url'], r['extra'], r['adult'])
                       for r in _parse_tv_lines(fields.get('vod', ''), 'vod'))
    live_rows = ''.join(_tv_live_row(r['name'], r['url'], r['extra'])
                        for r in _parse_tv_lines(fields.get('live', ''), 'live'))
    sub_rows = ''.join(_tv_sub_row(r['url'])
                       for r in _parse_tv_lines(fields.get('subscriptions', ''), 'subscription'))
    summary = (f"已共享 {len(active['vod'])} 个点播源、{len(active['live'])} 个直播源。"
               if config is not None else '尚未发布后台配置。首次保存将替换 TV 部署默认源；留空则不提供该类源。')
    checked = ' checked' if fields.get('downloadProxy') == '1' else ''
    return f"""<p class="muted">{summary} 旧浏览器中的个人源不会自动发布。</p>
    <form class="tv-policy-form" method="post" action="/api/admin/tv-sources/save">
      {_csrf(csrf)}
      <fieldset><legend>点播源</legend>
        <p class="muted">每行一个点播源，可单独点击「测试」检查连通性。与订阅合计最多 50 个点播源。</p>
        <div class="tv-rows" data-kind="vod">{vod_rows}</div>
        <button type="button" class="secondary tv-add-btn" data-add-row="vod">+ 添加点播源</button>
        <textarea name="vod" hidden>{_text(fields.get('vod', ''))}</textarea>
      </fieldset>
      <fieldset><legend>直播源</legend>
        <p class="muted">每行一个直播源（M3U），可单独点击「测试」检查频道列表是否可读。</p>
        <div class="tv-rows" data-kind="live">{live_rows}</div>
        <button type="button" class="secondary tv-add-btn" data-add-row="live">+ 添加直播源</button>
        <textarea name="live" hidden>{_text(fields.get('live', ''))}</textarea>
      </fieldset>
      <fieldset><legend>数据源订阅</legend>
        <p class="muted">每行一个 LibreTV 或 TVBox 订阅地址，最多 3 条，可单独点击「测试」检查订阅是否有效。</p>
        <div class="tv-rows" data-kind="subscription">{sub_rows}</div>
        <button type="button" class="secondary tv-add-btn" data-add-row="subscription">+ 添加订阅</button>
        <textarea name="subscriptions" hidden>{_text(fields.get('subscriptions', ''))}</textarea>
        <label><input type="checkbox" name="refresh" value="1"> 保存时重新同步已有订阅</label>
        <p class="muted">新地址在保存时同步；已有订阅保留上次成功的内容。同步失败不会覆盖已发布的配置。</p>
      </fieldset>
      <fieldset><legend>下载设置</legend>
        <label><input type="checkbox" name="downloadProxy" value="1"{checked}> 经服务器中转下载</label>
        <p class="muted">默认关闭。开启后，新任务的整集流量由服务器中转；用户仍在本机保存文件。</p>
      </fieldset>
      <div>{_button('保存并发布', 'primary')}</div>
    </form>
    <script src="/ui/admin-tv-sources.js" defer></script>"""


def page(db, section, query, user, csrf, aihot_url, notice='', *, tv_fields=None) -> str:
    """Render a server-side admin page; user is the authenticated administrator."""
    section = section.strip('/') if section else 'users'
    if section not in _SECTIONS:
        raise ValueError('没有找到该后台板块。')
    if section == 'users':
        content = _users(db, query, user['id'], csrf)
    elif section == 'comments':
        content = _comments(db, query, csrf)
    elif section == 'tools':
        content = _tools(db, csrf)
    elif section == 'tv-sources':
        content = _tv_sources(db, csrf, tv_fields)
        if query.get('saved') == '1':
            notice = 'TV 设置已保存并发布。'
    else:
        content = _aihot(aihot_url)
    current = ' aria-current="page"'
    links = ''.join(f'<a href="/admin/{key}/"{current if key == section else ""}>{label}</a>'
                    for key, label in _SECTIONS.items() if key not in ('aihot', 'tv-sources')) + _aihot_item(aihot_url)
    links += f'<a href="/admin/tv-sources/"{current if section == "tv-sources" else ""}>TV 源管理</a>'
    replacements = {'section-title': _SECTIONS[section], 'identity': _text(user['nickname']), 'csrf': _csrf(csrf),
                    'sections': links, 'notice': f'<p class="notice" role="status">{_text(notice)}</p>' if notice else '',
                    'content': content}
    return re.sub(r'<!--([a-z-]+)-->', lambda match: replacements[match[1]], _TEMPLATE.read_text(encoding='utf-8'))


def _revoke(conn, user_id):
    conn.execute('UPDATE users SET session_version = session_version + 1 WHERE id = ?', (user_id,))
    conn.execute('DELETE FROM sessions WHERE user_id = ?', (user_id,))


def _change_user(db, user_id, action, fields, actor_id):
    # Password hashing need not hold a SQLite write lock.
    verifier = site_auth.hash_password(fields.get('password')) if action == 'password' else None
    with site_store.connect(db) as conn:
        conn.execute('BEGIN IMMEDIATE')
        row = conn.execute('SELECT username, role, status FROM users WHERE id = ?', (user_id,)).fetchone()
        if row is None:
            raise ValueError('没有找到此用户。')
        protected = row['role'] == 'admin' or user_id == actor_id
        if action == 'edit':
            name = site_auth.normalize_username(fields.get('username', row['username']))
            nickname = site_auth.nickname(fields.get('nickname', ''))
            if row['role'] == 'admin' and name != row['username']:
                raise ValueError('不能修改管理员的账号名。')
            if row['role'] != 'admin' and name == 'admin':
                raise ValueError('admin 为保留账号名。')
            try:
                conn.execute('UPDATE users SET username = ?, nickname = ? WHERE id = ?', (name, nickname, user_id))
            except sqlite3.IntegrityError:
                raise ValueError('账号名已被使用，请换一个名称。') from None
            if name != row['username']:
                _revoke(conn, user_id)
        elif action == 'password':
            conn.execute('UPDATE users SET password_hash = ?, needs_password_reset = 0 WHERE id = ?', (verifier, user_id))
            _revoke(conn, user_id)
        elif action == 'status':
            status = fields.get('status')
            if status not in _USER_STATUS:
                raise ValueError('无效的账号状态。')
            if protected and status == 'disabled':
                raise ValueError('不能停用管理员账号。')
            if status != row['status']:
                conn.execute('UPDATE users SET status = ? WHERE id = ?', (status, user_id))
                _revoke(conn, user_id)
        elif action == 'delete':
            if protected:
                raise ValueError('不能删除管理员账号。')
            if fields.get('delete_comments') == '1':
                site_comments.delete_authored(conn, user_id)
            _revoke(conn, user_id)
            conn.execute('DELETE FROM users WHERE id = ?', (user_id,))


def _bounded(fields, key, label, limit, *, default='', required=False, multiline=False):
    value = fields.get(key, default)
    allowed = '\r\n\t' if multiline else ''
    if (not isinstance(value, str) or len(value) > limit
            or any((ord(c) < 32 or ord(c) == 127 or 0xD800 <= ord(c) <= 0xDFFF) and c not in allowed for c in value)
            or (required and not value.strip())):
        raise ValueError(f'{label}格式不正确，请输入不超过 {limit} 个字符的文本。')
    return value.strip()


def _tool_values(fields, row=None):
    defaults = dict(row) if row is not None else {}
    name = _bounded(fields, 'name', '工具名称', 60, default=defaults.get('name', ''), required=True)
    description = _bounded(fields, 'description', '简介', 240, default=defaults.get('description', ''), multiline=True)
    icon = _bounded(fields, 'icon', '图标', 2048, default=defaults.get('icon', ''))
    if icon and icon not in _ICON_NAMES and not _external_url(icon):
        raise ValueError('图标须为支持的线形图标名称，或有效的 HTTP(S) 图片地址。')
    link = fields.get('link', defaults.get('link', ''))
    if defaults.get('builtin'):
        if link != '/tools/date/':
            raise ValueError('不能修改内置工具的链接。')
    elif not _external_url(link):
        raise ValueError('工具链接须为有效的 HTTP 或 HTTPS 地址。')
    mode = fields.get('open_mode', defaults.get('open_mode', 'window'))
    if mode not in _OPEN_MODES:
        raise ValueError('无效的工具打开方式。')
    return name, description, icon, link, mode


def _tool_status(fields, default=None):
    status = fields.get('status', default)
    if status not in _TOOL_STATUS:
        raise ValueError('无效的工具状态。')
    return status


def _move(conn, tool_id, direction):
    if direction not in ('up', 'down'):
        raise ValueError('请选择上移或下移。')
    ids = [row['id'] for row in conn.execute('SELECT id FROM tools ORDER BY sort_order, id')]
    index = ids.index(tool_id)
    neighbor = index + (-1 if direction == 'up' else 1)
    if 0 <= neighbor < len(ids):
        ids[index], ids[neighbor] = ids[neighbor], ids[index]
        # Consecutive positions also handle tools that previously had tied sort orders.
        conn.executemany('UPDATE tools SET sort_order = ? WHERE id = ?', enumerate(ids))


def _change_tool(db, tool_id, action, fields):
    with site_store.connect(db) as conn:
        conn.execute('BEGIN IMMEDIATE')
        if action == 'create':
            values = _tool_values(fields)
            status = _tool_status(fields, 'draft')
            conn.execute('''
                INSERT INTO tools (name, description, icon, link, open_mode, status, sort_order)
                VALUES (?, ?, ?, ?, ?, ?, (SELECT COALESCE(MAX(sort_order), -1) + 1 FROM tools))
            ''', (*values, status))
            return
        row = conn.execute(f'SELECT {_TOOL_COLUMNS} FROM tools WHERE id = ?', (tool_id,)).fetchone()
        if row is None:
            raise ValueError('没有找到此工具。')
        if action == 'edit':
            conn.execute('UPDATE tools SET name = ?, description = ?, icon = ?, link = ?, open_mode = ? WHERE id = ?',
                         (*_tool_values(fields, row), tool_id))
        elif action == 'status':
            conn.execute('UPDATE tools SET status = ? WHERE id = ?', (_tool_status(fields), tool_id))
        elif action == 'move':
            _move(conn, tool_id, fields.get('direction'))
        elif action == 'delete':
            if row['builtin']:
                raise ValueError('不能删除内置工具。')
            conn.execute('DELETE FROM tools WHERE id = ?', (tool_id,))


def mutate(db, path, fields, user) -> None:
    """Dispatch an authenticated, CSRF-verified URL-encoded admin mutation."""
    if path == '/api/admin/tools/create':
        _change_tool(db, None, 'create', fields)
        return
    match = re.fullmatch(r'/api/admin/(users|comments|tools)/([1-9][0-9]{0,18})/([a-z]+)', path)
    if match is None:
        raise ValueError('无效的管理操作。')
    group, raw_id, action = match.groups()
    item_id = int(raw_id)
    actions = {'users': {'edit', 'password', 'status', 'delete'}, 'comments': {'reply', 'delete'},
               'tools': {'edit', 'status', 'move', 'delete'}}
    if item_id > _ID_LIMIT or action not in actions[group]:
        raise ValueError('无效的管理操作。')
    if action == 'delete' and fields.get('confirm') != '1':
        raise ValueError('请先确认删除。')
    if group == 'users':
        _change_user(db, item_id, action, fields, user['id'])
    elif group == 'tools':
        _change_tool(db, item_id, action, fields)
    elif action == 'reply':
        site_comments.add_comment(db, user['id'], fields.get('body', ''), reply_to_id=item_id)
    else:
        site_comments.delete_comment(db, item_id, user['id'], admin=True)
