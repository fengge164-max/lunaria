const { existsSync, readFileSync } = require('node:fs');
const { resolve, join } = require('node:path');
const { spawn } = require('node:child_process');

const tv = resolve(__dirname, '../apps/LibreTV');
const [port = '4302', dist = process.env.LUNARIA_TV_DIST || '.next-lunaria-site', keyPath] = process.argv.slice(2);
const keyFile = resolve(keyPath || process.env.LUNARIA_TV_GATE_KEY_FILE || resolve(__dirname, '../apps/runtime/private/tv-gate.key'));
if (!existsSync(join(tv, dist, 'server/app/api/lunaria-health/route.js'))) {
  throw Error('Build the unified TV distribution before starting it.');
}
if (!existsSync(keyFile) || !/^[0-9a-f]{64}$/.test(readFileSync(keyFile, 'ascii').trim())) {
  throw Error('The local TV gateway key is missing or invalid. Use the full launcher to prepare it.');
}
const env = { ...process.env, LUNARIA_TV_GATE_KEY_FILE: keyFile, LUNARIA_TV_DIST: dist, NEXT_TELEMETRY_DISABLED: '1' };
delete env.PASSWORD;
const child = spawn(process.execPath, [join(tv, 'node_modules/next/dist/bin/next'), 'start', '-H', '127.0.0.1', '-p', port], { cwd: tv, env, stdio: 'inherit' });
child.on('error', error => { console.error(error.message); process.exitCode = 1; });
child.on('exit', code => { process.exitCode = code ?? 1; });
for (const signal of ['SIGINT', 'SIGTERM']) process.on(signal, () => child.kill(signal));
