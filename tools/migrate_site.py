"""Offline import of legacy Lunaria accounts. Stop the site and legacy writers first.

Use --preflight --csv <private report.csv>, review it, then pass the same file
with --apply --csv. Neither mode reads the legacy shared TV password. Existing
SQLite targets must be initialized and closed in rollback-journal mode (no WAL).
Apply uses hard links to publish new files without replacing anything; the report
and database directories must be on filesystems that support them.
"""

import argparse
from contextlib import closing, contextmanager
import csv
from dataclasses import dataclass, field
from datetime import datetime, timezone
import hashlib
import io
import json
import os
from pathlib import Path
import re
import sqlite3
import stat
import sys
import tempfile
import time

if __name__ == '__main__':
    sys.dont_write_bytecode = True
    sys.path.insert(0, str(Path(__file__).resolve().parent))
if __package__:
    from . import site_store
else:
    import site_store


ROOT = Path(__file__).resolve().parents[1]
NAME = re.compile(r'[a-z0-9_]{3,20}')
SALT = re.compile(r'[0-9a-fA-F]{32}')
HASH = re.compile(r'[0-9a-fA-F]{64}')
# The migration marker commits with the users; no extra business table or
# after-commit marker file that can be lost in a crash.
MIGRATED_APPLICATION_ID = 0x4C554E31  # LUN1
LAUNCHERS = ('start-lunaria.ps1', 'tools/tv-local.cjs', 'tools/tv-night-preview.cjs')
COLUMNS = ('kind', 'source', 'old_name', 'new_name', 'noncompliant', 'conflict',
           'status', 'needs_password_reset', 'detail')


class MigrationError(Exception):
    pass


@dataclass(frozen=True)
class Account:
    old_name: str
    status: str
    verifier: str | None = field(repr=False)


@dataclass(frozen=True)
class Config:
    private: Path
    target: Path
    report: Path
    sources: dict[str, Path]
    backups: Path

    @property
    def final(self):
        return self.report.with_name(f'{self.report.stem}.applied.csv')

    @property
    def lock(self):
        return self.backups.parent / 'apply.lock'


@dataclass
class Snapshot:
    files: dict[str, bytes | None] = field(repr=False)
    target_digest: str | None
    records: list[tuple] = field(default_factory=list)
    users: list[tuple] = field(default_factory=list, repr=False)
    errors: list[str] = field(default_factory=list)
    viewer_count: int = 0

    def row(self, kind, source='', old='', new='', noncompliant='', conflict='',
            status='', reset='', detail=''):
        self.records.append((kind, source, old, new, noncompliant, conflict, status, reset, detail))


def _canonical(path):
    if os.name == 'nt' and any(':' in part for part in path.parts if part != path.anchor):
        raise MigrationError('Windows alternate data streams are not supported for migration files.')
    # Refuse redirected basenames, including dangling links; resolving one could
    # mistakenly import or replace a different app's private data.
    if path.is_symlink():
        raise MigrationError('Symbolic links are not supported for migration files.')
    return path.resolve()


def _overlaps(left, right):
    if left.is_relative_to(right) or right.is_relative_to(left):
        return True
    try:
        return left.samefile(right)
    except FileNotFoundError:
        return False


