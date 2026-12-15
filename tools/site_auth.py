"""Account validation and server-side sessions for the Lunaria portal."""

import hashlib
import hmac
import re
import secrets
import time
import unicodedata
from collections import deque
from threading import Lock

from site_store import connect


SESSION_SECONDS = 7 * 24 * 60 * 60
_USERNAME = re.compile(r'[a-z0-9_]{3,20}')
_VERIFIER = re.compile(r'[a-fA-F0-9]{32}:[a-fA-F0-9]{64}')
_TOKEN = re.compile(r'[a-zA-Z0-9_-]{43}')
_DUMMY_VERIFIER = '00' * 16 + ':' + '00' * 32
_INVALID_LOGIN = '账号或密码不正确，或账号当前不可用。'


def normalize_username(value):
    if isinstance(value, str) and value.isascii():
        result = value.strip(' ').lower()
        if _USERNAME.fullmatch(result):
            return result
    raise ValueError('账号名须为 3 至 20 位，只能使用英文字母、数字或下划线。')


def nickname(value):
    if isinstance(value, str) and not any(
        unicodedata.category(char) in {'Cc', 'Cs', 'Zl', 'Zp'} for char in value
    ):
        value = value.strip()
        if 1 <= len(value) <= 20:
            return value
    raise ValueError('昵称须为 1 至 20 个字符，不能包含换行或控制字符。')


def _scrypt(password, salt):
    return hashlib.scrypt(password, salt=salt, n=16384, r=8, p=1, dklen=32)


def hash_password(password):
    if not isinstance(password, str) or not 6 <= len(password) <= 128 or not password.strip():
        raise ValueError('密码须为 6 至 128 个字符，不能全为空白。')
    try:
        encoded = password.encode('utf-8')
    except UnicodeEncodeError:
        raise ValueError('密码含无效字符。') from None
    salt = secrets.token_bytes(16)
    return f'{salt.hex()}:{_scrypt(encoded, salt).hex()}'


def verify_password(password, record):
    """Check a legacy-compatible salt:hash scrypt verifier (or reject NULL)."""
    if (not isinstance(password, str) or len(password) > 128
            or not isinstance(record, str) or not _VERIFIER.fullmatch(record)):
        return False
    try:
        encoded = password.encode('utf-8')
    except UnicodeEncodeError:
        return False
    salt, expected = (bytes.fromhex(part) for part in record.split(':'))
    return hmac.compare_digest(_scrypt(encoded, salt), expected)


def new_token():
    return secrets.token_urlsafe(32)


def _valid_token(token):
    return isinstance(token, str) and _TOKEN.fullmatch(token) is not None


def _token_hash(token):
    return hashlib.sha256(token.encode('ascii')).hexdigest() if _valid_token(token) else None


def csrf(token):
    if not _valid_token(token):
        raise ValueError('无效的会话令牌。')
    return hmac.digest(token.encode('ascii'), b'lunaria.site.csrf.v1', 'sha256').hex()


def _new_session(db, user_id, version, now):
    token = new_token()
    db.execute('DELETE FROM sessions WHERE expires_at <= ?', (now,))
    db.execute('INSERT INTO sessions (token_hash, user_id, session_version, expires_at) VALUES (?, ?, ?, ?)',
               (_token_hash(token), user_id, version, now + SESSION_SECONDS))
    return token


def register(path, username, nickname, password):
    name = normalize_username(username)
    if name == 'admin':
        raise ValueError('admin 为保留账号名。')
    display_name = _validate_nickname(nickname)
    verifier = hash_password(password)
    with connect(path) as db:
        db.execute('BEGIN IMMEDIATE')
        now = int(time.time())
        account = db.execute('''
            INSERT INTO users (username, nickname, password_hash, role, created_at, last_login_at)
            VALUES (?, ?, ?, 'user', ?, ?) ON CONFLICT(username) DO NOTHING
        ''', (name, display_name, verifier, now, now))
        if account.rowcount != 1:
            raise ValueError('账号名已被使用，请换一个名称。')
        return _new_session(db, account.lastrowid, 1, now)


