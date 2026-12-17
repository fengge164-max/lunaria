import http.client
import re
from pathlib import Path
from urllib.parse import unquote, urlencode, urlsplit

PROOF = 'X-Lunaria-TV-Gate'
HEALTH = '/tv/api/lunaria-health'
_OFFLINE_PAGE = Path(__file__).resolve().parents[1] / 'apps/LibreTV/portal/offline.html'
_HOP = {'connection', 'keep-alive', 'proxy-authenticate', 'proxy-authorization', 'te', 'trailer', 'transfer-encoding', 'upgrade', 'proxy-connection'}
_REQUEST = {'accept', 'accept-language', 'content-type', 'range', 'if-range', 'rsc', 'next-router-state-tree', 'next-router-prefetch', 'next-router-segment-prefetch', 'next-url', 'purpose', 'sec-purpose'}
_RESPONSE = {'content-type', 'content-encoding', 'content-range', 'accept-ranges', 'content-disposition', 'vary', 'location', 'etag', 'last-modified', 'x-live-upstream-status'}
_ROUTES = {'/tv', '/tv/', '/tv/live', '/tv/watch', '/tv/about'}
_MEDIA_TYPES = {'application/octet-stream', 'application/vnd.apple.mpegurl', 'application/x-mpegurl', 'application/mp4', 'application/ogg', 'application/json', 'text/plain', 'text/vtt', 'image/png', 'image/jpeg', 'image/webp', 'image/gif', 'image/avif', 'image/bmp', 'image/x-icon', 'image/vnd.microsoft.icon'}


def tv_path(raw):
    if not isinstance(raw, str) or len(raw) > 16384 or not raw.startswith('/tv') or any(ord(c) < 32 or ord(c) == 127 for c in raw):
        return None
    url = urlsplit(raw)
    path = url.path
    decoded = unquote(path)
    # Encoded upstream URLs may occur in the final media route segment; never decode before forwarding.
    invalid = any(x in ('.', '..') for x in decoded.split('/')) or '\\' in decoded or any(ord(c) < 32 or ord(c) == 127 for c in decoded)
    if url.fragment or invalid or not (path == '/tv' or path.startswith('/tv/')) or '//' in path:
        return None
    return path


def return_path(raw):
    path = tv_path(raw)
    return raw if path and (path.rstrip('/') in _ROUTES or path in _ROUTES) else '/tv/'


def login_url(raw):
    return '/account/?' + urlencode({'next': return_path(raw)})


def is_page(path):
    return path in _ROUTES or path.rstrip('/') in _ROUTES


def _html_navigation(handler, path):
    if handler.command != 'GET' or not is_page(path):
        return False
    headers = handler.headers
    if headers.get('Sec-Fetch-Mode') != 'navigate' or headers.get('Sec-Fetch-Dest') != 'document':
        return False
    if any(name in headers for name in ('RSC', 'Next-Router-State-Tree', 'Next-Router-Prefetch',
                                        'Next-Router-Segment-Prefetch', 'Next-Url', 'Range')):
        return False
    if any('prefetch' in headers.get(name, '').lower() for name in ('Purpose', 'Sec-Purpose')):
        return False
    if any(unquote(field.partition('=')[0]) == '_rsc' for field in urlsplit(handler.path).query.split('&')):
        return False
    accept = headers.get('Accept', '').lower()
    if 'text/x-component' in accept:
        return False
    for item in accept.split(','):
        kind, *params = (part.strip() for part in item.split(';'))
        if kind == 'text/html' and not any(re.fullmatch(r'q\s*=\s*0(?:\.0*)?', p) for p in params):
            return True
    return False


def _gateway_error(handler, path, status, message):
    if _html_navigation(handler, path):
        try:
            page = _OFFLINE_PAGE.read_bytes()
        except OSError:
            pass  # A missing static page must not mask the original gateway error.
        else:
            return handler.html(page, status, restricted=True)
    return handler.json_reply({'error': message}, status)


def _media(path):
    return any(path == p or path.startswith(p + '/') for p in ('/tv/api/proxy', '/tv/api/live/stream'))


def gate_value(path):
    try:
        with path.open('r', encoding='ascii') as file:
            data = file.read(256).strip()
    except (OSError, UnicodeError):
        return None
    return data if re.fullmatch(r'[0-9a-f]{64}', data) else None


def _response_headers(handler, response, path):
    media = _media(path)
    kind = (response.headers.get('Content-Type') or '').split(';')[0].strip().lower()
    if media and 200 <= response.status < 300 and response.status != 204:
        if kind not in _MEDIA_TYPES and not kind.startswith(('video/', 'audio/')):
            raise ValueError('TV 返回了不受支持的媒体类型。')
    for name, value in response.getheaders():
        key = name.lower()
        if key not in _RESPONSE or key in _HOP:
            continue
        if key == 'location':
            if media or not tv_path(value):
                raise ValueError('TV 返回了无效的跳转地址。')
        if key == 'content-type' and media and not kind:
            continue
        yield name, value


