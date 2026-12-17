// node --test tools/tv-viewer-smoke.cjs (build .next-lunaria-site first)
// Starts only an ephemeral test server with an isolated synthetic key.
const { test } = require('node:test');
const assert = require('node:assert/strict');
const { createServer } = require('node:http');
const { mkdtempSync, writeFileSync, rmSync } = require('node:fs');
const { tmpdir } = require('node:os');
const path = require('node:path');
const { once } = require('node:events');
const tv = path.resolve(__dirname, '../apps/LibreTV');

test('mounted TV routes, assets and fresh gateway proof', { timeout: 60_000 }, async t => {
  const dir = mkdtempSync(path.join(tmpdir(), 'tv-production-test-'));
  t.after(() => rmSync(dir, { recursive: true, force: true }));
  const file = path.join(dir, 'fixture-key.txt');
  Object.assign(process.env, {
    NODE_ENV: 'production', NEXT_TELEMETRY_DISABLED: '1',
    DEFAULT_SOURCES: '[]', DEFAULT_LIVE_SOURCES: '[]', DEFAULT_SUBSCRIPTIONS: '[]',
    LUNARIA_TV_GATE_KEY_FILE: file, LUNARIA_TV_DIST: '.next-lunaria-site',
  });
  const key = 'ab'.repeat(32);
  const rotated = 'cd'.repeat(32);
  const proof = value => ({ 'X-Lunaria-TV-Gate': value });
  const headers = proof(key);
  writeFileSync(file, `${key.toUpperCase()}\r\n`);

  const next = require(path.join(tv, 'node_modules/next'));
  const server = createServer();
  server.listen(0, '127.0.0.1'); await once(server, 'listening');
  const { port } = server.address();
  const app = next({ dev: false, dir: tv, hostname: '127.0.0.1', port });
  t.after(async () => {
    server.closeAllConnections();
    await new Promise(resolve => server.close(resolve));
    await app.close();
  });
  await app.prepare();
  server.on('request', app.getRequestHandler());
  const get = (route, opts) => fetch(`http://127.0.0.1:${port}${route}`, { redirect: 'manual', ...opts });

  const health = await get('/tv/api/lunaria-health');
  assert.equal(health.status, 200);
  assert.deepEqual(await health.json(), { kind: 'lunaria-tv-unified' });
  for (const url of [
    '/tv', '/tv/live', '/tv/watch', '/tv/about', '/tv/api/status', '/tv/api/detail',
    '/tv/api/proxy', '/tv/api/live/stream', '/tv/manifest.webmanifest', '/tv/player-poster.png',
  ]) {
    assert.equal((await get(url)).status, 401, url);
  }
  assert.equal((await get('/tv/api/status', { headers: proof('not-hex') })).status, 401);
  assert.equal((await get('/api/status', { headers })).status, 404);
  assert.equal((await get('/tv/api/auth', { headers })).status, 404);
  assert.equal((await get('/tv/viewer-login', { headers })).status, 404);
  assert.equal((await get('/tv/api/detail', { headers })).status, 400);
  assert.equal((await (await get('/tv/api/status', { headers })).json()).verified, true);
  const response = await get('/tv', { headers });
  assert.equal(response.status, 200);
  assert.equal(response.headers.get('set-cookie'), null);
  const html = await response.text();
  for (const href of ['/tv/live', '/tv/manifest.webmanifest', '/tv/lunaria/night-room.css', '/tv/lunaria/splash.js', '/tv/favicon.ico?v=startv2', '/ui/first-night.css']) {
    assert.ok(html.includes(`"${href}"`), href);
  }
  assert.match(html, /href="\/tv\/_next\/static\//);
  assert.match(html, /<script [^>]*src="\/ui\/night-scene\.js"/);
  assert.match(html, /<form [^>]*action="\/tv"/);
  assert.match(html, /<input [^>]*name="s"/);
  const manifest = await (await get('/tv/manifest.webmanifest', { headers })).json();
  assert.equal(manifest.start_url, '/tv');
  assert.equal(manifest.scope, '/tv');
  assert.ok(manifest.icons.every(icon => icon.src.startsWith('/tv/icons/')));

  writeFileSync(file, rotated);
  assert.equal((await get('/tv/api/status', { headers })).status, 401);
  assert.equal((await get('/tv/api/status', { headers: proof(rotated) })).status, 200);
  writeFileSync(file, 'invalid fixture');
  assert.equal((await get('/tv/live', { headers: proof(rotated) })).status, 503);
  assert.equal((await get('/tv/api/lunaria-health')).status, 200);
});

test('Next refuses startup without a usable gateway key file', async t => {
  const dir = mkdtempSync(path.join(tmpdir(), 'tv-missing-key-test-'));
  t.after(() => rmSync(dir, { recursive: true, force: true }));
  const { spawnSync } = require('node:child_process');
  const cli = path.join(tv, 'node_modules/next/dist/bin/next');
  const result = spawnSync(process.execPath, [cli, 'start', '-H', '127.0.0.1', '-p', '0'], {
    cwd: tv,
    env: { ...process.env, NODE_ENV: 'production', NEXT_TELEMETRY_DISABLED: '1',
      LUNARIA_TV_GATE_KEY_FILE: path.join(dir, 'absent.txt'), LUNARIA_TV_DIST: '.next-lunaria-site' },
    timeout: 15_000,
    encoding: 'utf8',
  });
  assert.ifError(result.error);
  assert.notEqual(result.status, 0);
  assert.match(result.stderr, /LibreTV requires LUNARIA_TV_GATE_KEY_FILE/);
});
