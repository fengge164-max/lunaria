"""电视观看账号。调用方提供私有 JSON 文件路径并负责请求鉴权。"""
import hashlib
import json
import os
import re
import secrets
import tempfile
from contextlib import contextmanager
from html import escape
from pathlib import Path


_NAME = re.compile(r'[a-z0-9][a-z0-9._-]{0,31}')
_HEX32 = re.compile(r'[0-9a-f]{32}')
_HEX64 = re.compile(r'[0-9a-f]{64}')
_POST = '<form method="post" action="/admin/tv-accounts">'


class InvalidStore(OSError):
    def __init__(self):
        super().__init__('电视账号文件异常，未更改任何账号。')


def _unique_object(pairs):
    obj = {}
    for key, value in pairs:
        if key in obj:
            raise InvalidStore()
        obj[key] = value
    return obj


def _read(path):
    if path.is_symlink():
        raise InvalidStore()
    try:
        raw = path.read_bytes()
    except FileNotFoundError:
        return {'version': 1, 'managed': False, 'accounts': {}}
    try:
        state = json.loads(raw.decode('utf-8'), object_pairs_hook=_unique_object)
    except (ValueError, RecursionError):
        raise InvalidStore() from None
    if (not isinstance(state, dict) or state.keys() != {'version', 'managed', 'accounts'}
            or type(state['version']) is not int or state['version'] != 1
            or type(state['managed']) is not bool or not isinstance(state['accounts'], dict)):
        raise InvalidStore()
    for name, row in state['accounts'].items():
        if (not _NAME.fullmatch(name) or name == 'admin' or not isinstance(row, dict)
                or row.keys() != {'salt', 'hash', 'enabled', 'revision'}
                or type(row['enabled']) is not bool):
            raise InvalidStore()
        for key, pattern in (('salt', _HEX32), ('hash', _HEX64), ('revision', _HEX32)):
            if not isinstance(row[key], str) or not pattern.fullmatch(row[key]):
                raise InvalidStore()
    if state['managed'] and not any(row['enabled'] for row in state['accounts'].values()):
        raise InvalidStore()
    return state


@contextmanager
def _locked(path):
    # Always lock the same sibling inode, not the JSON inode replaced on commit.
    path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    lock_path = path.with_name(path.name + '.lock')
    with lock_path.open('a+b') as lock:
        if os.name == 'nt':
            import msvcrt
            lock.seek(0)  # Windows permits locking a byte beyond end-of-file.
            msvcrt.locking(lock.fileno(), msvcrt.LK_LOCK, 1)
            try:
                yield
            finally:
                msvcrt.locking(lock.fileno(), msvcrt.LK_UNLCK, 1)
        else:
            import fcntl
            fcntl.flock(lock, fcntl.LOCK_EX)
            try:
                yield
            finally:
                fcntl.flock(lock, fcntl.LOCK_UN)


def _save(path, state):
    fd, tmp = tempfile.mkstemp(dir=path.parent, prefix='.' + path.name + '-')
    try:
        with os.fdopen(fd, 'w', encoding='utf-8', newline='\n') as stream:
            json.dump(state, stream, sort_keys=True, separators=(',', ':'))
            stream.write('\n')
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(tmp, path)
    finally:
        Path(tmp).unlink(missing_ok=True)


def _fields(fields):
    if not isinstance(fields, dict) or not all(isinstance(v, str) for v in fields.values()):
        raise ValueError('表单格式不正确，请刷新后重试。')
    action = fields.get('action')
    if action not in ('create', 'reset', 'enable', 'disable', 'managed', 'legacy'):
        raise ValueError('请选择有效的电视账号操作。')
    expected = {'action'}
    name = None
    password = None
    if action not in ('managed', 'legacy'):
        expected.add('username')
        raw = fields.get('username', '')
        name = raw.strip(' ').lower()
        if not raw.isascii() or not _NAME.fullmatch(name) or name == 'admin':
            raise ValueError('账号名限 1 至 32 位，以英文字母或数字开头，可含点、下划线和短横线；admin 为保留名称。')
    if action in ('create', 'reset'):
        expected.add('password')
        value = fields.get('password', '')
        if not 12 <= len(value) <= 128 or not value.strip():
            raise ValueError('密码须为 12 至 128 个字符，不能全为空白。')
        try:
            password = value.encode('utf-8')
        except UnicodeEncodeError:
            raise ValueError('密码含无效字符。') from None
    if fields.keys() != expected:
        raise ValueError('表单字段不正确。电视账号只能用于观看。')
    return action, name, password


