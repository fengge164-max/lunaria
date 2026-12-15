"""Private, atomic storage for administrator-managed STAR TV preferences."""
import hashlib
import json
import os
import tempfile
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from urllib.parse import urlsplit


FORM_LIMIT = 768 * 1024
EMPTY = {'vod': [], 'live': [], 'subscriptions': [], 'downloadProxy': False}


def path_for(db):
    return Path(db).with_name(Path(db).name + '.tv-policy.json')


def load(db):
    try:
        return json.loads(path_for(db).read_text(encoding='utf-8'))
    except FileNotFoundError:
        return None
    except (UnicodeError, ValueError) as exc:
        raise OSError('Invalid private TV policy') from exc


def http_url(raw):
    if not isinstance(raw, str) or not raw or len(raw) > 2048 or any(
        char.isspace() or char == '\\' or ord(char) < 32 or ord(char) == 127 for char in raw
    ):
        raise ValueError('源地址须为有效的 HTTP 或 HTTPS 链接。')
    try:
        url = urlsplit(raw)
        if (url.scheme in ('http', 'https') and url.hostname and not url.username
                and url.username is None and url.password is None and not url.fragment):
            _ = url.port
            return raw
    except ValueError:
        pass
    raise ValueError('源地址须为有效的 HTTP 或 HTTPS 链接，不能包含登录凭据或片段。')


def rows_text(rows, option):
    lines = []
    for row in rows:
        fields = [row['name'], row['url'], row.get(option, '')]
        if option == 'detail' and row.get('isAdult'):
            fields.append('限制级')
        if fields[-1] == '':
            fields.pop()
        lines.append(' | '.join(fields))
    return '\n'.join(lines)


def source_rows(text, *, live=False):
    result = []
    for line in text.splitlines():
        if not line.strip():
            continue
        fields = [part.strip() for part in line.split('|')]
        if not 2 <= len(fields) <= (3 if live else 4) or not fields[0] or len(fields[0]) > 100:
            raise ValueError('请按「名称 | 地址 | 可选地址」填写，每行一条（名称最多 100 字）。')
        item = {'name': fields[0], 'url': http_url(fields[1])}
        if len(fields) >= 3 and fields[2]:
            item['epg' if live else 'detail'] = http_url(fields[2])
        if len(fields) == 4:
            if fields[3] != '限制级':
                raise ValueError('点播源第 4 列仅可填写「限制级」。')
            item['isAdult'] = True
        result.append(item)
        if len(result) > 50:
            raise ValueError('最多可手动添加 50 个点播源、50 个直播源。')
    return result


def checked_rows(rows, optional, limit):
    if not isinstance(rows, list) or len(rows) > limit:
        raise ValueError('订阅源数量无效')
    result = []
    for row in rows:
        if not isinstance(row, dict):
            raise ValueError('订阅条目格式不正确')
        name = row.get('name')
        if not isinstance(name, str) or not name.strip() or len(name) > 256:
            raise ValueError('订阅源名称无效')
        item = {'name': name, 'url': http_url(row.get('url'))}
        if row.get(optional):
            item[optional] = http_url(row[optional])
        if optional == 'detail' and row.get('isAdult') is True:
            item['isAdult'] = True
        result.append(item)
    return result


def test_vod(fields, test_source):
    vod = source_rows(fields.get('vod', ''))
    if not vod:
        raise ValueError('请先填写需要测试的点播源。')

    def probe(item):
        res = test_source(item['url'])
        return {
            'name': item['name'],
            'url': item['url'],
            'ok': bool(res.get('ok')),
            'ms': int(res.get('ms') or 0),
            'count': res.get('count'),
            'error': str(res.get('error') or ''),
        }

    with ThreadPoolExecutor(max_workers=6) as executor:
        return list(executor.map(probe, vod))


def save(db, fields, fetch_subscription):
    vod = source_rows(fields.get('vod', ''))
    live = source_rows(fields.get('live', ''), live=True)
    urls = list(dict.fromkeys(http_url(line.strip()) for line in fields.get('subscriptions', '').splitlines() if line.strip()))
    if len(urls) > 3:
        raise ValueError('最多可配置 3 个数据源订阅。')
    previous = load(db) or EMPTY
    prior_by_url = {sub['url']: sub for sub in previous['subscriptions']}
    def snapshot(entry):
        index, url = entry
        if url in prior_by_url and fields.get('refresh') != '1':
            return prior_by_url[url]
        try:
            data = fetch_subscription(url)
            vod_rows = checked_rows(data['sources'], 'detail', 100)
            live_rows = checked_rows(data['liveSources'], 'epg', 50)
            if not vod_rows and not live_rows:
                raise ValueError('订阅不包含可用源')
        except (ValueError, TypeError, KeyError, OSError) as exc:
            raise ValueError(f'第 {index} 个数据源订阅未能同步；已发布的配置没有改变。') from exc
        return {'url': url, 'vod': vod_rows, 'live': live_rows}

    with ThreadPoolExecutor(max_workers=3) as executor:
        subscriptions = list(executor.map(snapshot, enumerate(urls, 1)))
    policy = {'vod': vod, 'live': live, 'subscriptions': subscriptions,
              'downloadProxy': fields.get('downloadProxy') == '1'}
    if len(public(policy)['vod']) > 50:
        raise ValueError('手动添加与订阅合计最多 50 个不同的点播源；已发布的配置没有改变。')
    destination = path_for(db)
    with tempfile.NamedTemporaryFile(mode='w', encoding='utf-8', dir=destination.parent, delete=False) as f:
        staged = Path(f.name)
    try:
        staged.write_text(json.dumps(policy, ensure_ascii=False), encoding='utf-8')
        os.replace(staged, destination)
    finally:
        staged.unlink(missing_ok=True)


def _effective(rows, kind):
    by_url = {}
    for row in rows:
        url = row['url'].rstrip('/')
        if url not in by_url:
            allowed = ('url', 'name', 'detail', 'isAdult') if kind == 'vod' else ('url', 'name', 'epg')
            item = {field: row[field] for field in allowed if field in row}
            item['key'] = 'site_' + kind + '_' + hashlib.sha256(url.encode()).hexdigest()[:24]
            by_url[url] = item
    return list(by_url.values())


def public(policy):
    if policy is None:
        return {'configured': False, 'vod': [], 'live': [], 'downloadProxy': False}
    vod, live = list(policy['vod']), list(policy['live'])
    for sub in policy['subscriptions']:
        vod.extend(sub['vod'])
        live.extend(sub['live'])
    return {'configured': True, 'vod': _effective(vod, 'vod'),
            'live': _effective(live, 'live'), 'downloadProxy': policy['downloadProxy']}
