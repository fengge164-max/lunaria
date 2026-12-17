"""Lunaria's loopback-only HTTP entry point."""
import argparse
import hmac
import json
import mimetypes
import os
import re
import sqlite3
import sys
from http.client import HTTPConnection, HTTPException
from http.cookies import CookieError, SimpleCookie
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

# Python -I drops the script directory from the import path.
sys.path.insert(0, str(Path(__file__).resolve().parent))
import site_admin
import site_auth
import site_comments
import site_store
import tv_gateway
import tv_policy

ROOT = Path(__file__).resolve().parents[1]
ROUTES = json.loads((ROOT / 'tools/routes.json').read_text(encoding='utf-8'))
PRIVATE = ROOT / 'apps/runtime/private'
SESSION = 'lunaria_session'
ANON = 'lunaria_prelogin'
LEGACY = {'/index.html': '/', '/watch.html': '/watch/', '/tv.html': '/tv/', '/tools.html': '/tools/'}
CSP = "default-src 'none'; script-src 'self'; connect-src 'self'; style-src 'self' https://fonts.googleapis.com https://cdn.jsdelivr.net https://unpkg.com; font-src 'self' https://fonts.gstatic.com https://cdn.jsdelivr.net https://unpkg.com; img-src 'self' data:; form-action 'self'; frame-ancestors 'none'; base-uri 'none'"


def connect_local(conn):
    # On Windows an unused loopback port can consume the entire health timeout.
    # Bound only the TCP handshake, keeping the service's response budget intact.
    conn.connect()
    conn.sock.settimeout(2)


def daily_destination(preview=False, preview_port=4300):
    port = preview_port if preview else 3000
    probe = '/api/local-preview/status' if preview else '/api/health'
    conn = HTTPConnection('127.0.0.1', port, timeout=2)
    try:
        conn.request('GET', probe)
        response = conn.getresponse()
        if response.status != 200:
            return None
        health = json.loads(response.read(4096))
        if not isinstance(health, dict):
            return None
        ready = (health.get('kind') == 'aihot-daily-preview' if preview else health.get('ok') is True and health.get('db') == 'ok')
        return f'http://127.0.0.1:{port}/daily' if ready else None
    except (HTTPException, OSError, ValueError):
        return None
    finally:
        conn.close()


class ClientError(Exception):
    def __init__(self, status, message):
        super().__init__(message)
        self.status = status


def pairs(raw):
    query = parse_qs(raw, keep_blank_values=True, max_num_fields=32, errors='strict')
    if any(len(values) != 1 for values in query.values()):
        raise ValueError('字段不能重复。')
    return {key: values[0] for key, values in query.items()}


