"""Account transactions and forms, always against a fresh temporary private directory."""
import hashlib
import json
import secrets
import tempfile
import unittest
from concurrent.futures import ThreadPoolExecutor
from html.parser import HTMLParser
from pathlib import Path
from unittest.mock import patch

import tv_accounts as tv


class Forms(HTMLParser):
    def __init__(self, page):
        super().__init__()
        self.forms = []
        self.inputs = []
        self.feed(page)

    def handle_starttag(self, tag, attrs):
        if tag == 'form':
            self.forms.append(dict(attrs))
        if tag == 'input':
            self.inputs.append(dict(attrs))


class AccountsTest(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.path = Path(temp.name) / 'private' / 'accounts.json'
        self.password = secrets.token_urlsafe(24)

    def create(self, name='View.Me'):
        tv.update(self.path, dict(action='create', username=name, password=self.password))

    def state(self):
        return json.loads(self.path.read_bytes())

    def test_missing_then_create(self):
        self.assertIn('旧密码登录', tv.render(self.path))
        self.assertFalse(self.path.parent.exists())
        self.create(' View.Me ')
        state = self.state()
        self.assertEqual(set(state), {'version', 'managed', 'accounts'})
        self.assertEqual(state['version'], 1)
        self.assertIs(state['managed'], False)
        row = state['accounts']['view.me']
        self.assertEqual(set(row), {'salt', 'hash', 'enabled', 'revision'})
        self.assertIs(row['enabled'], True)
        self.assertEqual(len(bytes.fromhex(row['salt'])), 16)
        self.assertEqual(row['hash'], hashlib.scrypt(self.password.encode(), salt=bytes.fromhex(row['salt']),
                                                   n=16384, r=8, p=1, dklen=32).hex())
        self.assertNotIn(self.password, self.path.read_text())
        page = tv.render(self.path)
        for secret in (self.password, row['hash'], row['salt'], row['revision']):
            self.assertNotIn(secret, page)
        html = Forms(page)
        self.assertEqual(len(html.forms), 4)
        self.assertTrue(all(f == {'method': 'post', 'action': '/admin/tv-accounts'} for f in html.forms))
        self.assertTrue(all('value' not in i for i in html.inputs if i.get('type') == 'password'))

    def test_rejected_fields_never_change_file(self):
        self.create()
        saved = self.path.read_bytes()
        for fields in [dict(action='create', username=n, password=self.password)
                       for n in ('VIEW.ME', '<bad>', '../x', 'Ａ', 'K', 'AdMiN', 'x' * 33)] + [
            dict(action='reset', username='missing', password=self.password),
            dict(action='reset', username='view.me', password='x' * 11),
            dict(action='reset', username='view.me', password='x' * 129),
            dict(action='create', username='me', password=self.password, role='admin'),
            dict(action='unknown')]:
            with self.assertRaises(ValueError) as caught:
                tv.update(self.path, fields)
            self.assertNotIn(self.password, str(caught.exception))
            self.assertEqual(self.path.read_bytes(), saved)

    def test_revisions_and_lockout_guards(self):
        with self.assertRaises(ValueError):
            tv.update(self.path, {'action': 'managed'})
        self.assertFalse(self.path.exists())
        self.create('a')
        self.create('b')
        revisions = lambda: {k: v['revision'] for k, v in self.state()['accounts'].items()}
        old = revisions()
        tv.update(self.path, dict(action='managed'))
        managed = revisions()
        self.assertTrue(all(managed[k] != old[k] for k in old))
        tv.update(self.path, dict(action='disable', username='a'))
        disabled = revisions()
        self.assertNotEqual(managed['a'], disabled['a'])
        saved = self.path.read_bytes()
        with self.assertRaises(ValueError):
            tv.update(self.path, dict(action='disable', username='b'))
        self.assertEqual(saved, self.path.read_bytes())
        tv.update(self.path, dict(action='reset', username='a', password=secrets.token_urlsafe(24)))
        reset = revisions()
        self.assertNotEqual(disabled['a'], reset['a'])
        self.assertFalse(self.state()['accounts']['a']['enabled'])
        tv.update(self.path, dict(action='enable', username='a'))
        enabled = revisions()
        self.assertNotEqual(reset['a'], enabled['a'])
        self.assertEqual(managed['b'], enabled['b'])
        tv.update(self.path, dict(action='legacy'))
        legacy = revisions()
        self.assertTrue(all(enabled[k] != legacy[k] for k in old))
        self.assertFalse(self.state()['managed'])

    def test_corrupt_files_stay_untouched(self):
        self.path.parent.mkdir()
        for raw in (b'\xff', b'{', b'null', b'{"version":true,"managed":false,"accounts":{}}',
                    b'{"version":1,"version":1,"managed":false,"accounts":{}}',
                    b'{"version":1,"managed":true,"accounts":{}}',
                    b'{"version":1,"managed":false,"accounts":{"<x>":{}}}'):
            self.path.write_bytes(raw)
            with self.assertRaises(tv.InvalidStore):
                tv.render(self.path)
            with self.assertRaises(tv.InvalidStore):
                self.create()
            self.assertEqual(self.path.read_bytes(), raw)

    def test_atomic_commit_failure(self):
        self.create()
        saved = self.path.read_bytes()
        files = set(self.path.parent.iterdir())
        with patch.object(tv.os, 'replace', side_effect=PermissionError), self.assertRaises(PermissionError):
            tv.update(self.path, dict(action='managed'))
        self.assertEqual(self.path.read_bytes(), saved)
        self.assertEqual(set(self.path.parent.iterdir()), files)

    def test_concurrent_writers_preserve_distinct_accounts(self):
        names = ('alice', 'bob', 'eve')
        with ThreadPoolExecutor(max_workers=len(names)) as pool:
            list(pool.map(self.create, names))
        self.assertEqual(set(self.state()['accounts']), set(names))


if __name__ == '__main__':
    unittest.main()