def _config(report, root):
    root = root.resolve()
    private = root / 'apps/runtime/private'
    if private.resolve() != private:
        raise MigrationError('The site private directory must not be redirected.')
    target = _canonical(site_store.database_path())
    sources = {'admin-verifier': _canonical(private / 'admin-verifier.txt'),
               'portal-tv': _canonical(private / 'tv-accounts.json')}
    if 'LUNARIA_TV_ACCOUNTS_FILE' in os.environ:
        override = Path(os.environ['LUNARIA_TV_ACCOUNTS_FILE'])
        if not override.is_absolute():
            raise MigrationError('LUNARIA_TV_ACCOUNTS_FILE must be an absolute path, as required by legacy TV.')
        sources['tv-override'] = _canonical(override)
    sources.update((name, _canonical(root / name)) for name in LAUNCHERS)
    report = _canonical(report)
    backups = private / 'migration/backups'
    config = Config(private, target, report, sources, backups)
    if (report.suffix.lower() != '.csv' or not report.is_relative_to(private)
            or report.is_relative_to(backups)):
        raise MigrationError('Choose an explicit .csv path inside apps/runtime/private, outside the backups directory.')
    if backups.resolve() != backups or config.lock.is_symlink() or config.final.is_symlink():
        raise MigrationError('Migration lock, backup, and final report paths must not be redirected.')
    for directory in (private, backups.parent, backups):
        if directory.exists() and not directory.is_dir():
            raise MigrationError('The configured backup destination is not a directory.')
    backup_parent = next(directory for directory in (backups, *backups.parents) if directory.exists())
    if not backup_parent.is_dir() or not os.access(backup_parent, os.W_OK | os.X_OK):
        raise MigrationError('The configured backup destination is not writable.')
    if any(path.is_relative_to(backups) for path in (target, *sources.values())):
        raise MigrationError('Migration inputs and destination database must be outside the backups directory.')
    shared = private / 'tv-password.txt'
    protected = (*sources.values(), shared, target, config.lock,
                 *(Path(str(target) + suffix) for suffix in ('-wal', '-shm', '-journal')))
    if (any(_overlaps(output, path) for output in (report, config.final) for path in protected)
            or any(_overlaps(target, path) for path in (*sources.values(), shared, config.lock))
            or any(_overlaps(reserved, path) for reserved in (shared, config.lock) for path in sources.values())):
        raise MigrationError('Migration paths overlap an application or legacy credential file.')
    return config


def _read(path):
    try:
        if not stat.S_ISREG(path.lstat().st_mode):
            raise MigrationError('A migration input is not a regular file.')
        return path.read_bytes()
    except FileNotFoundError:
        return None


def _sqlite_digest(path):
    """Fingerprint a closed database without SQLite creating WAL/SHM files."""
    for suffix in ('-wal', '-shm', '-journal'):
        companion = Path(str(path) + suffix)
        if companion.exists() or companion.is_symlink():
            raise MigrationError('Close the site, checkpoint SQLite, and use rollback-journal mode before migrating.')
    try:
        if not stat.S_ISREG(path.lstat().st_mode):
            raise MigrationError('The destination database is not a regular file.')
        with path.open('rb') as stream:
            header = stream.read(100)
            if not header.startswith(b'SQLite format 3\0') or header[18:20] != b'\x01\x01':
                raise MigrationError('The existing destination must be an initialized site database in rollback-journal mode.')
            digest = hashlib.sha256(header)
            for block in iter(lambda: stream.read(1024 * 1024), b''):
                digest.update(block)
            return digest.hexdigest()
    except FileNotFoundError:
        return None


def _read_only(path, *, immutable=False):
    uri = path.as_uri() + '?mode=ro' + ('&immutable=1' if immutable else '')
    return closing(sqlite3.connect(uri, uri=True, timeout=5))


def _target_state(db):
    marker = db.execute('PRAGMA application_id').fetchone()[0]
    if marker == MIGRATED_APPLICATION_ID:
        raise MigrationError('This database already completed legacy migration. No accounts were changed.')
    if marker != 0:
        raise MigrationError('The destination database belongs to a different application.')
    if not db.execute("SELECT 1 FROM tools WHERE builtin = 1 AND link = '/tools/date/'").fetchone():
        raise MigrationError('The existing destination is not an initialized site database with the date calculator.')
    rows = db.execute('SELECT username, role FROM users').fetchall()
    return {row[0] for row in rows}, any(row[1] == 'admin' for row in rows)


def _unique_object(pairs):
    result = dict(pairs)
    if len(result) != len(pairs):
        raise ValueError('duplicate key')
    return result


def _tv_accounts(raw):
    if raw is None:
        return []
    data = json.loads(raw.decode('utf-8'), object_pairs_hook=_unique_object)
    if (not isinstance(data, dict) or data.keys() != {'version', 'managed', 'accounts'}
            or type(data['version']) is not int or data['version'] != 1
            or type(data['managed']) is not bool or not isinstance(data['accounts'], dict)):
        raise ValueError('unsupported TV format')
    accounts = []
    for name, row in sorted(data['accounts'].items()):
        name.encode('utf-8')  # JSON permits escaped lone surrogates; CSV/SQLite do not.
        if '\x00' in name or not isinstance(row, dict) or type(row.get('enabled')) is not bool:
            raise ValueError('invalid account status or name')
        salt, digest = row.get('salt'), row.get('hash')
        verifier = None
        if (not row.keys() - {'salt', 'hash', 'enabled', 'revision'}
                and isinstance(salt, str) and SALT.fullmatch(salt)
                and isinstance(digest, str) and HASH.fullmatch(digest)):
            verifier = f'{salt}:{digest}'
        accounts.append(Account(name, 'active' if row['enabled'] else 'disabled', verifier))
    return accounts


