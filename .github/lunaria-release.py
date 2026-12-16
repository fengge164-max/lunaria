"""Pull-only Lunaria component releases. Run the installed copy with python3 -I.

check: validate the checkout in CI. poll: verify GitHub, stage, switch and probe.
health: probe the running release. rollback: restore previous and hold the bad SHA.
The operator pins the workflow and compatible runtime locally. Untrusted
builds only run in a networkless sandbox. Component services use separate users.
"""
import ast
import hashlib
import tarfile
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



TV = 'apps/LibreTV/'
PIIK = 'apps/Piik/'
TRUSTED = ROOT / 'trusted'
COMPONENTS = ('portal', 'libretv', 'piik')


def component(path):
    if path.startswith(STATIC) or (path.startswith('tools/') and path.endswith(('.py', '.json'))):
        return 'portal'
    if path.startswith(TV) and not path.endswith('.md'):
        return 'libretv'
    if path.startswith(PIIK) and not path.endswith('.md'):
        rel = path[len(PIIK):]
        if rel.startswith('site/assets/') or not rel.startswith(('docs/', 'mobile/', 'native/', 'site/', 'deploy/', '.github/')):
            return 'piik'
    return None


def inventory(repo, sha):
    files = {}
    total = 0
    for row in git(repo, 'ls-tree', '-rlz', sha, '--', 'tools', 'apps', 'shared').split(b'\0'):
        if not row:
            continue
        meta, path = row.decode().split('\t', 1)
        if not component(path):
            continue
        mode, kind, oid, size = meta.split()
        require(mode in ('100644', '100755') and kind == 'blob' and '\\' not in path
                and not {'.', '..', '.git', 'node_modules', '.next-lunaria-site'}.intersection(path.split('/')),
                f'Unsafe release entry: {path!r}')
        total += int(size)
        require(total < 256 * 1024 * 1024 and len(files) < 5000, 'Release exceeds host budget')
        files[path] = oid
    routes = json.loads(git(repo, 'show', sha + ':tools/routes.json'))
    require(set(routes.values()).union({'apps/portal/admin-login.html'}) <= files.keys()
            and all(p.startswith(STATIC) for p in routes.values()), 'Missing or non-public route')
    return files


def changed(before, after):
    return {component(p) for p in before.keys() | after.keys() if before.get(p) != after.get(p)}


def materialize(files, target):
    # Read raw blobs. Avoid checkout filters, attributes, submodules and archive substitutions.
    with tempfile.TemporaryFile() as listing:
        listing.write(''.join(oid + '\n' for oid in files.values()).encode())
        listing.seek(0)
        with subprocess.Popen(['git', '-C', SOURCE, 'cat-file', '--batch'], stdin=listing,
                              stdout=subprocess.PIPE) as proc:
            for path, oid in files.items():
                name, kind, size = proc.stdout.readline().decode().split()
                require(name == oid and kind == 'blob', 'Git object mismatch')
                file = target / path
                file.parent.mkdir(parents=True, exist_ok=True)
                file.write_bytes(proc.stdout.read(int(size)))
                require(proc.stdout.read(1) == b'\n', 'Truncated Git blob')
            require(proc.wait() == 0, 'Git materialization failed')


def overlay(target, base):
    # The private manifest, original blobs and local edits never leave this host.
    for line in (ROOT / 'backup/watch.sha256').read_text().splitlines():
        digest, path = line.split('  ', 1)
        private = TRUSTED / path
        require(hashlib.sha256(private.read_bytes()).hexdigest() == digest, f'Private baseline drift: {path}')
        file = target / path
        if path not in base:
            require(not file.exists() or file.read_bytes() == private.read_bytes(), f'Private add/add conflict: {path}')
            file.write_bytes(private.read_bytes())
            continue
        require(file.is_file(), f'Private delete/modify conflict: {path}')
        with tempfile.NamedTemporaryFile() as ancestor:
            ancestor.write(git(SOURCE, 'cat-file', 'blob', base[path]))
            ancestor.flush()
            merge = subprocess.run(['git', 'merge-file', '-p', file, ancestor.name, private], stdout=subprocess.PIPE)
        require(merge.returncode == 0, f'Private merge conflict: {path}')
        file.write_bytes(merge.stdout)
    def storage_contract(path):
        body = ast.parse(path.read_bytes()).body
        return [ast.dump(stmt) for stmt in body if
                (isinstance(stmt, ast.FunctionDef) and stmt.name == 'initialize') or
                (isinstance(stmt, ast.Assign) and any(isinstance(k, ast.Name) and
                 k.id in ('_SCHEMA', '_SCHEMA_VERSION') for k in stmt.targets))]
    require(storage_contract(target / 'tools/site_store.py') == storage_contract(TRUSTED / 'tools/site_store.py'),
            'Portal database initialization or schema changed. A reversible migration needs review.')


