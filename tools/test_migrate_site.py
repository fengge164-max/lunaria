"""Migration tests: all credential files and databases are synthetic and temporary."""

from contextlib import redirect_stderr, redirect_stdout
import csv
import hashlib
import io
import json
import os
from pathlib import Path
import sqlite3
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

if __package__:
    from . import migrate_site, site_auth, site_store
else:
    import migrate_site
    import site_auth
    import site_store


class MigrationTests(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.private = self.root / 'apps/runtime/private'
        self.private.mkdir(parents=True)
        self.report = self.private / 'migration/preflight.csv'
        self.final = self.report.with_name('preflight.applied.csv')
        self.target = self.private / 'test-site.sqlite3'
        self.admin = self.private / 'admin-verifier.txt'
        self.portal = self.private / 'tv-accounts.json'
        self.override = self.root / 'external-tv-accounts.json'
        self.backups = self.private / 'migration/backups'
        env = patch.dict(os.environ, {'LUNARIA_SITE_DB': str(self.target)})
        env.start()
        self.addCleanup(env.stop)
        os.environ.pop('LUNARIA_TV_ACCOUNTS_FILE', None)

    def run_mode(self, mode, *, expected=0, report=None):
        stdout, stderr = io.StringIO(), io.StringIO()
        with redirect_stdout(stdout), redirect_stderr(stderr):
            status = migrate_site.main([mode, '--csv', str(report or self.report)], root=self.root)
        self.assertEqual(status, expected, stdout.getvalue() + stderr.getvalue())
        return stdout.getvalue(), stderr.getvalue()

    def csv_rows(self, path=None):
        with (path or self.report).open(encoding='utf-8-sig', newline='') as stream:
            return list(csv.DictReader(stream))

    def legacy_json(self, accounts, path=None):
        (path or self.portal).write_text(json.dumps({'version': 1, 'managed': False, 'accounts': accounts}), encoding='utf-8')

    def legacy_verifier(self, password='fixture-passphrase'):
        salt = bytes.fromhex('01' * 16)
        digest = hashlib.scrypt(password.encode('utf-8'), salt=salt, n=16384, r=8, p=1, dklen=32)
        return salt.hex(), digest.hex()

    def active_row(self):
        salt, digest = self.legacy_verifier()
        return dict(salt=salt, hash=digest, revision='ab' * 16, enabled=True)

    def users(self, target=None):
        with site_store.connect(target or self.target) as db:
            return {row['username']: dict(row) for row in db.execute('SELECT * FROM users')}

    def add_existing(self, name, *, role='user'):
        with site_store.connect(self.target) as db:
            db.execute('''INSERT INTO users (username, nickname, role, created_at, needs_password_reset)
                          VALUES (?, 'Existing', ?, 1, 1)''', (name, role))

    def test_zero_tv_accounts_is_read_only_then_seeds_without_creating_users(self):
        # An invalid shared-password file must be ignored entirely.
        shared = self.private / 'tv-password.txt'
        shared.write_bytes(b'plain-synthetic-shared-password-not-to-read')
        real_read = migrate_site._read

        def no_shared(path):
            self.assertNotEqual(path, shared)
            return real_read(path)

        with patch.object(migrate_site, '_read', side_effect=no_shared):
            out, _ = self.run_mode('--preflight')
            self.assertIn('TV accounts: 0', out)
            self.assertEqual({p for p in self.private.rglob('*') if p.is_file()}, {shared, self.report})
            self.assertFalse(self.target.exists())
            self.assertEqual(self.csv_rows()[-2]['detail'], '0')
            out, _ = self.run_mode('--apply')
        self.assertIn('TV accounts imported: 0', out)
        self.assertEqual(self.users(), {})
        self.assertTrue(self.final.is_file())
        with site_store.connect(self.target) as db:
            self.assertEqual(db.execute('SELECT name, link FROM tools WHERE builtin = 1').fetchone()['link'], '/tools/date/')
        backups = list(self.backups.glob('*/restore.json'))
        self.assertEqual(len(backups), 1)
        restore_manifest = backups[0].read_text(encoding='ascii')
        self.assertIsNone(json.loads(restore_manifest)['database_backup'])
        self.assertNotIn(shared.name, restore_manifest)
        self.assertNotIn('plain-synthetic-shared-password', restore_manifest)

    def test_deterministic_names_formula_escape_and_admin_not_overwritten(self):
        site_store.initialize(self.target)
        self.add_existing('admin', role='admin')
        self.add_existing('alice_2')
        self.add_existing('abcdefghijklmnopqrst')
        row = self.active_row()
        salt, digest = row['salt'], row['hash']
        self.admin.write_text(f'{salt}:{digest}\n', encoding='ascii')
        self.legacy_json({'alice': row, 'Alice': row, 'ALICE': row, 'admin': row,
                          'a': row, 'A___B': row, '中文': row, '+SUM(1,2)': row,
                          'abcdefghijklmnopqrst-tail': row, 'alice_3': row})
        before = self.target.read_bytes()
        self.run_mode('--preflight')
        self.assertEqual(self.target.read_bytes(), before)
        self.assertFalse(self.backups.exists())
        accounts = {(r['source'], r['old_name']): r for r in self.csv_rows() if r['kind'] == 'account'}
        self.assertEqual(accounts['admin-verifier', 'admin']['status'], 'skipped-existing-admin')
        mapped = {old: row['new_name'] for (source, old), row in accounts.items() if source == 'portal-tv'}
        self.assertEqual(mapped, {'alice': 'alice', 'Alice': 'alice_5', 'ALICE': 'alice_4', 'admin': 'admin_2',
                                  'a': 'a__', 'A___B': 'a_b', '中文': 'user', "'+SUM(1,2)": '_sum_1_2_',
                                  'abcdefghijklmnopqrst-tail': 'abcdefghijklmnopqr_2', 'alice_3': 'alice_3'})
        self.run_mode('--apply')
        users = self.users()
        self.assertEqual(users['admin']['nickname'], 'Existing')
        self.assertIsNone(users['admin']['password_hash'])
        self.assertEqual(users['admin_2']['role'], 'user')
        self.assertEqual(users['abcdefghijklmnopqr_2']['nickname'], 'abcdefghijklmnopqrst')
        self.assertTrue(site_auth.verify_password('fixture-passphrase', users['alice_4']['password_hash']))
        for path in (self.report, self.final):
            report = path.read_text(encoding='utf-8-sig')
            for forbidden in (salt, digest, row['revision'], 'fixture-passphrase'):
                self.assertNotIn(forbidden, report)

    def test_admin_viewer_verifiers_disabled_and_reset(self):
        good = self.active_row()
        self.admin.write_text(f"{good['salt']}:{good['hash']}\n", encoding='ascii')
        self.legacy_json({'on-one': good, 'off': dict(good, enabled=False),
                          'bad': dict(good, hash='unusable-secret-record', enabled=False),
                          'future': dict(good, algorithm='other')})
        self.run_mode('--preflight')
        self.run_mode('--apply')
        rows = self.users()
        for name in ('admin', 'on_one', 'off'):
            self.assertEqual(rows[name]['password_hash'], f"{good['salt']}:{good['hash']}")
            self.assertTrue(site_auth.verify_password('fixture-passphrase', rows[name]['password_hash']))
            self.assertEqual(rows[name]['needs_password_reset'], 0)
            self.assertGreater(rows[name]['created_at'], 1_700_000_000)
        self.assertEqual(rows['admin']['role'], 'admin')
        self.assertEqual(rows['off']['status'], 'disabled')
        self.assertEqual(rows['bad']['status'], 'disabled')
        for name, role in (('admin', 'admin'), ('on_one', 'user')):
            token = site_auth.login(self.target, name, 'fixture-passphrase')
            self.assertEqual(site_auth.session(self.target, token)['role'], role)
        for name in ('off', 'bad', 'future'):
            with self.assertRaises(ValueError):
                site_auth.login(self.target, name, 'fixture-passphrase')
        for name in ('bad', 'future'):
            self.assertIsNone(rows[name]['password_hash'])
            self.assertEqual(rows[name]['needs_password_reset'], 1)
        self.assertNotIn('unusable-secret-record', self.final.read_text(encoding='utf-8-sig'))
        backed_up_json = next(self.backups.glob('*/*-tv-accounts.json'))
        self.assertEqual(backed_up_json.read_bytes(), self.portal.read_bytes())

    def test_malformed_admin_is_not_a_password(self):
        self.admin.write_bytes(b'\xffnot-a-verifier')
        self.run_mode('--preflight')
        self.run_mode('--apply')
        admin = self.users()['admin']
        self.assertIsNone(admin['password_hash'])
        self.assertEqual(admin['needs_password_reset'], 1)
        self.assertEqual(next(self.backups.glob('*/*-admin-verifier.txt')).read_bytes(), self.admin.read_bytes())

    def test_different_sources_report_both_and_block_apply(self):
        os.environ['LUNARIA_TV_ACCOUNTS_FILE'] = str(self.override)
        row = self.active_row()
        self.legacy_json({'portal_viewer': row})
        self.legacy_json({'overridden_viewer': row}, self.override)
        self.run_mode('--preflight', expected=1)
        rows = self.csv_rows()
        account_names = {(r['source'], r['old_name']) for r in rows if r['kind'] == 'account'}
        self.assertEqual(account_names, {('portal-tv', 'portal_viewer'), ('tv-override', 'overridden_viewer')})
        self.assertEqual(rows[-1]['status'], 'blocked')
        self.run_mode('--apply', expected=1)
        self.assertFalse(self.target.exists())
        self.assertFalse(self.backups.exists())

    def test_identical_sources_import_only_once(self):
        os.environ['LUNARIA_TV_ACCOUNTS_FILE'] = str(self.override)
        self.legacy_json({'viewer': self.active_row()})
        self.override.write_bytes(self.portal.read_bytes())
        self.run_mode('--preflight')
        self.run_mode('--apply')
        self.assertEqual(set(self.users()), {'viewer'})
        self.assertEqual(len([r for r in self.csv_rows() if r['kind'] == 'source']), 3)

    def test_malformed_envelope_is_blocking_not_silent_zero(self):
        self.portal.write_text('{"version":1,"managed":false,"accounts":{"x":{},"x":{}}}', encoding='ascii')
        self.run_mode('--preflight', expected=1)
        self.assertIn('invalid', {r['status'] for r in self.csv_rows()})
        self.run_mode('--apply', expected=1)
        self.assertFalse(self.target.exists())

    def test_changed_target_sources_config_and_edited_report_require_preflight(self):
        site_store.initialize(self.target)
        self.legacy_json({'viewer': self.active_row()})
        self.run_mode('--preflight')
        original = self.portal.read_bytes()
        self.portal.write_bytes(original + b'\n')
        self.run_mode('--apply', expected=1)
        self.portal.write_bytes(original)
        with patch.dict(os.environ, {'LUNARIA_TV_ACCOUNTS_FILE': str(self.override)}):
            self.run_mode('--apply', expected=1)
        reviewed = self.report.read_bytes()
        self.report.write_bytes(reviewed + b'edited')
        self.run_mode('--apply', expected=1)
        self.report.write_bytes(reviewed)
        self.add_existing('registered')
        self.run_mode('--apply', expected=1)
        self.assertFalse(self.backups.exists())
        self.assertEqual(set(self.users()), {'registered'})

    def test_sqlite_backup_restorable_then_rerun_rejected(self):
        site_store.initialize(self.target)
        self.add_existing('registered')
        self.legacy_json({'viewer': self.active_row()})
        self.run_mode('--preflight')
        self.run_mode('--apply')
        backup = next(self.backups.glob('*/destination.sqlite3'))
        self.assertEqual(set(self.users(backup)), {'registered'})
        self.assertEqual(set(self.users()), {'registered', 'viewer'})
        _, stderr = self.run_mode('--apply', expected=1)
        self.assertIn('already completed', stderr)
        self.run_mode('--preflight', expected=1, report=self.report.with_name('rerun.csv'))
        self.assertEqual(len(list(self.backups.iterdir())), 1)

    def test_failed_insert_rolls_back_every_user_and_marker_leaving_backup(self):
        site_store.initialize(self.target)
        self.add_existing('registered')
        row = self.active_row()
        self.legacy_json({'first': row, 'last': row})
        with site_store.connect(self.target) as db:
            db.execute('''CREATE TRIGGER test_failure BEFORE INSERT ON users WHEN NEW.username = 'last'
                          BEGIN SELECT RAISE(ABORT, 'secret-looking sqlite diagnostic'); END''')
        self.run_mode('--preflight')
        _, stderr = self.run_mode('--apply', expected=1)
        self.assertNotIn('secret-looking', stderr)
        self.assertEqual(set(self.users()), {'registered'})
        self.assertFalse(self.final.exists())
        self.assertEqual(set(self.users(next(self.backups.glob('*/destination.sqlite3')))), {'registered'})
        with site_store.connect(self.target) as db:
            self.assertEqual(db.execute('PRAGMA application_id').fetchone()[0], 0)

    def test_absent_destination_not_published_after_failed_import(self):
        self.legacy_json({'viewer': self.active_row()})
        self.run_mode('--preflight')
        real_insert = migrate_site._insert

        def fail_after_insert(db, snapshot):
            real_insert(db, snapshot)
            raise sqlite3.OperationalError('synthetic failure')

        with patch.object(migrate_site, '_insert', side_effect=fail_after_insert):
            self.run_mode('--apply', expected=1)
        self.assertFalse(self.target.exists())
        self.assertFalse(self.final.exists())
        self.assertTrue(list(self.backups.glob('*/restore.json')))

    def test_report_cannot_be_public_or_clobber_app_data(self):
        report = self.root / 'public.csv'
        self.run_mode('--preflight', expected=1, report=report)
        self.assertFalse(report.exists())
        with patch.dict(os.environ, {'LUNARIA_SITE_DB': str(self.report)}):
            self.run_mode('--preflight', expected=1)
        self.assertFalse(self.report.exists())
        self.run_mode('--preflight')
        original = self.report.read_bytes()
        self.run_mode('--preflight', expected=1)
        self.assertEqual(self.report.read_bytes(), original)

    def test_concurrent_migration_cannot_take_same_lock(self):
        self.run_mode('--preflight')
        config = migrate_site._config(self.report, self.root)
        with migrate_site._lock(config):
            _, stderr = self.run_mode('--apply', expected=1)
            self.assertIn('Another migration', stderr)
        self.assertFalse(self.backups.exists())
        self.assertFalse(self.target.exists())
        self.run_mode('--apply')

    def test_source_change_during_import_rolls_back_after_backup(self):
        site_store.initialize(self.target)
        self.legacy_json({'viewer': self.active_row()})
        reviewed_source = self.portal.read_bytes()
        self.run_mode('--preflight')
        real_insert = migrate_site._insert

        def change_source(db, snapshot):
            real_insert(db, snapshot)
            self.portal.write_bytes(reviewed_source + b'\n')

        with patch.object(migrate_site, '_insert', side_effect=change_source):
            self.run_mode('--apply', expected=1)
        self.assertEqual(self.users(), {})
        self.assertFalse(self.final.exists())
        self.assertEqual(next(self.backups.glob('*/*-tv-accounts.json')).read_bytes(), reviewed_source)

    def test_wal_target_rejected_without_sidecar_changes(self):
        site_store.initialize(self.target)
        with site_store.connect(self.target) as db:
            db.execute('PRAGMA journal_mode=WAL')
            self.assertEqual(db.execute('PRAGMA journal_mode').fetchone()[0], 'wal')
        before = {p.name: p.read_bytes() for p in self.private.iterdir()}
        self.run_mode('--preflight', expected=1)
        self.assertEqual({p.name: p.read_bytes() for p in self.private.iterdir()}, before)


if __name__ == '__main__':
    unittest.main()