def login(path, username, password, previous_token=None, *, ip='', user_agent=''):
    try:
        name = normalize_username(username)
    except ValueError:
        raise ValueError(_INVALID_LOGIN) from None
    clean_ip = str(ip or '').strip()[:64] or '-'
    clean_ua = str(user_agent or '').strip()[:512]
    with connect(path) as db:
        row = db.execute('SELECT * FROM users WHERE username = ?', (name,)).fetchone()
        verifier = row['password_hash'] if row else None
        # For normalized names, spend the same KDF work on missing and reset accounts.
        if (not verify_password(password, verifier or _DUMMY_VERIFIER)
                or not verifier or row['status'] != 'active' or row['needs_password_reset']):
            raise ValueError(_INVALID_LOGIN)
        # Verify without blocking other writers, then re-check under the write lock
        # so a concurrent disable or reset cannot issue a session for stale credentials.
        db.execute('BEGIN IMMEDIATE')
        now = int(time.time())
        updated = db.execute('''
            UPDATE users SET last_login_at = ?
            WHERE id = ? AND username = ? AND password_hash = ? AND status = 'active'
              AND needs_password_reset = 0 AND session_version = ?
        ''', (now, row['id'], name, verifier, row['session_version']))
        if updated.rowcount != 1:
            raise ValueError(_INVALID_LOGIN)
        db.execute('''
            INSERT INTO login_logs (user_id, username, nickname, ip, user_agent, created_at)
            VALUES (?, ?, ?, ?, ?, ?)
        ''', (row['id'], name, row['nickname'], clean_ip, clean_ua, now))
        old_hash = _token_hash(previous_token)
        if old_hash is not None:
            db.execute('DELETE FROM sessions WHERE token_hash = ?', (old_hash,))
        return _new_session(db, row['id'], row['session_version'], now)


def session(path, token):
    digest = _token_hash(token)
    if digest is None:
        return None
    with connect(path) as db:
        row = db.execute('''
            SELECT u.id, u.username, u.nickname, u.role, u.status,
                   u.created_at, u.last_login_at, u.needs_password_reset
            FROM sessions s JOIN users u ON u.id = s.user_id
            WHERE s.token_hash = ? AND s.expires_at > ? AND s.session_version = u.session_version
              AND u.status = 'active' AND u.needs_password_reset = 0
        ''', (digest, int(time.time()))).fetchone()
    if row is None:
        return None
    account = dict(row)
    account['needs_password_reset'] = bool(account['needs_password_reset'])
    return account


def _today_start(now):
    local = time.localtime(now)
    return int(time.mktime((local.tm_year, local.tm_mon, local.tm_mday, 0, 0, 0, 0, 0, -1)))


def touch_daily_login(path, user, *, ip='', user_agent=''):
    """Record at most one passwordless visit per user per local calendar day."""
    if not user:
        return False
    clean_ip = str(ip or '').strip()[:64] or '-'
    clean_ua = str(user_agent or '').strip()[:512]
    now = int(time.time())
    day_start = _today_start(now)
    with connect(path) as db:
        if db.execute(
            'SELECT 1 FROM login_logs WHERE user_id = ? AND created_at >= ? LIMIT 1',
            (user['id'], day_start),
        ).fetchone():
            return False
        db.execute('BEGIN IMMEDIATE')
        if db.execute(
            'SELECT 1 FROM login_logs WHERE user_id = ? AND created_at >= ? LIMIT 1',
            (user['id'], day_start),
        ).fetchone():
            return False
        db.execute('UPDATE users SET last_login_at = ? WHERE id = ?', (now, user['id']))
        db.execute('''
            INSERT INTO login_logs (user_id, username, nickname, ip, user_agent, created_at)
            VALUES (?, ?, ?, ?, ?, ?)
        ''', (user['id'], user['username'], user['nickname'], clean_ip, clean_ua, now))
        return True


def logout(path, token):
    digest = _token_hash(token)
    if digest is not None:
        with connect(path) as db:
            db.execute('DELETE FROM sessions WHERE token_hash = ?', (digest,))


def initialize_admin(path, password):
    """Create the reserved admin account; do not replace an existing administrator."""
    verifier = hash_password(password)
    with connect(path) as db:
        db.execute('BEGIN IMMEDIATE')
        if db.execute("SELECT 1 FROM users WHERE username = 'admin' OR role = 'admin'").fetchone():
            raise ValueError('管理员已存在，未更改密码。')
        db.execute('''
            INSERT INTO users (username, nickname, password_hash, role, created_at)
            VALUES ('admin', '管理员', ?, 'admin', ?)
        ''', (verifier, int(time.time())))


# Keep register's parameter name available for keyword callers without shadowing the validator.
_validate_nickname = nickname


class RateLimit:
    """Bounded, thread-safe, per-key sliding-window attempt limiter."""

    def __init__(self, limit, window_seconds, *, max_keys=1024):
        if limit < 1 or window_seconds <= 0 or max_keys < 1:
            raise ValueError('rate-limit bounds must be positive')
        self._limit = limit
        self._window = window_seconds
        self._max_keys = max_keys
        self._attempts = {}
        self._lock = Lock()

    def allow(self, key) -> bool:
        """Consume one attempt if allowed; a full active key table fails closed."""
        with self._lock:
            now = time.monotonic()
            cutoff = now - self._window
            attempts = self._attempts.get(key)
            if attempts is None:
                if len(self._attempts) >= self._max_keys:
                    for stale in [k for k, times in self._attempts.items() if times[-1] <= cutoff]:
                        del self._attempts[stale]
                    if len(self._attempts) >= self._max_keys:
                        return False
                attempts = self._attempts[key] = deque()
            while attempts and attempts[0] <= cutoff:
                attempts.popleft()
            if len(attempts) >= self._limit:
                return False
            attempts.append(now)
            return True
