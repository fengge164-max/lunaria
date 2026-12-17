"""Exercise the unified portal over loopback HTTP with a fresh SQLite database."""

import gzip
import json
import secrets
import time
import unittest
from collections import namedtuple
from html.parser import HTMLParser
from http.client import HTTPConnection
from http.cookies import SimpleCookie
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Thread
from unittest.mock import patch
from urllib.parse import urlencode, urlsplit

import site_auth
import site_store
from portal import Portal


SESSION = '/api/site/session'
COMMENTS = '/api/site/comments'
TOOLS = '/api/site/tools'
TV_HEALTH = '/tv/api/lunaria-health'
TV_NAV = {'Accept': 'text/html,application/xhtml+xml,*/*;q=0.8',
          'Sec-Fetch-Mode': 'navigate', 'Sec-Fetch-Dest': 'document'}
TV_BODY = b'{"fixture":"local TV"}'
TOOL_FIELDS = {
    'name': 'Local test tool', 'description': 'Catalog fixture', 'icon': 'tool',
    'link': 'https://tools.example.invalid/example', 'open_mode': 'window', 'status': 'draft',
}


class Response(namedtuple('Response', 'status headers body')):
    def json(self):
        return json.loads(self.body)


class Client:
    def __init__(self, address):
        self.address = address
        self.origin = f'http://{address[0]}:{address[1]}'
        self.cookies = SimpleCookie()
        self.csrf = None

    def request(self, method, path, *, data=None, form=None, csrf=True, headers=None):
        req_headers = dict(headers or {})
        headers = req_headers
        body = None
        if self.cookies:
            headers['Cookie'] = '; '.join(f'{c.key}={c.coded_value}' for c in self.cookies.values())
        if method not in ('GET', 'HEAD'):
            headers['Origin'] = self.origin
            if csrf and self.csrf is not None and form is None:
                headers['X-CSRF-Token'] = self.csrf
        if form is not None:
            fields = dict(form)
            if csrf and self.csrf is not None:
                fields['csrf'] = self.csrf
            body = urlencode(fields)
            headers['Content-Type'] = 'application/x-www-form-urlencoded'
        elif data is not None:
            body = json.dumps(data).encode('utf-8')
            headers['Content-Type'] = 'application/json'
        conn = HTTPConnection(*self.address, timeout=5)
        try:
            conn.request(method, path, body=body, headers=headers)
            with conn.getresponse() as reply:
                for value in reply.headers.get_all('Set-Cookie', []):
                    for name, cookie in SimpleCookie(value).items():
                        if cookie['max-age'] == '0':
                            self.cookies.pop(name, None)
                        else:
                            self.cookies[name] = cookie
                return Response(reply.status, reply.headers, reply.read())
        finally:
            conn.close()


class AdminHTML(HTMLParser):
    def __init__(self, body):
        super().__init__()
        self.anchors = []
        self.post_actions = []
        self.feed(body.decode('utf-8'))
        self.close()

    def handle_starttag(self, tag, attrs):
        attrs = dict(attrs)
        if tag == 'a':
            self.anchors.append(attrs)
        elif tag == 'form' and attrs.get('method', '').lower() == 'post':
            self.post_actions.append(attrs.get('action', ''))