def update(path: Path, fields: dict[str, str]) -> None:
    action, name, password = _fields(fields)
    with _locked(path):
        state = _read(path)
        accounts = state['accounts']
        enabled_count = sum(row['enabled'] for row in accounts.values())
        if action in ('managed', 'legacy'):
            managed = action == 'managed'
            if managed == state['managed']:
                return
            if managed and not enabled_count:
                raise ValueError('至少需要一个已启用的观看账号，才能切换到账号登录。')
            for row in accounts.values():
                row['revision'] = secrets.token_hex(16)
            state['managed'] = managed
        else:
            if action == 'create':
                if name in accounts:
                    raise ValueError('账号名已被使用，请换一个名称。')
                accounts[name] = {'enabled': True}
            elif name not in accounts:
                raise ValueError('找不到这个观看账号，请刷新列表。')
            row = accounts[name]
            if action in ('create', 'reset'):
                salt = secrets.token_bytes(16)
                digest = hashlib.scrypt(password, salt=salt, n=16384, r=8, p=1, dklen=32)
                row.update(salt=salt.hex(), hash=digest.hex())
            else:
                enabled = action == 'enable'
                if enabled == row['enabled']:
                    return
                if state['managed'] and not enabled and enabled_count == 1:
                    raise ValueError('不能停用最后一个可用账号。请先启用其他账号，或切回旧密码登录。')
                row['enabled'] = enabled
            row['revision'] = secrets.token_hex(16)
        _save(path, state)


def _hidden(key, value):
    return f'<input type="hidden" name="{key}" value="{escape(value, quote=True)}">'


def _password(label):
    return (f'<label>{label}<input type="password" name="password" minlength="12" '
            'maxlength="128" autocomplete="new-password" required></label>')


def render(path: Path) -> str:
    state = _read(path)
    managed = state['managed']
    accounts = state['accounts']
    enabled_count = sum(row['enabled'] for row in accounts.values())
    parts = ['<section id="tv-accounts" aria-labelledby="tv-accounts-title">',
             '<h2 id="tv-accounts-title">电视观看账号</h2>',
             f'<p>当前登录方式：<strong>{"账号登录" if managed else "旧密码登录"}</strong></p>',
             '<p>旧密码会保留，但在账号登录模式下不能使用。切回旧密码登录后，观看账号不能登录。切换后观众需要重新登录。</p>',
             _POST, _hidden('action', 'legacy' if managed else 'managed'),
             ('<button type="submit">切回旧密码登录</button>' if managed else
              '<button type="submit"' + ('' if enabled_count else ' disabled') + '>切换到账号登录</button>'),
             '</form>']
    if not enabled_count:
        parts.append('<p>请先创建或启用一个观看账号，再切换到账号登录。</p>')
    parts.extend(['<h3>创建观看账号</h3><p>观看账号不能管理小站。创建后默认启用，不会改变登录方式。</p>',
                  _POST, _hidden('action', 'create'),
                  '<label>账号名<input name="username" maxlength="32" autocapitalize="none" '
                  'spellcheck="false" autocomplete="off" aria-describedby="tv-name-help" required></label>',
                  '<p id="tv-name-help">以英文字母或数字开头，可含点、下划线和短横线，不区分大小写。</p>',
                  _password('密码（12 至 128 个字符）'), '<button type="submit">创建观看账号</button></form>',
                  '<h3>已有观看账号</h3>'])
    if not accounts:
        parts.append('<p>还没有观看账号。</p>')
    for name, row in sorted(accounts.items()):
        ident = _hidden('username', name)
        enabled = row['enabled']
        last = managed and enabled and enabled_count == 1
        parts.extend(['<details>', f'<summary>{escape(name)}（{"已启用" if enabled else "已停用"}）</summary>',
                      _POST, ident, _hidden('action', 'reset'), _password('新密码（12 至 128 个字符）'),
                      '<button type="submit">重设密码</button></form>',
                      _POST, ident, _hidden('action', 'disable' if enabled else 'enable'),
                      '<button type="submit"' + (' disabled' if last else '') + '>'
                      + ('停用账号' if enabled else '启用账号') + '</button></form>',
                      '<p>这是最后一个已启用的观看账号，不能停用。</p>' if last else '', '</details>'])
    return '\n'.join([*parts, '</section>'])
