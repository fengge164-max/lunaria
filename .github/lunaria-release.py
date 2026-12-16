"""Pull-only Lunaria portal releases. Run the installed copy with python3 -I.

check: validate the checkout in CI. poll: verify GitHub, stage, switch and probe.
health: probe the running release. rollback: restore previous and hold the bad SHA.
The operator pins the workflow and compatible runtime locally. No fetched script,
package hook, Actions artifact or repository configuration runs on the host.
"""
import fcntl
import http.client
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile
import time
import urllib.request

REPO = 'fengge164-max/lunaria'
ID = 1497352155
OWNER = 288822817
WORKFLOW = 'lunaria-production.yml'
BASE = 'faa72db3c45770ff39230bfb6e89460f721c47b5'
ROOT = Path(__file__).resolve().parent
SOURCE = ROOT / 'source.git'
CURRENT = ROOT / 'current'
PREVIOUS = ROOT / 'previous'
PENDING = ROOT / 'pending'
BLOCKED = ROOT / 'blocked'
STATIC = ('apps/portal/', 'apps/ai-daily/', 'apps/personal-tools/', 'apps/Piik/portal/', 'shared/')


def require(ok, message):
    if not ok:
        raise RuntimeError(message)


def git(repo, *args):
    return subprocess.check_output(['git', '-C', repo, *args], timeout=90)


def inventory(repo, sha):
    # A different executable or schema needs reconciliation with the private
    # runtime first. Fail visibly instead of labeling a partial rollout successful.
    changed = git(repo, 'diff', '--no-renames', '--name-only', '-z', BASE, sha, '--', 'apps', 'tools')
    require(all(p.decode().startswith(STATIC) for p in changed.split(b'\0') if p),
            'Runtime changes require a reviewed production baseline')
    total = 0
    files = {}
    for row in git(repo, 'ls-tree', '-rlz', sha, '--', *STATIC).split(b'\0'):
        if not row:
            continue
        meta, path = row.decode().split('\t', 1)
        mode, kind, oid, size = meta.split()
        require(mode == '100644' and kind == 'blob' and path.startswith(STATIC)
                and re.fullmatch(r'[\w./-]+', path) and '..' not in path.split('/'), 'Unsafe static entry')
        total += int(size)
        require(total < 256 * 1024 * 1024 and len(files) < 4096, 'Static release exceeds host budget')
        files[path] = oid
    routes = json.loads(git(repo, 'show', BASE + ':tools/routes.json'))
    require(set(routes.values()).union({'apps/portal/admin-login.html'}) <= files.keys(), 'Missing page')
    return files


def api(path):
    request = urllib.request.Request(f'https://api.github.com/repos/{REPO}/{path}',
                                     headers={'Cache-Control': 'no-cache', 'User-Agent': 'lunaria-pull'})
    with urllib.request.urlopen(request, timeout=15) as response:
        require(response.url == request.full_url, 'Unexpected GitHub redirect')
        return json.load(response)


def approved(run):
    return (run['repository']['id'] == run['head_repository']['id'] == ID
            and run['repository']['full_name'] == REPO and run['head_branch'] == 'main'
            and run['event'] == 'push' and run['path'] == '.github/workflows/' + WORKFLOW
            and run['actor']['id'] == run['triggering_actor']['id'] == OWNER
            and run['status'] == 'completed' and run['conclusion'] == 'success'
            and re.fullmatch('[0-9a-f]{40}', run['head_sha']))


def fetch(sha):
    git(SOURCE, '-c', 'credential.helper=', '-c', 'http.followRedirects=false', 'fetch', '--no-tags',
        '--no-recurse-submodules', f'https://github.com/{REPO}.git', 'refs/heads/main')
    require(git(SOURCE, 'rev-parse', 'FETCH_HEAD').decode().strip() == sha, 'Superseded push')
    git(SOURCE, 'merge-base', '--is-ancestor', BASE, sha)
    require(git(SOURCE, 'show', sha + ':.github/workflows/' + WORKFLOW) == (ROOT / WORKFLOW).read_bytes(),
            'Workflow changed since operator review')
    require(git(SOURCE, 'show', sha + ':.github/lunaria-release.py') == Path(__file__).read_bytes(),
            'Release script changed since operator review')


def read(port, path, host):
    conn = http.client.HTTPConnection('127.0.0.1', port, timeout=3)
    try:
        conn.request('GET', path, headers={'Host': host})
        response = conn.getresponse()
        require(response.status == 200, f'{port} {path} HTTP {response.status}')
        return response.read()
    finally:
        conn.close()


def probe(release, port, host):
    require(json.loads(read(port, '/api/site/health', host))['kind'] == 'lunaria-unified', 'Portal mismatch')
    require(isinstance(json.loads(read(port, '/api/site/tools', host))['tools'], list), 'Database unavailable')
    for path, name in [('/', 'index.html'), ('/home.css', 'home.css'), ('/app.js', 'app.js')]:
        body = read(port, path, host)
        require(body and body == (release / 'apps/portal' / name).read_bytes(), 'Unexpected response: ' + path)