class PortalAdminTest(unittest.TestCase):
    def start_server(self, handler):
        server = ThreadingHTTPServer(('127.0.0.1', 0), handler)
        self.addCleanup(server.server_close)
        thread = Thread(target=server.serve_forever, kwargs={'poll_interval': 0.05}, daemon=True)
        thread.start()
        self.addCleanup(thread.join)
        self.addCleanup(server.shutdown)
        return server

    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        directory = Path(temp.name)
        database = directory / 'site.sqlite3'
        site_store.initialize(database)
        self.admin_password = secrets.token_urlsafe(16)
        site_auth.initialize_admin(database, self.admin_password)
        self.user_password = secrets.token_urlsafe(16)
        fixture_key = secrets.token_hex(32)
        key_file = directory / 'tv-gate.key'
        key_file.write_text(fixture_key, encoding='ascii')

        class LocalTV(BaseHTTPRequestHandler):
            def log_message(self, *args):
                pass

            def do_GET(self):
                if self.path not in (TV_HEALTH, '/tv/') or self.headers.get('X-Lunaria-TV-Gate') != fixture_key:
                    self.send_error(404)
                    return
                self.send_response(200 if self.path == TV_HEALTH else 503)
                self.send_header('Content-Type', 'application/json')
                self.send_header('Content-Length', str(len(TV_BODY)))
                self.end_headers()
                self.wfile.write(TV_BODY)

        upstream = self.start_server(LocalTV)

        class LocalPortal(Portal):
            db = database
            site_origin = None
            cookie_secure = False
            tv_key = key_file
            tv_port = upstream.server_port
            aihot_admin_url = ''
            # Use production thresholds without sharing counters across tests.
            account_limits = {name: (site_auth.RateLimit(limit, 60), site_auth.RateLimit(limit, 60))
                              for name, limit in (('login', 10), ('register', 5))}

            def log_message(self, *args):
                pass

        self.handler = LocalPortal
        self.server = self.start_server(LocalPortal)

    def expect(self, client, status, method, path, **kwargs):
        reply = client.request(method, path, **kwargs)
        self.assertEqual(reply.status, status, f'{method} {path}: {reply.body[:300]!r}')
        return reply

    def session(self, client):
        state = self.expect(client, 200, 'GET', SESSION).json()
        self.assertRegex(state['csrf'], r'^[a-f0-9]{64}$')
        client.csrf = state['csrf']
        return state['user']

    def guest(self):
        client = Client(self.server.server_address)
        self.assertIsNone(self.session(client))
        self.assertEqual(set(client.cookies), {'lunaria_prelogin'})
        return client

    def authenticate(self, action, fields, role, *, status=200, client=None):
        client = client if client is not None else self.guest()
        reply = self.expect(client, status, 'POST', f'/api/site/{action}', data=fields)
        if status != 200:
            self.assertIsNone(reply.headers.get('Set-Cookie'))
            self.assertIsNone(self.session(client))
            return client, None
        user = self.session(client)
        self.assertEqual((user, client.csrf), (reply.json()['user'], reply.json()['csrf']))
        self.assertEqual(user['role'], role)
        self.assertEqual(set(client.cookies), {'lunaria_session'})
        return client, user

    def signup(self, name, nickname):
        return self.authenticate('register', {
            'username': name, 'nickname': nickname, 'password': self.user_password,
        }, 'user')

    def login(self, name='admin', password=None, *, status=200):
        role = 'admin' if name == 'admin' else 'user'
        if password is None:
            password = self.admin_password if role == 'admin' else self.user_password
        return self.authenticate('login', {'username': name, 'password': password}, role, status=status)

    def admin_post(self, client, path, form):
        response = self.expect(client, 303, 'POST', f'/api/admin/{path}', form=form)
        self.assertEqual(response.headers['Location'], f'/admin/{path.split("/", 1)[0]}/')

    def post_comment(self, client, body, reply_to=None):
        data = {'body': body}
        if reply_to is not None:
            data['reply_to_id'] = reply_to
        return self.expect(client, 201, 'POST', COMMENTS, data=data).json()

    def assert_tv_access(self, client):
        self.assertEqual(self.expect(client, 200, 'GET', TV_HEALTH).body, TV_BODY)

    def assert_revoked(self, client):
        # Keep using the originally issued cookie and its CSRF token until all checks finish.
        self.assertIn('lunaria_session', client.cookies)
        self.expect(client, 401, 'GET', TV_HEALTH)
        page = self.expect(client, 303, 'GET', '/tv/')
        self.assertEqual(page.headers['Location'], '/account/?next=%2Ftv%2F')
        self.expect(client, 401, 'POST', COMMENTS, data={'body': 'This should not be posted'})
        self.expect(client, 403, 'GET', '/admin/users/')
        self.expect(client, 403, 'POST', '/api/admin/tools/create', form=TOOL_FIELDS)
        self.assertIsNone(self.session(client))

    def test_watch_health_probe_and_tv_session_boundary(self):
        class ReadyService(BaseHTTPRequestHandler):
            def log_message(self, *args):
                pass

            def do_GET(self):
                # A connected service still gets its full read budget, even if
                # the response takes longer than the loopback connect timeout.
                time.sleep(0.35)
                self.send_response(200)
                self.end_headers()

        service = self.start_server(ReadyService)
        port = service.server_port
        self.handler.watch_port = port
        self.handler.watch_origin = f'http://127.0.0.1:{port}'
        guest = self.guest()
        watch = self.expect(guest, 200, 'GET', '/api/services/watch')
        self.assertEqual(watch.json(), {'online': True, 'origin': self.handler.watch_origin})
        self.assertIn('no-store', watch.headers['Cache-Control'])
        with patch('portal.HTTPConnection') as probe:
            probe.return_value.connect.side_effect = TimeoutError
            self.assertFalse(self.expect(guest, 200, 'GET', '/api/services/watch').json()['online'])
        login = self.expect(guest, 303, 'GET', '/tv?s=test')
        self.assertEqual(login.headers['Location'], '/account/?next=%2Ftv%3Fs%3Dtest')
        self.expect(guest, 401, 'GET', '/tv/_next/static/app.js', headers={'Accept-Encoding': 'gzip'})

    def test_tv_compression_is_limited_to_full_static_chunks(self):
        class ChunkService(BaseHTTPRequestHandler):
            def log_message(self, *args):
                pass

            def do_GET(self):
                encoded = self.headers['Accept-Encoding'] == 'gzip'
                self.send_response(200)
                self.send_header('Vary', 'Accept-Encoding')
                self.send_header('Cache-Control', 'public, immutable')
                if encoded:
                    self.send_header('Content-Encoding', 'gzip')
                self.end_headers()
                self.wfile.write(gzip.compress(TV_BODY) if encoded else TV_BODY)

        self.handler.tv_port = self.start_server(ChunkService).server_port
        client, _ = self.signup('viewer', 'Viewer')
        chunk = '/tv/_next/static/a.js'
        for path, headers, encoded in (
            (chunk, {'Accept-Encoding': 'gzip'}, True),
            ('/tv/_next/static/b.css?v=2', {'Accept-Encoding': 'gzip'}, True),
            (chunk, {'Accept-Encoding': 'identity'}, False),
            (chunk, {'Accept-Encoding': 'gzip', 'Range': 'bytes=0-'}, False),
            (TV_HEALTH, {'Accept-Encoding': 'gzip'}, False),
        ):
            with self.subTest(path=path, headers=headers):
                reply = self.expect(client, 200, 'GET', path, headers=headers)
                self.assertEqual(reply.headers.get('Content-Encoding'), 'gzip' if encoded else None)
                self.assertEqual(gzip.decompress(reply.body) if encoded else reply.body, TV_BODY)
                self.assertEqual(reply.headers.get_all('Cache-Control'), ['private, no-store'])
                self.assertEqual(reply.headers['Vary'], 'Accept-Encoding')

    def test_tv_offline_document_keeps_login_and_retry_target(self):
        path = '/tv/watch?id=original%2Fid&episode=2'
        self.handler.tv_key = self.handler.tv_key.with_name('missing.key')
        guest = self.guest()
        redirect = self.expect(guest, 303, 'GET', path, headers=TV_NAV)
        self.assertEqual(redirect.headers['Location'], '/account/?' + urlencode({'next': path}))
        self.expect(guest, 401, 'GET', path, headers={**TV_NAV, 'RSC': '1'})
        member, _ = self.signup('tvviewer', 'TV viewer')
        page = self.expect(member, 503, 'GET', path, headers=TV_NAV)
        self.assertEqual(page.headers.get_content_type(), 'text/html')
        self.assertIn('no-store', page.headers['Cache-Control'])
        self.assertIn(b'/ui/inner-night.js', page.body)
        self.assertIn(b'/ui/inner-night.css', page.body)
        self.assertIn(b'STAR TV', page.body)
        self.assertNotIn(b'original%2Fid', page.body)
        # An empty relative URL retries the current document including its query.
        self.assertIn({'href': ''}, AdminHTML(page.body).anchors)

    def test_tv_offline_non_documents_keep_json(self):
        member, _ = self.login()
        self.handler.tv_key = self.handler.tv_key.with_name('missing.key')
        cases = [('/tv/', {}), ('/tv/', {'Accept': 'text/html'}), (TV_HEALTH, TV_NAV),
                 ('/tv/_next/static/app.js', TV_NAV), ('/tv/live?_rsc=abc', TV_NAV)]
        for key, value in [('Accept', '*/*'), ('Accept', 'application/json'),
                           ('Accept', 'text/html;q=0.00, */*'), ('Accept', 'text/x-component, text/html'),
                           ('Sec-Fetch-Mode', 'cors'), ('Sec-Fetch-Dest', 'iframe'), ('RSC', '1'),
                           ('Next-Router-Prefetch', '1'), ('Sec-Purpose', 'prefetch'), ('Range', 'bytes=0-')]:
            cases.append(('/tv/', {**TV_NAV, key: value}))
        for path, headers in cases:
            with self.subTest(path=path, headers=headers):
                reply = self.expect(member, 503, 'GET', path, headers=headers)
                self.assertEqual(reply.json(), {'error': 'TV 服务还未配置，请检查本地启动设置。'})
        for method in ('HEAD', 'POST'):
            reply = self.expect(member, 503, method, '/tv/', headers=TV_NAV, data={})
            self.assertEqual(reply.headers.get_content_type(), 'application/json')

    def test_tv_connection_errors_and_upstream_passthrough(self):
        member, _ = self.login()
        for error, status in [(ConnectionResetError, 502), (ConnectionRefusedError, 503)]:
            with self.subTest(error=error), patch('tv_gateway.http.client.HTTPConnection') as upstream:
                upstream.return_value.request.side_effect = error
                page = self.expect(member, status, 'GET', '/tv/', headers=TV_NAV)
                self.assertEqual(page.headers.get_content_type(), 'text/html')
                api = self.expect(member, status, 'GET', TV_HEALTH, headers=TV_NAV)
                self.assertEqual(api.headers.get_content_type(), 'application/json')
        self.assert_tv_access(member)
        upstream_error = self.expect(member, 503, 'GET', '/tv/', headers=TV_NAV)
        self.assertEqual(upstream_error.body, TV_BODY)

    def test_shared_tv_policy_access_and_atomic_publish(self):
        policy = '/tv/api/site-policy'
        page = '/admin/tv-sources/'
        save = '/api/admin/tv-sources/save'
        guest = self.guest()
        self.expect(guest, 401, 'GET', policy)
        admin, _ = self.login()
        member, _ = self.signup('sourceviewer', 'First viewer')
        second, _ = self.signup('secondviewer', 'Second viewer')
        self.expect(member, 403, 'GET', page)
        self.expect(member, 403, 'POST', save, form={})
        self.expect(member, 403, 'GET', '/tv/api/source-list')
        self.expect(member, 403, 'POST', '/tv/api/publish', data={})
        self.expect(admin, 403, 'POST', save, form={}, csrf=False)
        self.expect(admin, 403, 'POST', save, form={'csrf': 'wrong'}, csrf=False)
        self.handler.aihot_admin_url = 'https://ai.example.invalid/admin/'
        default = self.expect(member, 200, 'GET', policy)
        self.assertEqual(default.json(), {'configured': False, 'vod': [], 'live': [], 'downloadProxy': False})
        self.assertIn('no-store', default.headers['Cache-Control'])
        doc = self.expect(admin, 200, 'GET', page)
        self.assertIn("script-src 'self'", doc.headers['Content-Security-Policy'])
        self.assertIn(save, AdminHTML(doc.body).post_actions)
        links = [a.get('href') for a in AdminHTML(doc.body).anchors]
        self.assertLess(links.index(self.handler.aihot_admin_url), links.index(page))
        subscription = 'https://fixture.example.invalid/private-list'
        fields = {'vod': 'Shared | https://vod.example.invalid/api',
                  'live': 'Live | https://live.example.invalid/channels.m3u',
                  'subscriptions': subscription, 'downloadProxy': '1'}
        payload = {'sources': [{'name': 'Extra', 'url': 'https://extra.example.invalid/api'}], 'liveSources': []}
        with patch('tv_gateway.admin_source_list', return_value=payload) as fetch:
            response = self.expect(admin, 303, 'POST', save, form=fields)
            self.assertEqual(response.headers['Location'], page + '?saved=1')
            self.assertEqual(fetch.call_args.args[-1], subscription)
        shared = self.expect(member, 200, 'GET', policy)
        self.assertEqual(shared.json(), self.expect(second, 200, 'GET', policy).json())
        self.assertEqual(shared.json()['vod'][1]['name'], 'Extra')
        self.assertEqual(shared.json()['live'][0]['name'], 'Live')
        self.assertTrue(shared.json()['downloadProxy'])
        self.assertNotIn(subscription.encode(), shared.body)
        self.assertEqual(self.expect(member, 200, 'HEAD', policy).body, b'')
        with patch('tv_gateway.admin_source_list', side_effect=ValueError('offline')) as fetch:
            self.expect(admin, 303, 'POST', save, form=fields)
            fetch.assert_not_called()
            self.expect(admin, 400, 'POST', save, form={**fields, 'refresh': '1'})
        self.expect(admin, 400, 'POST', save, form={**fields, 'vod': 'Broken | ordinary-text'})
        with patch('tv_gateway.admin_source_list', return_value={'sources': 'bad', 'liveSources': []}):
            self.expect(admin, 400, 'POST', save, form={**fields, 'refresh': '1'})
        too_many = '\n'.join(f'Source {i} | https://src{i}.example.invalid/api' for i in range(50))
        self.expect(admin, 400, 'POST', save, form={**fields, 'vod': too_many})
        self.assertEqual(shared.json(), self.expect(member, 200, 'GET', policy).json())
        self.expect(admin, 303, 'POST', save, form={})
        self.assertEqual(self.expect(member, 200, 'GET', policy).json(), {**default.json(), 'configured': True})

    def test_signup_login_and_role_boundaries(self):
        guest = self.guest()
        self.expect(guest, 403, 'POST', '/api/site/register', csrf=False, data={
            'username': 'viewer', 'nickname': 'Viewer', 'password': self.user_password,
        })
        self.assertIsNone(self.session(guest))
        viewer, user = self.signup(' Viewer ', 'Viewer')
        self.assertEqual((user['username'], user['nickname']), ('viewer', 'Viewer'))
        cookie = viewer.cookies['lunaria_session']
        self.assertEqual((cookie['path'], cookie['samesite'].lower()), ('/', 'lax'))
        self.assertTrue(cookie['httponly'])
        self.login('viewer', self.user_password + '-wrong', status=401)
        logged_in, same_user = self.login('viewer')
        self.assertEqual(same_user, user)
        self.assert_tv_access(logged_in)
        admin, _ = self.login()
        redirect = self.expect(admin, 303, 'GET', '/admin/')
        self.assertEqual(redirect.headers['Location'], '/admin/users/')
        for section in ('users', 'comments', 'tools', 'aihot'):
            with self.subTest(section=section):
                path = f'/admin/{section}/'
                self.expect(guest, 403, 'GET', path)
                self.expect(viewer, 403, 'GET', path)
                self.expect(admin, 200, 'GET', path)
        self.expect(viewer, 403, 'POST', '/api/admin/tools/create', form=TOOL_FIELDS)

    def test_admin_form_logout_revokes_session(self):
        admin, _ = self.login()
        page = self.expect(admin, 200, 'GET', '/admin/users/')
        path = '/api/site/logout'
        self.assertIn(path, AdminHTML(page.body).post_actions)
        self.expect(admin, 403, 'POST', path, form={}, csrf=False)
        self.expect(admin, 200, 'GET', '/admin/users/')
        old_cookie = admin.cookies['lunaria_session']
        response = self.expect(admin, 303, 'POST', path, form={})
        self.assertEqual(response.headers['Location'], '/')
        self.assertNotIn('lunaria_session', admin.cookies)
        admin.cookies['lunaria_session'] = old_cookie
        self.assert_revoked(admin)

    def test_missing_csrf_blocks_admin_and_comment_writes(self):
        admin, _ = self.login()
        published = {**TOOL_FIELDS, 'status': 'published'}
        self.expect(admin, 403, 'POST', '/api/admin/tools/create', form=published, csrf=False)
        self.expect(admin, 403, 'POST', COMMENTS, data={'body': 'Missing token'}, csrf=False)
        self.assertEqual(self.expect(admin, 200, 'GET', COMMENTS).json()['threads'], [])
        tools = self.expect(admin, 200, 'GET', TOOLS).json()['tools']
        self.assertEqual([tool['link'] for tool in tools], ['/tools/date/'])
        self.admin_post(admin, 'tools/create', published)
        self.post_comment(admin, 'Valid token')

    def test_password_reset_revokes_all_user_sessions(self):
        viewer, user = self.signup('viewer', 'Viewer')
        second, _ = self.login('viewer')
        admin, _ = self.login()
        self.assert_tv_access(viewer)
        self.post_comment(viewer, 'Before reset')
        new_password = secrets.token_urlsafe(16)
        self.admin_post(admin, f'users/{user["id"]}/password', {'password': new_password})
        for client in (viewer, second):
            self.assert_revoked(client)
        self.login('viewer', status=401)
        fresh, _ = self.login('viewer', new_password)
        self.assert_tv_access(fresh)
        self.assertEqual(len(self.expect(fresh, 200, 'GET', COMMENTS).json()['threads']), 1)

    def test_disabling_user_revokes_sessions_even_after_reenable(self):
        viewer, user = self.signup('viewer', 'Viewer')
        second, _ = self.login('viewer')
        admin, _ = self.login()
        self.assert_tv_access(viewer)
        self.post_comment(viewer, 'Before disable')
        action = f'users/{user["id"]}/status'
        self.admin_post(admin, action, {'status': 'disabled'})
        self.login('viewer', status=401)
        self.assert_revoked(viewer)
        self.admin_post(admin, action, {'status': 'active'})
        self.assert_revoked(second)
        fresh, _ = self.login('viewer')
        self.assert_tv_access(fresh)

    def test_admin_password_reset_revokes_privileged_sessions(self):
        admin, user = self.login()
        second, _ = self.login()
        self.assert_tv_access(second)
        self.expect(second, 200, 'GET', '/admin/users/')
        new_password = secrets.token_urlsafe(16)
        self.admin_post(admin, f'users/{user["id"]}/password', {'password': new_password})
        for client in (admin, second):
            self.assert_revoked(client)
        self.login(status=401)
        fresh, _ = self.login(password=new_password)
        self.expect(fresh, 200, 'GET', '/admin/users/')
        self.assert_tv_access(fresh)

    def test_flat_replies_and_comment_tombstones(self):
        alice, _ = self.signup('alice', 'Alice')
        bob, _ = self.signup('bob', 'Bob')
        admin, _ = self.login()
        root = self.post_comment(alice, 'Root comment')['id']
        reply = self.post_comment(bob, 'First reply', root)
        self.assertEqual(reply['root_id'], root)
        self.admin_post(admin, f'comments/{reply["id"]}/reply', {'body': 'Station reply'})
        guest = self.guest()

        def thread():
            (root_thread,) = self.expect(guest, 200, 'GET', COMMENTS).json()['threads']
            self.assertEqual(root_thread['id'], root)
            return root_thread

        first, station = thread()['replies']
        self.assertEqual((first['id'], first['reply_to_nickname']), (reply['id'], 'Alice'))
        self.assertEqual((station['body'], station['reply_to_nickname']), ('Station reply', 'Bob'))
        self.assertIs(station['station'], True)
        self.assertNotIn('replies', first)
        self.assertNotIn('replies', station)
        self.expect(bob, 403, 'DELETE', f'{COMMENTS}/{root}')
        self.assertFalse(thread()['deleted'])
        self.expect(alice, 200, 'DELETE', f'{COMMENTS}/{root}')
        deleted = thread()
        self.assertTrue(deleted['deleted'])
        for field in ('body', 'author_id', 'nickname'):
            self.assertIsNone(deleted[field])
        self.assertEqual([r['id'] for r in deleted['replies']], [first['id'], station['id']])
        self.admin_post(admin, f'comments/{first["id"]}/delete', {'confirm': '1'})
        (remaining,) = thread()['replies']
        self.assertEqual(remaining['id'], station['id'])
        self.assertEqual(remaining['reply_to_nickname'], '已删除留言')
        self.expect(admin, 200, 'DELETE', f'{COMMENTS}/{station["id"]}')
        self.assertEqual(self.expect(guest, 200, 'GET', COMMENTS).json()['threads'], [])

    def test_comment_pagination_counts_twenty_roots_not_replies(self):
        alice, _ = self.signup('alice', 'Alice')
        bob, _ = self.signup('bob', 'Bob')
        guest = self.guest()
        # Advance only the comment clock to honor the cooldown without sleeping.
        # Two roots share the timestamp at the page boundary.
        with patch('site_comments.time', return_value=1_700_000_000) as clock:
            oldest = self.post_comment(alice, 'Oldest root')['id']
            roots = [self.post_comment(bob, 'Same-second root')['id']]
            for i in range(1, 20):
                clock.return_value += 10
                roots.append(self.post_comment(alice, f'Root {i}')['id'])
            reply = self.post_comment(bob, 'Reply on oldest root', oldest)['id']
        page = self.expect(guest, 200, 'GET', COMMENTS).json()
        self.assertEqual(len(page['threads']), 20)
        self.assertEqual([item['id'] for item in page['threads']], roots[::-1])
        self.assertEqual(page['latest_comment'], 'Root 19')
        self.assertTrue(page['next_cursor'])
        query = urlencode({'cursor': page['next_cursor']})
        final = self.expect(guest, 200, 'GET', f'{COMMENTS}?{query}').json()
        (last_root,) = final['threads']
        self.assertEqual(last_root['id'], oldest)
        self.assertEqual([item['id'] for item in last_root['replies']], [reply])
        self.assertIsNone(final['next_cursor'])
        self.expect(bob, 200, 'DELETE', f'{COMMENTS}/{reply}')
        self.assertEqual(self.expect(guest, 200, 'GET', COMMENTS).json()['latest_comment'], 'Root 19')

    def test_tool_mutations_and_builtin_direct_route(self):
        admin, _ = self.login()
        guest = self.guest()

        def catalog():
            return self.expect(guest, 200, 'GET', TOOLS).json()['tools']

        (builtin,) = catalog()
        self.assertEqual((builtin['builtin'], builtin['link']), (1, '/tools/date/'))
        builtin_path = f'tools/{builtin["id"]}'
        direct = self.expect(guest, 200, 'GET', builtin['link'])
        self.assertIn('text/html', direct.headers['Content-Type'])
        self.assertTrue(direct.body)
        self.admin_post(admin, 'tools/create', TOOL_FIELDS)
        self.assertEqual(catalog(), [builtin])
        # The draft is hidden publicly, so find its ID from the rendered edit form.
        page = self.expect(admin, 200, 'GET', '/admin/tools/')
        self.assertIn(TOOL_FIELDS['name'].encode('utf-8'), page.body)
        # Only the new tool has a delete form because the builtin cannot be removed.
        (delete_action,) = [action for action in AdminHTML(page.body).post_actions
                            if action.startswith('/api/admin/tools/') and action.endswith('/delete')]
        draft_id = int(delete_action.split('/')[-2])
        path = f'tools/{draft_id}'
        self.admin_post(admin, f'{path}/status', {'status': 'published'})
        self.admin_post(admin, f'{path}/edit', {
            'name': 'Renamed test tool', 'description': 'Updated description', 'icon': 'link',
            'link': 'https://tools.example.invalid/updated', 'open_mode': 'embed',
        })
        self.admin_post(admin, f'{path}/move', {'direction': 'up'})
        edited, unchanged = catalog()
        self.assertEqual((edited['id'], edited['name'], edited['description'], edited['icon'],
                          edited['link'], edited['open_mode'], edited['status']),
                         (draft_id, 'Renamed test tool', 'Updated description', 'link',
                          'https://tools.example.invalid/updated', 'embed', 'published'))
        self.assertEqual(unchanged['id'], builtin['id'])
        self.admin_post(admin, f'{path}/status', {'status': 'draft'})
        self.assertEqual([tool['id'] for tool in catalog()], [builtin['id']])
        self.admin_post(admin, f'{path}/status', {'status': 'published'})
        self.admin_post(admin, f'{path}/delete', {'confirm': '1'})
        self.assertEqual([tool['id'] for tool in catalog()], [builtin['id']])
        self.expect(admin, 400, 'POST', f'/api/admin/{builtin_path}/delete', form={'confirm': '1'})
        self.assertEqual([tool['id'] for tool in catalog()], [builtin['id']])
        self.admin_post(admin, f'{builtin_path}/status', {'status': 'draft'})
        self.assertEqual(catalog(), [])
        self.assertEqual(self.expect(guest, 200, 'GET', builtin['link']).body, direct.body)

    def test_aihot_link_configured_and_unconfigured(self):
        admin, _ = self.login()
        path = '/admin/users/'  # The AIHOT link is available from the admin navigation.
        page = self.expect(admin, 200, 'GET', path)
        self.assertIn('未配置'.encode('utf-8'), page.body)
        self.assertFalse(any(urlsplit(a.get('href', '')).netloc for a in AdminHTML(page.body).anchors))
        # Parse the link but do not follow it or contact any AIHOT service.
        self.handler.aihot_admin_url = 'https://admin.example.invalid/manage?view=posts&scope=daily'
        page = self.expect(admin, 200, 'GET', path)
        matching = [a for a in AdminHTML(page.body).anchors if a.get('href') == self.handler.aihot_admin_url]
        self.assertTrue(matching, 'Expected a link to the configured AIHOT admin URL')
        for link in matching:
            self.assertEqual(link.get('target'), '_blank')
            self.assertIn('noopener', link.get('rel', '').split())

    def test_admin_login_logs_view_counts_and_filters(self):
        admin, _ = self.login()
        member, _ = self.signup('logviewer', 'Log Viewer')
        self.expect(member, 403, 'GET', '/admin/users/?view=logs')

        # Member logs in twice; admin already logged in once via self.login().
        self.expect(self.guest(), 200, 'POST', '/api/site/login',
                    data={'username': 'logviewer', 'password': self.user_password},
                    headers={'User-Agent': 'Mozilla/5.0 (Windows NT 10.0) Chrome/131.0.0.0'})
        self.expect(self.guest(), 200, 'POST', '/api/site/login',
                    data={'username': 'logviewer', 'password': self.user_password},
                    headers={'User-Agent': 'Mozilla/5.0 (iPhone) Safari/604.1'})
        # Failed login must not appear in login logs.
        self.expect(self.guest(), 401, 'POST', '/api/site/login',
                    data={'username': 'logviewer', 'password': 'wrong-password'})

        # User list should stay clean without a per-row 登录记录 button.
        users_html = self.expect(admin, 200, 'GET', '/admin/users/').body.decode('utf-8')
        self.assertNotIn('登录记录', users_html)
        self.assertIn('?view=logs', users_html)

        logs_html = self.expect(admin, 200, 'GET', '/admin/users/?view=logs').body.decode('utf-8')
        self.assertIn('共 4 次', logs_html)
        self.assertIn('logviewer <span>(3次)</span>', logs_html)
        self.assertIn('admin <span>(1次)</span>', logs_html)
        self.assertIn('>查询<', logs_html)
        self.assertNotIn('离线时间', logs_html)
        self.assertIn('Chrome · Windows', logs_html)
        self.assertIn('Safari · iPhone', logs_html)

        filtered = self.expect(admin, 200, 'GET', '/admin/users/?view=logs&q=logviewer&days=7').body.decode('utf-8')
        self.assertIn('共 3 次', filtered)
        self.assertNotIn('admin <span>(', filtered)

    def test_admin_tv_vod_source_testing(self):
        test_url = '/api/admin/tv-sources/test-one'
        admin, _ = self.login()
        member, _ = self.signup('tvtester', 'TV Tester')
        self.expect(member, 403, 'POST', test_url, data={'kind': 'vod', 'url': 'https://a.example.invalid/api'})
        self.expect(admin, 403, 'POST', test_url, data={'kind': 'vod', 'url': 'https://a.example.invalid/api'}, csrf=False)
        self.expect(admin, 400, 'POST', test_url, data={'kind': 'vod', 'url': 'bad-url'})
        self.expect(admin, 400, 'POST', test_url, data={'kind': 'unknown', 'url': 'https://a.example.invalid/api'})

        with patch('tv_gateway.admin_test_source', return_value={'ok': True, 'ms': 123, 'count': 15}):
            res = self.expect(admin, 200, 'POST', test_url, data={'kind': 'vod', 'url': 'https://ok.example.invalid/api'})
            self.assertEqual(res.json(), {'ok': True, 'ms': 123, 'count': 15})
        with patch('tv_gateway.admin_test_live', return_value={'ok': True, 'ms': 88, 'count': 42}):
            res = self.expect(admin, 200, 'POST', test_url, data={'kind': 'live', 'url': 'https://live.example.invalid/tv.m3u'})
            self.assertEqual(res.json(), {'ok': True, 'ms': 88, 'count': 42})
        with patch('tv_gateway.admin_test_subscription', return_value={'ok': False, 'ms': 500, 'error': '订阅读取失败'}):
            res = self.expect(admin, 200, 'POST', test_url, data={'kind': 'subscription', 'url': 'https://sub.example.invalid/sub.json'})
            self.assertEqual(res.json(), {'ok': False, 'ms': 500, 'error': '订阅读取失败'})

        page_html = self.expect(admin, 200, 'GET', '/admin/tv-sources/').body.decode('utf-8')
        self.assertNotIn('测试点播源', page_html)
        self.assertIn('/ui/admin-tv-sources.js', page_html)
        self.assertIn('data-add-row="vod"', page_html)
        self.assertIn('data-add-row="live"', page_html)
        self.assertIn('data-add-row="subscription"', page_html)


if __name__ == '__main__':
    unittest.main()