def compatible(files, base):
    for path in (TV + 'package-lock.json', PIIK + 'package-lock.json'):
        if files.get(path) == base[path]:
            continue
        def packages(tree):
            lock = json.loads(git(SOURCE, 'cat-file', 'blob', tree[path]))
            lock.pop('version', None)
            lock['packages'][''].pop('version', None)
            return lock
        require(path in files and packages(files) == packages(base), f'Refresh offline dependency cache for {path}')
    for path in (PIIK + 'go.mod', PIIK + 'go.sum'):
        require(files.get(path) == base[path], f'Refresh offline dependency cache and baseline for {path}')
    for path in (TV + 'package.json', PIIK + 'package.json'):
        def dependencies(tree):
            pkg = json.loads(git(SOURCE, 'cat-file', 'blob', tree[path]))
            return [pkg.get(k) for k in ('dependencies', 'devDependencies', 'optionalDependencies', 'engines')]
        require(dependencies(files) == dependencies(base), f'Dependency changes in {path} need reviewed lockfiles')
    path = PIIK + 'internal/server/room/database.go'
    require(files.get(path) == base[path], f'Exclusive room storage changed: {path}. Review rollback compatibility.')
    for path, oid in files.items():
        if path.endswith(('.py', '.go')) and not ('test_' in path or '_test.go' in path) and oid != base.get(path):
            old = git(SOURCE, 'cat-file', 'blob', base[path]) if path in base else b''
            new = git(SOURCE, 'cat-file', 'blob', oid)
            ddl = rb'(?i)\b(?:DROP|ALTER|CREATE)\s+(?:TABLE|INDEX|TRIGGER)\b|PRAGMA\s+user_version\s*='
            require(not any(re.search(ddl, line) for line in set(new.splitlines()) - set(old.splitlines())),
                    f'Database migration needs review: {path}')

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
    git(SOURCE, 'update-ref', 'refs/local/approved-main', sha)
    require(git(SOURCE, 'show', sha + ':.github/workflows/' + WORKFLOW) == (ROOT / WORKFLOW).read_bytes(),
            'Workflow changed since operator review')
    require(git(SOURCE, 'show', sha + ':.github/lunaria-release.py') == Path(__file__).read_bytes(),
            'Release script changed since operator review')


def read(port, path, host, headers=None):
    conn = http.client.HTTPConnection('127.0.0.1', port, timeout=3)
    try:
        conn.request('GET', path, headers={'Host': host, **(headers or {})})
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
    proof = (ROOT / 'state/tv-gate.key').read_text().strip()
    require(read(4302, '/tv/watch', '127.0.0.1:4302', {'X-Lunaria-TV-Gate': proof}), 'TV player unavailable')
    require(json.loads(read(4173, '/api/services/watch', host))['online'], 'Watch unhealthy')
    require(json.loads(read(8788, '/healthz', '127.0.0.1:8788'))['status'] == 'ok', 'Piik unhealthy')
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