def health():
    host = (ROOT / 'host').read_text().strip()
    probe(CURRENT, 4173, host)
    require(json.loads(read(4302, '/tv/api/lunaria-health', '127.0.0.1:4302'))['kind'] == 'lunaria-tv-unified',
            'TV unhealthy')
    require(json.loads(read(4173, '/api/services/watch', host))['online'], 'Watch unhealthy')
    result = subprocess.check_output(['curl', '-fsS', '--max-time', '5', '--noproxy', '*', '--resolve',
                                      host + ':127.0.0.1', f'https://{host}/api/site/health'])
    require(json.loads(result)['kind'] == 'lunaria-unified', 'TLS proxy unhealthy')


def retry(check):
    for attempt in range(10):
        try:
            check()
            return
        except (OSError, RuntimeError, http.client.HTTPException, ValueError, KeyError, subprocess.SubprocessError):
            if attempt == 9:
                raise
            time.sleep(1)


def stage(sha):
    releases = ROOT / 'releases'
    require(shutil.disk_usage(ROOT).free > 1024**3, 'Insufficient staging space')
    with tempfile.TemporaryDirectory(dir=releases) as temp:
        candidate = Path(temp) / 'candidate'
        for path, oid in inventory(SOURCE, sha).items():
            file = candidate / path
            file.parent.mkdir(parents=True, exist_ok=True)
            file.write_bytes(git(SOURCE, 'cat-file', 'blob', oid))
        shutil.copytree(ROOT / 'trusted/tools', candidate / 'tools', ignore=shutil.ignore_patterns('__pycache__'))
        subprocess.run(['/usr/bin/python3', '-B', '-m', 'unittest', 'discover', '-s', 'tools'],
                       cwd=candidate, check=True, timeout=120)
        # Synthetic DB and loopback only. No production cookies, keys or user writes.
        process = subprocess.Popen(['/usr/bin/python3', '-I', '-B', 'tools/portal.py', '--port', '14173',
                                    '--database', str(Path(temp) / 'test.sqlite3')], cwd=candidate,
                                   env={'LUNARIA_SITE_ORIGIN': 'http://127.0.0.1:14173'})
        try:
            retry(lambda: probe(candidate, 14173, '127.0.0.1:14173'))
            require(process.poll() is None, 'Staged portal exited')
        finally:
            process.terminate()
            process.wait(timeout=5)
        target = releases / sha
        if target.exists():
            require(target not in (CURRENT.resolve(), PREVIOUS.resolve()), 'Release in use')
            shutil.rmtree(target)
        candidate.rename(target)
        return target


def link(path, target):
    tmp = path.with_suffix('.new')
    tmp.unlink(missing_ok=True)
    tmp.symlink_to(target.resolve(strict=True))
    tmp.replace(path)


def restart():
    subprocess.run(['systemctl', '--user', 'restart', 'lunaria-portal.service'], check=True, timeout=45)
    retry(health)


def rollback():
    target = PREVIOUS.resolve(strict=True)
    require((target / 'tools/portal.py').is_file(), 'Missing previous release')
    if CURRENT.resolve() != target:
        link(BLOCKED, CURRENT)
    link(CURRENT, target)
    restart()
    PENDING.unlink(missing_ok=True)
    print('Restored', target.name)


def promote(target):
    link(PREVIOUS, CURRENT)
    PENDING.touch()
    try:
        link(CURRENT, target)
        restart()
        PENDING.unlink()
    except BaseException:
        rollback()
        raise
    print('Serving', target.name)


def poll():
    if PENDING.exists():
        rollback()
        return
    health()
    runs = api(f'actions/workflows/{WORKFLOW}/runs?branch=main&event=push&per_page=1')['workflow_runs']
    if not runs or not approved(runs[0]):
        return
    sha = runs[0]['head_sha']
    if sha in (CURRENT.resolve().name, BLOCKED.resolve().name):
        return
    fetch(sha)
    target = stage(sha)
    again = api('actions/runs/' + str(runs[0]['id']))
    require(approved(again) and again['head_sha'] == sha, 'Approval changed')
    require(api('git/ref/heads/main')['object']['sha'] == sha, 'Main advanced while staging')
    promote(target)
    for old in (ROOT / 'releases').iterdir():
        if re.fullmatch('[a-f0-9]{40}', old.name) and old not in (target, PREVIOUS.resolve(), BLOCKED.resolve()):
            shutil.rmtree(old)


if __name__ == '__main__':
    os.umask(0o077)
    command, = sys.argv[1:]
    if command == 'check':
        inventory(Path.cwd(), 'HEAD')
    else:
        with (ROOT / 'release.lock').open('a') as lock:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
            {'poll': poll, 'health': health, 'rollback': rollback}[command]()