def _admin_verifier(raw):
    if raw is None:
        return None
    try:
        salt, digest = raw.decode('ascii').strip().split(':')
    except ValueError:
        return None
    return f'{salt}:{digest}' if SALT.fullmatch(salt) and HASH.fullmatch(digest) else None


def _base_name(name):
    slug = re.sub(r'_+', '_', re.sub(r'[^a-z0-9_]', '_', name.lower()))
    return (slug if slug.strip('_') else 'user')[:20].ljust(3, '_')


def _tv_rows(snapshot, source, accounts, reserved):
    used = reserved | {'admin'}
    # Reserve exact compliant names first, even when a normalized name sorts
    # ahead of them in the legacy file. Assign the rest in lexical order.
    unchanged = {a.old_name for a in accounts if NAME.fullmatch(a.old_name) and a.old_name not in used}
    used.update(unchanged)
    for account in accounts:
        old = account.old_name
        noncompliant = not NAME.fullmatch(old)
        base = _base_name(old) if noncompliant else old
        conflict = old not in unchanged and base in used
        new = base
        if conflict:
            counter = 2
            while new in used:
                suffix = f'_{counter}'
                new = base[:20 - len(suffix)] + suffix
                counter += 1
        used.add(new)
        reset = int(account.verifier is None)
        snapshot.row('account', source, old, new, int(noncompliant), int(conflict), account.status, reset)
        snapshot.users.append((new, old[:20], account.verifier, 'user', account.status, reset))


def _snapshot(config):
    files = {name: _read(path) for name, path in config.sources.items()}
    digest = _sqlite_digest(config.target)
    existing, has_admin = set(), False
    if digest is not None:
        # Immutable mode guarantees a read-only open without sidecars. We do
        # not use it on WAL/hot journals and verify the bytes again afterwards.
        with _read_only(config.target, immutable=True) as db:
            existing, has_admin = _target_state(db)
        if _sqlite_digest(config.target) != digest:
            raise MigrationError('The database changed during preflight. Stop the site and retry.')
    result = Snapshot(files, digest)
    result.row('target', status='present' if digest else 'absent', detail=str(config.target))
    result.row('backups', detail=str(config.backups))
    admin = files['admin-verifier']
    result.row('source', 'admin-verifier', status='present' if admin is not None else 'absent',
               detail=str(config.sources['admin-verifier']))
    if admin is not None:
        verifier = _admin_verifier(admin)
        reset = int(verifier is None)
        skipped = has_admin or 'admin' in existing
        result.row('account', 'admin-verifier', 'admin', '' if skipped else 'admin', 0, int(skipped),
                   'skipped-existing-admin' if skipped else 'active', reset)
        if not skipped:
            result.users.append(('admin', 'admin', verifier, 'admin', 'active', reset))

    tv = {}
    for source in ('portal-tv', 'tv-override'):
        if source not in files:
            continue
        path, raw = config.sources[source], files[source]
        try:
            tv[source] = _tv_accounts(raw)
            status = 'present' if raw is not None else 'absent'
        except (ValueError, RecursionError):
            status = 'invalid'
            result.errors.append(f'The {source} account file is malformed or unsupported.')
        result.row('source', source, status=status, detail=str(path))
    portal, override = files['portal-tv'], files.get('tv-override')
    if portal is not None and override is not None and portal != override:
        result.errors.append('The portal and TV override account files differ; reconcile both sources before importing.')
        # Show each inventory without pretending the combined set can be imported.
        for source, accounts in tv.items():
            _tv_rows(result, source, accounts, existing)
        result.viewer_count = sum(map(len, tv.values()))
    else:
        source = 'tv-override' if override is not None else 'portal-tv'
        accounts = tv.get(source, [])
        _tv_rows(result, source, accounts, existing)
        result.viewer_count = len(accounts)
    return result


def _cell(value):
    text = str(value)
    stripped = text.lstrip()
    if (text.startswith(('\t', '\r', '\n')) or
            stripped.startswith(('=', '+', '-', '@', '＝', '＋', '－', '＠'))):
        return "'" + text
    return text


