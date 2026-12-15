"""Private SQLite storage for the Lunaria portal."""

import os
import sqlite3
from contextlib import contextmanager
from pathlib import Path


DEFAULT_DB = Path(__file__).resolve().parents[1] / 'apps/runtime/private/lunaria.sqlite3'
_SCHEMA_VERSION = 2


def database_path() -> Path:
    override = os.environ.get('LUNARIA_SITE_DB')
    return Path(override).expanduser() if override else DEFAULT_DB


@contextmanager
def connect(path):
    """Commit on success, roll back on error, and always close the connection.

    Callers doing read-modify-write can start with BEGIN IMMEDIATE; plain
    writes use sqlite3's implicit transaction.
    """
    db = sqlite3.connect(path, timeout=5)
    try:
        db.row_factory = sqlite3.Row
        db.execute('PRAGMA foreign_keys = ON')
        db.execute('PRAGMA recursive_triggers = ON')
        db.execute('PRAGMA busy_timeout = 5000')
        with db:
            yield db
    finally:
        db.close()


_SCHEMA = '''
CREATE TABLE IF NOT EXISTS users (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    username TEXT NOT NULL UNIQUE CHECK (
        length(username) BETWEEN 3 AND 20 AND instr(username, char(0)) = 0
        AND username NOT GLOB '*[^a-z0-9_]*'
    ),
    nickname TEXT NOT NULL,
    password_hash TEXT,
    role TEXT NOT NULL DEFAULT 'user' CHECK (role IN ('user', 'admin')),
    status TEXT NOT NULL DEFAULT 'active' CHECK (status IN ('active', 'disabled')),
    created_at INTEGER NOT NULL,
    last_login_at INTEGER,
    session_version INTEGER NOT NULL DEFAULT 1,
    needs_password_reset INTEGER NOT NULL DEFAULT 0 CHECK (needs_password_reset IN (0, 1)),
    last_comment_at INTEGER,
    CHECK (username <> 'admin' OR role = 'admin'),
    CHECK (password_hash IS NOT NULL OR needs_password_reset = 1)
);
CREATE UNIQUE INDEX IF NOT EXISTS users_one_admin ON users(role) WHERE role = 'admin';

CREATE TABLE IF NOT EXISTS sessions (
    token_hash TEXT PRIMARY KEY NOT NULL,
    user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    session_version INTEGER NOT NULL,
    expires_at INTEGER NOT NULL
);
CREATE INDEX IF NOT EXISTS sessions_expiry ON sessions(expires_at);
CREATE INDEX IF NOT EXISTS sessions_user ON sessions(user_id);

CREATE TABLE IF NOT EXISTS login_logs (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id INTEGER REFERENCES users(id) ON DELETE SET NULL,
    username TEXT NOT NULL,
    nickname TEXT NOT NULL,
    ip TEXT NOT NULL,
    user_agent TEXT NOT NULL DEFAULT '',
    created_at INTEGER NOT NULL
);
CREATE INDEX IF NOT EXISTS login_logs_created ON login_logs(created_at DESC);
CREATE INDEX IF NOT EXISTS login_logs_user_created ON login_logs(user_id, created_at DESC);

CREATE TABLE IF NOT EXISTS comments (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    author_id INTEGER REFERENCES users(id) ON DELETE SET NULL,
    root_id INTEGER REFERENCES comments(id) ON DELETE SET NULL,
    reply_to_id INTEGER REFERENCES comments(id) ON DELETE SET NULL,
    body TEXT NOT NULL,
    created_at INTEGER NOT NULL,
    deleted_at INTEGER
);
CREATE INDEX IF NOT EXISTS comments_root_order ON comments(root_id, created_at, id);
CREATE INDEX IF NOT EXISTS comments_author ON comments(author_id);
CREATE INDEX IF NOT EXISTS comments_reply_to ON comments(reply_to_id);

CREATE TABLE IF NOT EXISTS tools (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    name TEXT NOT NULL,
    description TEXT NOT NULL,
    icon TEXT NOT NULL,
    link TEXT NOT NULL,
    open_mode TEXT NOT NULL CHECK (open_mode IN ('window', 'embed')),
    status TEXT NOT NULL DEFAULT 'draft' CHECK (status IN ('published', 'draft')),
    sort_order INTEGER NOT NULL DEFAULT 0,
    builtin INTEGER NOT NULL DEFAULT 0 CHECK (builtin IN (0, 1))
);
CREATE TRIGGER IF NOT EXISTS tools_keep_builtin
BEFORE DELETE ON tools WHEN OLD.builtin = 1
BEGIN
    SELECT RAISE(ABORT, 'built-in tools cannot be deleted');
END;
CREATE TRIGGER IF NOT EXISTS tools_keep_builtin_identity
BEFORE UPDATE ON tools WHEN OLD.builtin = 1 AND (NEW.builtin <> 1 OR NEW.id <> OLD.id)
BEGIN
    SELECT RAISE(ABORT, 'built-in tools cannot be replaced');
END;
INSERT INTO tools (id, name, description, icon, link, open_mode, status, sort_order, builtin)
VALUES (1, '日子计算器', '计算两个日期相隔的天数。', 'calendar', '/tools/date/', 'embed', 'published', 0, 1)
ON CONFLICT(id) DO NOTHING;
'''


def initialize(path) -> None:
    """Create the schema and its default tool without overwriting edits."""
    path = Path(path)
    path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    # SQLite's default new-file mode can be world-readable under a common umask.
    # Restrict new files on POSIX; on Windows permissions inherit the directory ACL.
    try:
        fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    except FileExistsError:
        pass
    else:
        os.close(fd)
    with connect(path) as db:
        db.execute('BEGIN IMMEDIATE')
        version = db.execute('PRAGMA user_version').fetchone()[0]
        if version not in (0, 1, _SCHEMA_VERSION):
            raise ValueError(f'不支持的站点数据库版本：{version}。')
        # executescript() would commit the version-check transaction first.
        statement = ''
        for line in _SCHEMA.splitlines(keepends=True):
            statement += line
            if sqlite3.complete_statement(statement):
                db.execute(statement)
                statement = ''
        if statement.strip():
            raise RuntimeError('Incomplete site schema statement')
        if version != _SCHEMA_VERSION:
            db.execute(f'PRAGMA user_version = {_SCHEMA_VERSION}')