class Portal(BaseHTTPRequestHandler):
    daily_preview = False
    daily_preview_port = 4300
    tv_port = 8080
    tv_key = PRIVATE / 'tv-gate.key'
    db = site_store.DEFAULT_DB
    site_origin = None
    cookie_secure = False
    aihot_admin_url = ''
    watch_port = 8787
    watch_origin = 'http://127.0.0.1:8787'
    account_limits = {name: (site_auth.RateLimit(limit, 60), site_auth.RateLimit(limit, 60))
                      for name, limit in (('login', 10), ('register', 5))}
    timeout = 15

    def origin(self):
        return self.site_origin or f'http://{self.server.server_address[0]}:{self.server.server_port}'

    def log_request(self, code='-', size='-'):
        self.log_message('%s %s', self.command, code)

    def reply(self, data=b'', mime='text/plain; charset=utf-8', status=200, headers=()):
        self.send_response(status)
        self.send_header('Content-Type', mime)
        self.send_header('Content-Length', str(len(data)))
        self.send_header('Cache-Control', 'private, no-store')
        self.send_header('X-Content-Type-Options', 'nosniff')
        self.send_header('Referrer-Policy', 'same-origin')
        for name, value in headers:
            self.send_header(name, value)
        self.end_headers()
        if self.command != 'HEAD':
            self.wfile.write(data)

    def json_reply(self, data, status=200, headers=()):
        self.reply(json.dumps(data, ensure_ascii=False).encode('utf-8'), 'application/json; charset=utf-8', status, headers)

    def html(self, data, status=200, *, restricted=False):
        headers = (('Content-Security-Policy', CSP),) if restricted else ()
        self.reply(data if isinstance(data, bytes) else data.encode('utf-8'), 'text/html; charset=utf-8', status, headers)

    def redirect(self, target, status=303, headers=()):
        self.reply(status=status, headers=(('Location', target), *headers))

    def raw_cookie(self, name):
        cookies = SimpleCookie()
        try:
            cookies.load(self.headers.get('Cookie', ''))
        except CookieError:
            return ''
        item = cookies.get(name)
        return item.value if item and re.fullmatch(r'[a-zA-Z0-9_-]{43}', item.value) else ''

    def cookie(self, name, token, age):
        return ('Set-Cookie', f'{name}={token}; Path=/; HttpOnly; SameSite=Lax; Max-Age={age}' + ('; Secure' if self.cookie_secure else ''))

    def identity(self):
        self.session_token = self.raw_cookie(SESSION)
        return site_auth.session(self.db, self.session_token)

    def session_reply(self, user, token='', headers=()):
        if not user:
            token = self.raw_cookie(ANON)
            if not token:
                token = site_auth.new_token()
                headers = (*headers, self.cookie(ANON, token, 900))
        public = {k: user[k] for k in ('id', 'username', 'nickname', 'role')} if user else None
        self.json_reply({'user': public, 'csrf': site_auth.csrf(token)}, headers=headers)

    def csrf_check(self, user, field=None):
        token = self.session_token if user else self.raw_cookie(ANON)
        proof = self.headers.get('X-CSRF-Token', field)
        if (self.headers.get('Origin') != self.origin() or not token or not isinstance(proof, str)
                or not re.fullmatch(r'[a-f0-9]{64}', proof) or not hmac.compare_digest(proof, site_auth.csrf(token))):
            raise ClientError(403, '表单验证已失效，请刷新后重试。')

    def body(self, limit=16384):
        if self.headers.get('Transfer-Encoding') or len(self.headers.get_all('Content-Length', [])) > 1:
            raise ClientError(400, '无效的请求长度。')
        raw = self.headers.get('Content-Length', '0')
        if not re.fullmatch(r'[0-9]{1,9}', raw):
            raise ClientError(400, '无效的请求长度。')
        size = int(raw)
        if size > limit:
            raise ClientError(413, '请求内容过长。')
        data = self.rfile.read(size)
        if len(data) != size:
            raise ClientError(400, '请求内容不完整。')
        return data

    def form(self, *, html_form=False, limit=16384):
        kind = 'application/x-www-form-urlencoded' if html_form else 'application/json'
        if self.headers.get_content_type() != kind:
            raise ClientError(415, '请求格式不支持。')
        try:
            data = self.body(limit).decode('utf-8')
            fields = pairs(data) if html_form else json.loads(data)
        except (ValueError, RecursionError):
            raise ClientError(400, '请求格式不正确。') from None
        if not isinstance(fields, dict):
            raise ClientError(400, '请求格式不正确。')
        return fields

    def _client_ip(self):
        peer = self.client_address[0]
        if peer in ('127.0.0.1', '::1'):
            real_ip = self.headers.get('X-Real-IP', '').strip()
            forwarded = self.headers.get('X-Forwarded-For', '').split(',')[0].strip()
            return real_ip or forwarded or peer
        return peer

    def auth_action(self, action, user):
        html_form = action == 'logout' and self.headers.get_content_type() == 'application/x-www-form-urlencoded'
        fields = self.form(html_form=html_form)
        self.csrf_check(user, fields.get('csrf') if html_form else None)
        if action == 'logout':
            site_auth.logout(self.db, self.session_token)
            clear = self.cookie(SESSION, '', 0)
            return self.redirect('/', headers=(clear,)) if html_form else self.session_reply(None, headers=(clear,))
        sender, names = self.account_limits[action]
        username = fields.get('username')
        normalized = username[:20].strip().lower() if isinstance(username, str) else ''
        if not sender.allow(self.client_address[0]) or not names.allow(normalized):
            raise ClientError(429, '操作过于频繁，请稍后再试。')
        try:
            if action == 'register':
                token = site_auth.register(self.db, username, fields.get('nickname'), fields.get('password'))
                site_auth.logout(self.db, self.session_token)
            else:
                token = site_auth.login(
                    self.db,
                    username,
                    fields.get('password'),
                    self.session_token,
                    ip=self._client_ip(),
                    user_agent=self.headers.get('User-Agent', ''),
                )
        except ValueError as exc:
            raise ClientError(401 if action == 'login' else 400, str(exc)) from None
        self.session_reply(site_auth.session(self.db, token), token, (self.cookie(SESSION, token, site_auth.SESSION_SECONDS), self.cookie(ANON, '', 0)))

    def admin(self, path, query, user):
        if not user or user['role'] != 'admin':
            raise ClientError(403, '只有站长可以访问后台。')
        section = path.strip('/').split('/')[-1] if path.startswith('/admin/') else 'users'
        csrf = site_auth.csrf(self.session_token)
        if self.command in ('GET', 'HEAD') and path.startswith('/admin') and section in ('admin', 'users', 'comments', 'tools', 'aihot', 'tv-sources'):
            if section == 'admin':
                return self.redirect('/admin/users/')
            if self.command == 'GET':
                site_auth.touch_daily_login(
                    self.db, user, ip=self._client_ip(), user_agent=self.headers.get('User-Agent', ''),
                )
            return self.html(site_admin.page(self.db, section, pairs(query), user, csrf, self.aihot_admin_url), restricted=True)
        if self.command == 'POST' and path.startswith('/api/admin/'):
            if path == '/api/admin/tv-sources/save':
                fields = self.form(html_form=True, limit=tv_policy.FORM_LIMIT)
                self.csrf_check(user, fields.pop('csrf', None))
                try:
                    tv_policy.save(self.db, fields, lambda url: tv_gateway.admin_source_list(self.tv_port, self.tv_key, url))
                except ValueError as exc:
                    return self.html(site_admin.page(self.db, 'tv-sources', {}, user, csrf, self.aihot_admin_url,
                                                     str(exc), tv_fields=fields), 400, restricted=True)
                return self.redirect('/admin/tv-sources/?saved=1')
            if path == '/api/admin/tv-sources/test-one':
                fields = self.form()
                self.csrf_check(user)
                kind = fields.get('kind')
                try:
                    url = tv_policy.http_url((fields.get('url') or '').strip())
                except ValueError as exc:
                    return self.json_reply({'ok': False, 'ms': 0, 'error': str(exc)}, 400)
                if kind == 'vod':
                    result = tv_gateway.admin_test_source(self.tv_port, self.tv_key, url)
                elif kind == 'live':
                    result = tv_gateway.admin_test_live(self.tv_port, self.tv_key, url)
                elif kind == 'subscription':
                    result = tv_gateway.admin_test_subscription(self.tv_port, self.tv_key, url)
                else:
                    return self.json_reply({'ok': False, 'ms': 0, 'error': '无效的源类型。'}, 400)
                return self.json_reply(result)
            fields = self.form(html_form=True)
            self.csrf_check(user, fields.pop('csrf', None))
            section = path.split('/')[3]
            if section not in ('users', 'comments', 'tools'):
                raise ClientError(404, '未找到此页面。')
            try:
                site_admin.mutate(self.db, path, fields, user)
            except ValueError as exc:
                return self.html(site_admin.page(self.db, section, {}, user, csrf, self.aihot_admin_url, str(exc)), 400, restricted=True)
            return self.redirect(f'/admin/{section}/')
        raise ClientError(404, '未找到此页面。')

    def site_api(self, path, query, user):
        read = self.command in ('GET', 'HEAD')
        if path == '/api/site/health' and read:
            return self.json_reply({'kind': 'lunaria-unified'})
        if path == '/api/site/session' and read:
            if self.command == 'GET' and user:
                site_auth.touch_daily_login(
                    self.db, user, ip=self._client_ip(), user_agent=self.headers.get('User-Agent', ''),
                )
            return self.session_reply(user, self.session_token)
        if path in ('/api/site/login', '/api/site/register', '/api/site/logout') and self.command == 'POST':
            return self.auth_action(path.rsplit('/', 1)[1], user)
        if path == '/api/site/comments' and read:
            return self.json_reply(site_comments.threads(self.db, pairs(query).get('cursor', '')))
        if path == '/api/site/tools' and read:
            return self.json_reply({'tools': site_admin.published_tools(self.db)})
        if not user and not read:
            raise ClientError(401, '请先登录。')
        if path == '/api/site/comments' and self.command == 'POST':
            self.csrf_check(user)
            fields = self.form()
            return self.json_reply(site_comments.add_comment(self.db, user['id'], fields.get('body'), fields.get('reply_to_id')), 201)
        match = re.fullmatch(r'/api/site/comments/([0-9]{1,19})', path)
        if match and self.command == 'DELETE':
            self.csrf_check(user)
            try:
                site_comments.delete_comment(self.db, int(match[1]), user['id'], user['role'] == 'admin')
            except PermissionError as exc:
                raise ClientError(403, str(exc)) from None
            return self.json_reply({'ok': True})
        raise ClientError(404, '未找到此接口。')

    def tv(self, path):
        if not tv_gateway.tv_path(self.path) or self.command not in ('GET', 'HEAD', 'POST'):
            raise ClientError(404, '未找到此 TV 页面。')
        user = self.identity()
        if not user:
            if tv_gateway.is_page(path) and self.command in ('GET', 'HEAD') and not self.headers.get('RSC'):
                return self.redirect(tv_gateway.login_url(self.path))
            raise ClientError(401, '请先登录小站。')
        if path == '/tv/api/site-policy' and self.command in ('GET', 'HEAD'):
            return self.json_reply(tv_policy.public(tv_policy.load(self.db)))
        if user['role'] != 'admin' and path.rstrip('/') in ('/tv/api/source-list', '/tv/api/publish'):
            raise ClientError(403, '只有站长可以管理 TV 源。')
        body = None
        if self.command == 'POST':
            self.csrf_check(user)
            body = self.body(limit=2 * 1024 * 1024)
        return tv_gateway.forward(self, path, self.tv_port, self.tv_key, body)

    def public(self, path, query):
        if self.command not in ('GET', 'HEAD'):
            raise ClientError(404, '未找到此接口。')
        dest = LEGACY.get(path) or (path + '/' if path + '/' in ROUTES else None)
        if dest:
            return self.redirect(dest + ('?' + query if query else ''), 302)
        if path == '/daily/':
            destination = daily_destination(self.daily_preview, self.daily_preview_port)
            if destination:
                return self.redirect(destination, 302)
            return self.html((ROOT / ROUTES[path]).read_bytes(), 503)
        if path == '/api/services/watch':
            conn = HTTPConnection('127.0.0.1', self.watch_port, timeout=0.2)
            try:
                connect_local(conn)
                conn.request('GET', '/')
                online = 200 <= conn.getresponse().status < 400
            except (HTTPException, OSError, ValueError):
                online = False
            finally:
                conn.close()
            return self.json_reply({'online': online, 'origin': self.watch_origin})
        rel = ROUTES.get(path)
        if re.fullmatch(r'/(assets/[\w-]+\.(webp|woff2|mp3|txt)|ui/[\w-]+\.(css|js))', path):
            rel = 'shared' + path
        if not rel or not (ROOT / rel).is_file():
            raise ClientError(404, '未找到此页面。')
        mime = {'.js': 'text/javascript', '.css': 'text/css', '.html': 'text/html; charset=utf-8', '.webp': 'image/webp'}.get(Path(rel).suffix)
        self.reply((ROOT / rel).read_bytes(), mime or mimetypes.guess_type(rel)[0] or 'application/octet-stream')

    def dispatch(self):
        try:
            url = urlsplit(self.path)
            path = url.path
            if url.scheme or url.netloc or not path.startswith('/'):
                raise ClientError(400, '无效的请求地址。')
            if path == '/tv' or path.startswith('/tv/') or path in ('/admin', '/api/admin', '/account', '/account/') or path.startswith(('/admin/', '/api/admin/', '/api/site/')):
                if self.headers.get('Host') != urlsplit(self.origin()).netloc:
                    raise ClientError(403, '请使用小站配置的访问地址。')
                if path == '/tv' or path.startswith('/tv/'):
                    return self.tv(path)
                if path.startswith(('/admin', '/api/admin')):
                    return self.admin(path, url.query, self.identity())
                if path in ('/account', '/account/') and self.command in ('GET', 'HEAD'):
                    args = pairs(url.query)
                    if args.get('next') and tv_gateway.return_path(args['next']) != args['next']:
                        return self.redirect(tv_gateway.login_url('/tv/'))
                    return self.html((ROOT / 'apps/portal/admin-login.html').read_bytes(), restricted=True)
                if path.startswith('/api/site/'):
                    return self.site_api(path, url.query, self.identity())
            return self.public(path, url.query)
        except ClientError as exc:
            self.json_reply({'error': str(exc)}, exc.status)
        except ValueError as exc:
            self.json_reply({'error': str(exc)}, 400)
        except (BrokenPipeError, ConnectionResetError):
            pass
        except (sqlite3.Error, OSError):
            self.json_reply({'error': '小站暂不可用，请稍后重试。'}, 503)

    do_HEAD = do_GET = do_POST = do_DELETE = do_PUT = do_PATCH = do_OPTIONS = dispatch


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--port', default=4173, type=int)
    parser.add_argument('--daily-preview', action='store_true')
    parser.add_argument('--night-preview', action='store_true')
    parser.add_argument('--tv-preview-port', type=int)
    parser.add_argument('--database', type=Path, help='Use a separate private SQLite file for local verification')
    parser.add_argument('--tv-key-file', type=Path)
    args = parser.parse_args()
    Portal.db = args.database or site_store.database_path()
    Portal.tv_key = (args.tv_key_file or Path(os.environ.get('LUNARIA_TV_GATE_KEY_FILE', PRIVATE / 'tv-gate.key'))).expanduser().resolve()
    Portal.site_origin = os.environ.get('LUNARIA_SITE_ORIGIN') or f'http://127.0.0.1:{args.port}'
    origin = urlsplit(Portal.site_origin)
    if origin.scheme not in ('http', 'https') or not origin.netloc or origin.username is not None or origin.path or origin.query or origin.fragment:
        parser.error('LUNARIA_SITE_ORIGIN must be an HTTP(S) origin, without a path')
    Portal.cookie_secure = os.environ.get('LUNARIA_COOKIE_SECURE', '0').lower() in ('1', 'true') or origin.scheme == 'https'
    Portal.aihot_admin_url = os.environ.get('AIHOT_ADMIN_URL', '')
    Portal.watch_port = int(os.environ.get('LUNARIA_WATCH_PORT', '8787'))
    Portal.watch_origin = os.environ.get('LUNARIA_WATCH_ORIGIN') or f'http://127.0.0.1:{Portal.watch_port}'
    Portal.daily_preview = args.daily_preview or args.night_preview
    Portal.daily_preview_port = 4301 if args.night_preview else 4300
    Portal.tv_port = args.tv_preview_port or (4302 if args.night_preview else 8080)
    if Portal.db.resolve() == site_store.DEFAULT_DB.resolve() and not Portal.db.exists() and (PRIVATE / 'admin-verifier.txt').exists():
        parser.error('Existing administrator found. Run migration preflight and apply before starting the unified portal.')
    site_store.initialize(Portal.db)
    with ThreadingHTTPServer(('127.0.0.1', args.port), Portal) as server:
        print(f'Lunaria: {Portal.site_origin}/', flush=True)
        server.serve_forever()


if __name__ == '__main__':
    main()