# Only this installed code selects the sandbox, its bind mounts and commands.
# stdout contains the build result only. Logs stay in the local journal.
BUILD = {
    'portal': '''
python3 -B -m unittest discover -s tools
python3 -B -m unittest discover -s tools -k test_admin_tv_watch_logs
python3 -I -B tools/portal.py --port 14173 --database /tmp/test.sqlite3 &
pid=$!
python3 -I /tmp/controller.py probe
kill -0 "$pid"
''',
    'libretv': '''
cd apps/LibreTV
ln -s /tmp/node_modules node_modules
export NEXT_TELEMETRY_DISABLED=1 NODE_OPTIONS=--max-old-space-size=1000
node node_modules/vitest/vitest.mjs run --no-cache --maxWorkers=2 --minWorkers=1
node node_modules/next/dist/bin/next build
export LUNARIA_TV_GATE_KEY_FILE=/tmp/test.key
openssl rand -hex 32 > "$LUNARIA_TV_GATE_KEY_FILE"
node node_modules/next/dist/bin/next start -H 127.0.0.1 -p 14302 &
pid=$!
curl -fsS --retry 12 --retry-connrefused --retry-delay 1 http://127.0.0.1:14302/tv/api/lunaria-health | grep -q lunaria-tv-unified
kill -0 "$pid"
tar --exclude=.next-lunaria-site/cache -cf - .next-lunaria-site >&3
''',
    'piik': '''
cd apps/Piik
ln -s /tmp/node_modules node_modules
export GOMODCACHE=/tmp/mod GOFLAGS="-mod=readonly -buildvcs=false -p=2" GOTOOLCHAIN=local CGO_ENABLED=0 GOPROXY=off GOCACHE=/tmp/cache GOMAXPROCS=2
node scripts/package-licenses.mjs public/third-party-licenses.txt
node node_modules/vite/bin/vite.js build --configLoader runner
go build -o /tmp/piik-server ./cmd/piik-server
go test ./internal/server/room ./internal/server/webassets
LISTEN_HOST=127.0.0.1 PORT=18788 ROOM_DATABASE_PATH=/tmp/rooms.sqlite /tmp/piik-server &
pid=$!
curl -fsS --retry 12 --retry-connrefused --retry-delay 1 http://127.0.0.1:18788/healthz | grep -q ok
curl -fsS http://127.0.0.1:18788/ >/dev/null
kill -0 "$pid"
tar -cf - -C /tmp piik-server >&3
''',
}


def unpack(stream, service, candidate):
    # Do not extract links, devices, traversal names or source replacements.
    total = 0
    with tarfile.open(fileobj=stream, mode='r|') as archive:
        for entry in archive:
            if entry.isdir():
                continue
            name = Path(entry.name)
            total += entry.size
            require(entry.isreg() and 0 <= entry.size and total <= 256 * 1024**2
                    and not name.is_absolute() and '..' not in name.parts, 'Unsafe build output')
            if service == 'piik':
                require(entry.name == 'piik-server', 'Unexpected server output')
                path = candidate / name
            else:
                require(name.parts[0] == '.next-lunaria-site', 'Unexpected TV output')
                path = candidate / TV / name
            path.parent.mkdir(parents=True, exist_ok=True)
            with path.open('xb') as out:
                shutil.copyfileobj(archive.extractfile(entry), out)
            if service == 'piik':
                path.chmod(0o755)
    expected = candidate / ('piik-server' if service == 'piik' else TV + '.next-lunaria-site/BUILD_ID')
    require(expected.is_file(), 'Missing build result')


def sandbox(candidate, service):
    allow = {candidate: 'seed', Path(__file__).resolve(): 'controller.py'}
    if service != 'portal':
        allow[TRUSTED / 'node'] = 'node'
        allow[TRUSTED / ('piik-modules' if service == 'piik' else TV + 'node_modules')] = 'node_modules'
    if service == 'piik':
        allow[Path.home() / 'go/pkg/mod'] = 'mod'
    properties = ['DynamicUser=yes', 'PrivateNetwork=yes', 'ProtectHome=tmpfs', 'PrivateDevices=yes',
                  'ProtectSystem=strict', 'PrivateTmp=yes', 'NoNewPrivileges=yes', 'ProtectProc=invisible',
                  'CPUQuota=160%', 'MemoryMax=1600M', 'TasksMax=256', 'RuntimeMaxSec=900', 'Nice=10']
    properties.extend(f'BindReadOnlyPaths={path}:/tmp/{name}' for path, name in allow.items())
    command = ['sudo', '-n', 'systemd-run', '--quiet', '--pipe', '--wait', '--collect',
               *['--property=' + p for p in properties], '/bin/bash', '-euc', '''
set -o pipefail
exec 3>&1 1>&2
export PATH=/tmp:/usr/local/go/bin:/usr/bin:/bin HOME=/tmp
mkdir /tmp/build
cd /tmp/seed
tar --exclude=.next-lunaria-site -cf - . | tar -xf - -C /tmp/build
cd /tmp/build
''' + BUILD[service]]
    with tempfile.TemporaryFile() as product:
        subprocess.run(command, check=True, stdout=product, stdin=subprocess.DEVNULL, timeout=950)
        if service != 'portal':
            product.seek(0)
            unpack(product, service, candidate)