def _report(config, snapshot, *, applied=False):
    # One opaque digest binds the paths and exact input bytes; no individual
    # hashes/verifiers or other credential values are emitted in the report.
    binding = ['lunaria-migration-v1', str(config.target), snapshot.target_digest,
               str(config.backups), str(config.report),
               [(name, str(path), None if snapshot.files[name] is None else
                 hashlib.sha256(snapshot.files[name]).hexdigest()) for name, path in config.sources.items()]]
    token = hashlib.sha256(json.dumps(binding, ensure_ascii=True).encode('ascii')).hexdigest()
    out = io.StringIO(newline='')
    writer = csv.writer(out, quoting=csv.QUOTE_ALL)
    writer.writerow(COLUMNS)
    writer.writerows(tuple(map(_cell, row)) for row in snapshot.records)
    phase = 'applied' if applied else 'blocked' if snapshot.errors else 'preflight'
    writer.writerow(('summary', 'tv', '', '', '', '', phase, '', snapshot.viewer_count))
    writer.writerow(('snapshot', '', '', '', '', '', phase, '', token))
    writer.writerows(('error', '', '', '', '', '', 'blocked', '', error) for error in snapshot.errors)
    return out.getvalue().encode('utf-8-sig')


def _private_dirs(config, directory):
    config.private.mkdir(mode=0o700, parents=True, exist_ok=True)
    current = config.private
    for part in directory.relative_to(config.private).parts:
        current = current / part
        current.mkdir(mode=0o700, exist_ok=True)


def _write_new(path, content):
    flags = os.O_CREAT | os.O_EXCL | os.O_WRONLY | getattr(os, 'O_BINARY', 0)
    fd = os.open(path, flags, 0o600)
    try:
        with os.fdopen(fd, 'wb') as stream:
            stream.write(content)
            stream.flush()
            os.fsync(stream.fileno())
    except BaseException:
        path.unlink(missing_ok=True)
        raise