def forward(handler, path, port, key_file, body=None):
    proof = gate_value(key_file)
    if not proof:
        return _gateway_error(handler, path, 503, 'TV 服务还未配置，请检查本地启动设置。')
    headers = {name: value for name, value in handler.headers.items() if name.lower() in _REQUEST}
    headers.update({PROOF: proof, 'Accept-Encoding': 'identity', 'Connection': 'close'})
    # Let Next compress its large JS/CSS chunks without changing the no-store
    # policy, media byte ranges, or how API and HTML responses are streamed.
    # Next can gzip a 206 slice while reporting offsets in uncompressed bytes.
    if ('Range' not in handler.headers and path.startswith('/tv/_next/static/')
            and path.endswith(('.js', '.css'))):
        headers['Accept-Encoding'] = handler.headers.get('Accept-Encoding', 'identity')
    upstream = http.client.HTTPConnection('127.0.0.1', port, timeout=15)
    started = False
    try:
        upstream.request(handler.command, handler.path, body=body, headers=headers)
        sock = upstream.sock
        response = upstream.getresponse()
        outgoing = list(_response_headers(handler, response, path))
        if sock:
            sock.settimeout(90)
        handler.close_connection = True
        handler.send_response(response.status)
        for name, value in outgoing:
            handler.send_header(name, value)
        length = response.headers.get('Content-Length')
        if not response.chunked and length and length.isdecimal():
            handler.send_header('Content-Length', length)
        handler.send_header('Cache-Control', 'private, no-store')
        handler.send_header('X-Content-Type-Options', 'nosniff')
        handler.send_header('Connection', 'close')
        if _media(path):
            handler.send_header('Content-Security-Policy', "sandbox; default-src 'none'; frame-ancestors 'none'")
        handler.end_headers()
        started = True
        if handler.command != 'HEAD':
            while chunk := response.read1(65536):
                handler.wfile.write(chunk)
    except (BrokenPipeError, ConnectionResetError):
        if not started:
            _gateway_error(handler, path, 502, 'TV 服务连接中断，请刷新重试。')
    except (OSError, http.client.HTTPException, ValueError):
        if not started:
            _gateway_error(handler, path, 503, 'TV 服务暂不可用。请启动新版片库后重试。')
    finally:
        upstream.close()
        if started:
            response.close()


def admin_source_list(port, key_file, url):
    """Use LibreTV's existing subscription parser and outbound URL policy."""
    import json
    proof = gate_value(key_file)
    if not proof:
        raise ValueError('TV 服务未配置')
    conn = http.client.HTTPConnection('127.0.0.1', port, timeout=12)
    try:
        conn.request('GET', '/tv/api/source-list?' + urlencode({'url': url}), headers={PROOF: proof})
        response = conn.getresponse()
        if response.status != 200:
            raise ValueError('订阅读取失败')
        body = response.read(2 * 1024 * 1024 + 1)
        if len(body) > 2 * 1024 * 1024:
            raise ValueError('订阅内容过大')
        return json.loads(body)
    except http.client.HTTPException as exc:
        raise ValueError('订阅读取失败') from exc
    finally:
        conn.close()


def admin_test_source(port, key_file, url):
    """Use LibreTV's /tv/api/source/test endpoint to probe a VOD source."""
    import json
    proof = gate_value(key_file)
    if not proof:
        return {'ok': False, 'ms': 0, 'error': 'TV 服务未配置'}
    conn = http.client.HTTPConnection('127.0.0.1', port, timeout=10)
    try:
        payload = json.dumps({'url': url}).encode('utf-8')
        conn.request('POST', '/tv/api/source/test', body=payload,
                     headers={PROOF: proof, 'Content-Type': 'application/json'})
        response = conn.getresponse()
        body = response.read(64 * 1024)
        data = json.loads(body) if body else {}
        if response.status != 200:
            return {'ok': False, 'ms': int(data.get('ms') or 0),
                    'error': data.get('error') or f'HTTP {response.status}'}
        return data
    except (OSError, http.client.HTTPException, ValueError):
        return {'ok': False, 'ms': 0, 'error': 'TV 服务暂不可用'}
    finally:
        conn.close()


def admin_test_live(port, key_file, url):
    """Use LibreTV's /tv/api/live/playlist endpoint to probe a live M3U source."""
    import json
    import time
    proof = gate_value(key_file)
    if not proof:
        return {'ok': False, 'ms': 0, 'error': 'TV 服务未配置'}
    start = time.monotonic()
    conn = http.client.HTTPConnection('127.0.0.1', port, timeout=12)
    try:
        conn.request('GET', '/tv/api/live/playlist?' + urlencode({'url': url}), headers={PROOF: proof})
        response = conn.getresponse()
        ms = int((time.monotonic() - start) * 1000)
        body = response.read(2 * 1024 * 1024 + 1)
        if len(body) > 2 * 1024 * 1024:
            return {'ok': False, 'ms': ms, 'error': '播放列表过大'}
        data = json.loads(body) if body else {}
        if response.status != 200:
            return {'ok': False, 'ms': ms, 'error': data.get('error') or f'HTTP {response.status}'}
        channels = data.get('channels') or []
        return {'ok': True, 'ms': ms, 'count': len(channels)}
    except (OSError, http.client.HTTPException, ValueError):
        return {'ok': False, 'ms': int((time.monotonic() - start) * 1000), 'error': '直播源读取失败'}
    finally:
        conn.close()


def admin_test_subscription(port, key_file, url):
    """Probe a LibreTV/TVBox subscription URL."""
    import time
    start = time.monotonic()
    try:
        data = admin_source_list(port, key_file, url)
        ms = int((time.monotonic() - start) * 1000)
        vod_count = len(data.get('sources') or [])
        live_count = len(data.get('liveSources') or [])
        if vod_count == 0 and live_count == 0:
            return {'ok': False, 'ms': ms, 'error': '订阅不包含可用源'}
        return {'ok': True, 'ms': ms, 'count': vod_count + live_count,
                'detail': f'{vod_count} 点播 / {live_count} 直播'}
    except (ValueError, TypeError, KeyError, OSError) as exc:
        return {'ok': False, 'ms': int((time.monotonic() - start) * 1000), 'error': str(exc) or '订阅读取失败'}
