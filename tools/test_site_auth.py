"""Storage and authentication checks using only fresh temporary databases."""

import hashlib
import secrets
import sqlite3
import tempfile
import unittest
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from unittest.mock import patch

import site_auth as auth
import site_store as store


class SiteAuthTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.path = Path(temp.name) / 'private' / 'site.sqlite'
        self.password = secrets.token_urlsafe(12)
        store.initialize(self.path)

    def register(self):
        return auth.register(self.path, username=' Visitor_1 ', nickname=' 夜行者 ', password=self.password)

    def test_schema_seed_is_idempotent_and_cannot_be_deleted(self):
        with store.connect(self.path) as db:
            self.assertEqual(db.execute('PRAGMA foreign_keys').fetchone()[0], 1)
            self.assertGreater(db.execute('PRAGMA busy_timeout').fetchone()[0], 0)
            self.assertEqual(db.execute('PRAGMA user_version').fetchone()[0], 2)
            seed = db.execute('SELECT id,builtin,status,name,description FROM tools WHERE link=?', ('/tools/date/',)).fetchone()
            self.assertEqual(tuple(seed)[1:], (1, 'published', '日子计算器', '计算两个日期相隔的天数。'))
            db.execute("UPDATE tools SET name='edited', status='draft' WHERE id=?", (seed['id'],))
        store.initialize(self.path)
        with store.connect(self.path) as db:
            self.assertEqual([tuple(x) for x in db.execute('SELECT name,status FROM tools')], [('edited', 'draft')])
        for query in ('DELETE FROM tools WHERE id=?', 'UPDATE tools SET builtin=0 WHERE id=?'):
            with self.assertRaises(sqlite3.IntegrityError), store.connect(self.path) as db:
                db.execute(query, (seed['id'],))

    def test_unknown_schema_version_is_not_modified(self):
        new_db = self.path.with_name('future.sqlite')
        with store.connect(new_db) as db:
            db.execute('PRAGMA user_version = 99')
        with self.assertRaises(ValueError):
            store.initialize(new_db)
        with store.connect(new_db) as db:
            self.assertEqual(db.execute('PRAGMA user_version').fetchone()[0], 99)
            self.assertEqual(db.execute('SELECT COUNT(*) FROM sqlite_master').fetchone()[0], 0)

    def test_database_path_and_connection_rollback(self):
        with patch.dict('os.environ', {'LUNARIA_SITE_DB': str(self.path)}):
            self.assertEqual(store.database_path(), self.path)
        with patch.dict('os.environ', {}, clear=True):
            self.assertEqual(store.database_path(), store.DEFAULT_DB)
        with self.assertRaisesRegex(ValueError, 'rollback'), store.connect(self.path) as db:
            db.execute("UPDATE tools SET name='rolled back'")
            raise ValueError('rollback')
        with self.assertRaises(sqlite3.ProgrammingError):
            db.execute('SELECT 1')
        with store.connect(self.path) as reopened:
            self.assertNotEqual(reopened.execute('SELECT name FROM tools').fetchone()[0], 'rolled back')

    def test_validation_and_legacy_verifier(self):
        self.assertEqual(auth.normalize_username(' ABC_123 '), 'abc_123')
        for invalid in ('ab', 'a.b', 'a-b', 'aKb', 'a' * 21):
            with self.subTest(invalid=invalid), self.assertRaises(ValueError):
                auth.normalize_username(invalid)
        for invalid in ('\n姓名', '控制\0字符', 'x' * 21, '  '):
            with self.subTest(invalid=invalid), self.assertRaises(ValueError):
                auth.nickname(invalid)
        for invalid in ('       \t', '12345', 'x' * 129, 'x' * 7 + '\ud800'):
            with self.subTest(invalid=invalid), self.assertRaises(ValueError):
                auth.hash_password(invalid)
        salt = secrets.token_bytes(16)
        legacy = salt.hex() + ':' + hashlib.scrypt(self.password.encode(), salt=salt, n=16384, r=8, p=1, dklen=32).hex()
        self.assertTrue(auth.verify_password(self.password, legacy))
        for invalid in (None, '', legacy + ':extra', 'z' * len(legacy)):
            self.assertFalse(auth.verify_password(self.password, invalid))
        self.assertTrue(auth.verify_password('482631', auth.hash_password('482631')))

    def test_register_login_rotates_and_stores_only_hash(self):
        first = self.register()
        account = auth.session(self.path, first)
        self.assertEqual((account['username'], account['nickname'], account['role']), ('visitor_1', '夜行者', 'user'))
        self.assertNotIn('password_hash', account)
        with store.connect(self.path) as db:
            digest, version = db.execute('SELECT token_hash,session_version FROM sessions').fetchone()
            self.assertEqual(digest, hashlib.sha256(first.encode('ascii')).hexdigest())
            self.assertEqual(version, 1)
        with self.assertRaises(ValueError):
            auth.login(self.path, 'VISITOR_1', self.password + 'x', previous_token=first)
        self.assertIsNotNone(auth.session(self.path, first))
        second = auth.login(self.path, 'VISITOR_1', self.password, previous_token=first)
        self.assertNotEqual(first, second)
        self.assertEqual(auth.csrf(first), auth.csrf(first))
        self.assertNotEqual(auth.csrf(first), auth.csrf(second))
        self.assertIsNone(auth.session(self.path, first))
        self.assertEqual(auth.session(self.path, second)['id'], account['id'])
        auth.logout(self.path, second)
        self.assertIsNone(auth.session(self.path, second))

    def test_disable_version_reset_and_expiry(self):
        with patch.object(auth.time, 'time', return_value=100):
            token = self.register()
        with patch.object(auth.time, 'time', return_value=100 + auth.SESSION_SECONDS):
            self.assertIsNone(auth.session(self.path, token))
            token = auth.login(self.path, 'visitor_1', self.password)
            with store.connect(self.path) as db:
                self.assertEqual(db.execute('SELECT COUNT(*) FROM sessions').fetchone()[0], 1)
                db.execute("UPDATE users SET status='disabled'")
            self.assertIsNone(auth.session(self.path, token))
            with self.assertRaises(ValueError):
                auth.login(self.path, 'visitor_1', self.password)
            with store.connect(self.path) as db:
                db.execute("UPDATE users SET status='active', session_version=session_version+1")
            self.assertIsNone(auth.session(self.path, token))
            token = auth.login(self.path, 'visitor_1', self.password)
            with store.connect(self.path) as db:
                db.execute('UPDATE users SET needs_password_reset=1, password_hash=NULL')
            self.assertIsNone(auth.session(self.path, token))
            with self.assertRaises(ValueError):
                auth.login(self.path, 'visitor_1', self.password)

    def test_reserved_admin_is_bootstrap_only(self):
        with self.assertRaises(ValueError):
            auth.register(self.path, ' ADMIN ', '不是管理员', self.password)
        auth.initialize_admin(self.path, self.password)
        with self.assertRaises(ValueError):
            auth.initialize_admin(self.path, self.password + 'changed')
        admin_token = auth.login(self.path, 'ADMIN', self.password)
        self.assertEqual(auth.session(self.path, admin_token)['role'], 'admin')
        with self.assertRaises(sqlite3.IntegrityError), store.connect(self.path) as db:
            db.execute("INSERT INTO users(username,nickname,role,needs_password_reset,created_at) VALUES ('another','a','admin',1,0)")

    def test_concurrent_registration_creates_one_account_and_one_session(self):
        def attempt():
            try:
                return self.register()
            except ValueError:
                return None

        with ThreadPoolExecutor(max_workers=2) as workers:
            successes = [token for token in workers.map(lambda _: attempt(), range(2)) if token is not None]
        self.assertEqual(len(successes), 1)
        with store.connect(self.path) as db:
            self.assertEqual(db.execute('SELECT COUNT(*) FROM users').fetchone()[0], 1)
            self.assertEqual(db.execute('SELECT COUNT(*) FROM sessions').fetchone()[0], 1)

    def test_account_and_comment_foreign_keys(self):
        user_id = auth.session(self.path, self.register())['id']
        with store.connect(self.path) as db:
            root = db.execute('INSERT INTO comments(author_id,body,created_at) VALUES (?,?,0)', (user_id, 'root')).lastrowid
            reply = db.execute('INSERT INTO comments(root_id,reply_to_id,body,created_at) VALUES (?,?,?,0)', (root, root, 'reply')).lastrowid
            db.execute('DELETE FROM users WHERE id=?', (user_id,))
            self.assertEqual(db.execute('SELECT COUNT(*) FROM sessions').fetchone()[0], 0)
            self.assertIsNone(db.execute('SELECT author_id FROM comments WHERE id=?', (root,)).fetchone()[0])
            db.execute('DELETE FROM comments WHERE id=?', (root,))
            self.assertEqual(tuple(db.execute('SELECT root_id,reply_to_id FROM comments WHERE id=?', (reply,)).fetchone()), (None, None))

    def test_rate_limit_fails_closed_at_capacity_and_expires_keys(self):
        limiter = auth.RateLimit(2, 30, max_keys=2)
        with patch.object(auth.time, 'monotonic', return_value=100) as clock:
            self.assertTrue(limiter.allow('a'))
            self.assertTrue(limiter.allow('a'))
            self.assertFalse(limiter.allow('a'))
            self.assertTrue(limiter.allow('b'))
            self.assertFalse(limiter.allow('c'))
            clock.return_value = 130
            self.assertTrue(limiter.allow('c'))

    def test_v1_database_migrates_to_v2_with_login_logs(self):
        v1_db = self.path.with_name('v1.sqlite')
        store.initialize(v1_db)
        with store.connect(v1_db) as db:
            db.execute('DROP TABLE login_logs')
            db.execute('PRAGMA user_version = 1')
        store.initialize(v1_db)
        with store.connect(v1_db) as db:
            self.assertEqual(db.execute('PRAGMA user_version').fetchone()[0], 2)
            row = db.execute("SELECT name FROM sqlite_master WHERE type='table' AND name='login_logs'").fetchone()
            self.assertIsNotNone(row)

    def test_login_logs_record_success_only_and_multiple_logins(self):
        first = self.register()
        with self.assertRaises(ValueError):
            auth.login(self.path, 'visitor_1', 'wrong-password', ip='1.2.3.4', user_agent='BadBot/1.0')
        with store.connect(self.path) as db:
            self.assertEqual(db.execute('SELECT COUNT(*) FROM login_logs').fetchone()[0], 0)
        second = auth.login(self.path, 'visitor_1', self.password, first, ip='203.0.113.10', user_agent='Mozilla/5.0 Chrome/131.0.0.0 Windows')
        auth.login(self.path, 'visitor_1', self.password, second, ip='203.0.113.11', user_agent='Mozilla/5.0 Safari/605.1.15 iPhone')
        with store.connect(self.path) as db:
            rows = [dict(r) for r in db.execute('SELECT username, nickname, ip, user_agent FROM login_logs ORDER BY id')]
        self.assertEqual(len(rows), 2)
        self.assertEqual(rows[0]['ip'], '203.0.113.10')
        self.assertEqual(rows[1]['ip'], '203.0.113.11')
        self.assertEqual(rows[0]['nickname'], '夜行者')

    def test_touch_daily_login_deduplicates_within_same_day(self):
        token = self.register()
        user = auth.session(self.path, token)
        with patch.object(auth.time, 'time', return_value=1765764000):  # 2025-12-15
            self.assertTrue(auth.touch_daily_login(self.path, user, ip='198.51.100.1', user_agent='Chrome/131.0 Windows'))
            self.assertFalse(auth.touch_daily_login(self.path, user, ip='198.51.100.1', user_agent='Chrome/131.0 Windows'))
        with patch.object(auth.time, 'time', return_value=1765764000 + 86400):  # next day
            self.assertTrue(auth.touch_daily_login(self.path, user, ip='198.51.100.2', user_agent='Safari/604.1 iPhone'))
        with store.connect(self.path) as db:
            ips = [r['ip'] for r in db.execute('SELECT ip FROM login_logs ORDER BY id')]
        self.assertEqual(ips, ['198.51.100.1', '198.51.100.2'])