def readable(path):
    # The release root itself remains behind the operator's 0700 directory.
    # Only the appropriate subtree is mounted into each isolated service.
    path.chmod(0o755)
    for file in path.rglob('*'):
        if not file.is_symlink():
            file.chmod(0o755 if file.is_dir() or file.name == 'piik-server' else 0o644)


def stage(sha):
    releases = ROOT / 'releases'
    require(shutil.disk_usage(ROOT).free > 2 * 1024**3, 'Insufficient space for isolated builds')
    base = inventory(SOURCE, BASE)
    files = inventory(SOURCE, sha)
    compatible(files, base)
    previous = CURRENT.resolve().name
    changes = changed(inventory(SOURCE, BASE if previous == 'live' else previous), files)
    print('Changed services:', sorted(changes), flush=True)
    with tempfile.TemporaryDirectory(dir=releases) as temp:
        candidate = Path(temp) / 'candidate'
        materialize(files, candidate)
        overlay(candidate, base)
        readable(candidate)
        sandbox(candidate, 'portal')
        for service, path in [('libretv', TV + '.next-lunaria-site'), ('piik', 'piik-server')]:
            if service in changes:
                sandbox(candidate, service)
                readable(candidate)
            else:
                old = CURRENT / path
                if service == 'piik':
                    os.link(old, candidate / path)
                else:
                    shutil.copytree(old, candidate / path, copy_function=os.link)
        readable(candidate)
        chunks = candidate / TV / '.next-lunaria-site/static/chunks'
        require(any(b'/api/site/tv-watch' in chunk.read_bytes() for chunk in chunks.rglob('*.js')),
                'TV playback history missing in compiled client')
        (candidate / TV / 'node_modules').mkdir(exist_ok=True)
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


def service_delta(left, right):
    def files(path):
        return inventory(SOURCE, BASE if path.name == 'live' else path.name)
    return changed(files(left), files(right))


def restart(services):
    for service in services:
        link(ROOT / ('serving-' + service), CURRENT)
    if services:
        subprocess.run(['sudo', '-n', 'systemctl', 'restart',
                        *[f'lunaria-{s}.service' for s in COMPONENTS if s in services]], check=True, timeout=120)
    retry(health)


def rollback():
    target = PREVIOUS.resolve(strict=True)
    require((target / 'tools/portal.py').is_file(), 'Missing previous release')
    if CURRENT.resolve() != target:
        link(BLOCKED, CURRENT)
    services = service_delta(BLOCKED.resolve(strict=True), target)
    PENDING.touch()
    link(CURRENT, target)
    restart(services)
    PENDING.unlink(missing_ok=True)
    print('Restored', target.name)


def promote(target):
    services = service_delta(CURRENT.resolve(), target)
    if 'piik' in services:
        sessions = subprocess.check_output(['ss', '-Hnt', 'state', 'established', 'sport = :8788'])
        require(not sessions.strip(), 'Active Piik connection. Deferring until idle.')
    link(PREVIOUS, CURRENT)
    PENDING.touch()
    try:
        link(CURRENT, target)
        restart(services)
        PENDING.unlink()
    except BaseException:
        rollback()
        raise
    print('Serving', target.name)

def poll():
    if PENDING.exists() and CURRENT.resolve() == PREVIOUS.resolve() and not BLOCKED.exists():
        PENDING.unlink()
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
    serving = {(ROOT / ('serving-' + name)).resolve() for name in COMPONENTS}
    for old in (ROOT / 'releases').iterdir():
        if re.fullmatch('[a-f0-9]{40}', old.name) and old not in serving and old not in (target, PREVIOUS.resolve(), BLOCKED.resolve()):
            shutil.rmtree(old)


if __name__ == '__main__':
    os.umask(0o077)
    command, = sys.argv[1:]
    if command == 'probe':
        retry(lambda: probe(Path.cwd(), 14173, '127.0.0.1:14173'))
    elif command == 'check':
        inventory(Path.cwd(), 'HEAD')
    else:
        with (ROOT / 'release.lock').open('a') as lock:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
            {'poll': poll, 'health': health, 'rollback': rollback}[command]()