@contextmanager
def _lock(config):
    _private_dirs(config, config.lock.parent)
    fd = os.open(config.lock, os.O_RDWR | os.O_CREAT, 0o600)
    with os.fdopen(fd, 'r+b') as stream:
        try:
            if os.name == 'nt':
                import msvcrt
                msvcrt.locking(stream.fileno(), msvcrt.LK_NBLCK, 1)
            else:
                import fcntl
                fcntl.flock(stream, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError:
            raise MigrationError('Another migration is already running.') from None
        yield  # Closing the stable lock file releases the OS lock.


def _backup(config, snapshot):
    _private_dirs(config, config.backups)
    stamp = datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%SZ-')
    folder = Path(tempfile.mkdtemp(prefix=stamp, dir=config.backups))
    manifest = {'database': str(config.target), 'database_backup': None, 'sources': []}
    if snapshot.target_digest is not None:
        db_copy = folder / 'destination.sqlite3'
        _write_new(db_copy, b'')
        with _read_only(config.target) as original, closing(sqlite3.connect(db_copy)) as copy:
            original.backup(copy)
            if copy.execute('PRAGMA quick_check').fetchall() != [('ok',)]:
                raise MigrationError('The SQLite backup failed its integrity check. No import was made.')
        manifest['database_backup'] = db_copy.name
    for index, (name, path) in enumerate(config.sources.items(), 1):
        raw = snapshot.files[name]
        backup_name = None
        if raw is not None:
            backup_name = f'{index:02d}-{path.name}'
            _write_new(folder / backup_name, raw)
        manifest['sources'].append({'source': name, 'path': str(path), 'backup': backup_name})
    _write_new(folder / 'restore.json', json.dumps(manifest, ensure_ascii=True, indent=2).encode('ascii'))
    return folder


def _recheck_sources(config, snapshot):
    if any(_read(path) != snapshot.files[name] for name, path in config.sources.items()):
        raise MigrationError('A legacy source changed. Run preflight again with a new report.')


def _insert(db, snapshot):
    now = int(time.time())
    db.executemany('''INSERT INTO users (username, nickname, password_hash, role, status,
                         created_at, needs_password_reset) VALUES (?, ?, ?, ?, ?, ?, ?)''',
                   ((*user[:5], now, user[5]) for user in snapshot.users))
    db.execute(f'PRAGMA application_id = {MIGRATED_APPLICATION_ID}')


def _apply(config, snapshot):
    if snapshot.target_digest is not None:
        # mode=rw refuses to recreate the file if it disappeared between
        # snapshot validation and acquiring SQLite's writer lock.
        uri = config.target.as_uri() + '?mode=rw'
        with closing(sqlite3.connect(uri, uri=True, timeout=5)) as db, db:
            db.execute('PRAGMA foreign_keys = ON')
            db.execute('PRAGMA recursive_triggers = ON')
            db.execute('BEGIN IMMEDIATE')
            if _sqlite_digest(config.target) != snapshot.target_digest:
                raise MigrationError('The destination changed. Run preflight again with a new report.')
            _target_state(db)
            _recheck_sources(config, snapshot)
            folder = _backup(config, snapshot)
            _insert(db, snapshot)
            _recheck_sources(config, snapshot)
        return folder

    _recheck_sources(config, snapshot)
    folder = _backup(config, snapshot)
    config.target.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    # Initialize and import into a staged database. Publish without replacing
    # anything, so a failed import cannot leave an empty/new app database.
    with tempfile.TemporaryDirectory(prefix='.lunaria-migration-', dir=config.target.parent) as staging:
        staged = Path(staging) / 'site.sqlite3'
        site_store.initialize(staged)
        with site_store.connect(staged) as db:
            db.execute('BEGIN IMMEDIATE')
            _insert(db, snapshot)
            _recheck_sources(config, snapshot)
        if _sqlite_digest(config.target) is not None:
            raise MigrationError('The destination was created after preflight. No accounts were imported.')
        try:
            os.link(staged, config.target)
        except FileExistsError:
            raise MigrationError('The destination was created after preflight. No accounts were imported.') from None
    return folder


def main(argv=None, *, root=ROOT):
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument('--preflight', action='store_true', help='only write a new private review CSV')
    mode.add_argument('--apply', action='store_true', help='import using the exact, reviewed preflight CSV')
    parser.add_argument('--csv', type=Path, required=True, help='explicit path inside apps/runtime/private')
    args = parser.parse_args(argv)
    committed = False
    try:
        config = _config(args.csv, root)
        if args.preflight:
            snapshot = _snapshot(config)
            _private_dirs(config, config.report.parent)
            _write_new(config.report, _report(config, snapshot))
            print(f'Preflight CSV: {config.report}')
            print(f'TV accounts: {snapshot.viewer_count}')
            if snapshot.errors:
                for error in snapshot.errors:
                    print(error, file=sys.stderr)
                return 1
            return 0
        reviewed = _read(config.report)
        if reviewed is None:
            raise MigrationError('Provide the existing preflight CSV with --apply --csv.')
        with _lock(config):
            snapshot = _snapshot(config)
            if snapshot.errors or reviewed != _report(config, snapshot):
                raise MigrationError('Preflight is blocked or its snapshot has changed. Run preflight again with a new report.')
            if config.final.exists():
                raise MigrationError('The final report already exists. Use a fresh preflight path.')
            # Stage the final credential-free report before any import. Only
            # publish it after commit; never claim a rolled-back import applied.
            with tempfile.TemporaryDirectory(prefix='.report-', dir=config.report.parent) as staging:
                final_tmp = Path(staging) / 'final.csv'
                _write_new(final_tmp, _report(config, snapshot, applied=True))
                folder = _apply(config, snapshot)
                committed = True
                os.link(final_tmp, config.final)
        print(f'Backup: {folder}')
        print(f'Final CSV: {config.final}')
        print(f'TV accounts imported: {snapshot.viewer_count}')
        return 0
    except MigrationError as error:
        print(str(error), file=sys.stderr)
    except (OSError, sqlite3.Error, ValueError, RuntimeError):
        # Never print raw parser, filesystem or SQL errors that could include
        # an input record. The caller has the preflight/backup paths already.
        if committed:
            print(f'Import committed. Backup: {folder}', file=sys.stderr)
            print('The final report could not be published. Do not rerun migration.', file=sys.stderr)
        else:
            print('Migration could not complete. Check file permissions, report paths, and database format; no import committed.', file=sys.stderr)
    return 1


if __name__ == '__main__':
    raise SystemExit(main())
