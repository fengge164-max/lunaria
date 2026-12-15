import { mkdtempSync, rmSync, writeFileSync } from 'node:fs';
import { tmpdir } from 'node:os';
import path from 'node:path';
import { beforeAll, afterAll } from 'vitest';

export const gateFixtureKey = 'ab'.repeat(32);
export const gateFixtureHeaders = { 'X-Lunaria-TV-Gate': gateFixtureKey };

/** A dedicated key file for route unit tests, never the launcher's private directory. */
export function installGateFixture() {
  let dir: string;
  let previous: string | undefined;
  beforeAll(() => {
    previous = process.env.LUNARIA_TV_GATE_KEY_FILE;
    dir = mkdtempSync(path.join(tmpdir(), 'libretv-unit-'));
    const file = path.join(dir, 'fixture-key.txt');
    writeFileSync(file, gateFixtureKey);
    process.env.LUNARIA_TV_GATE_KEY_FILE = file;
  });
  afterAll(() => {
    if (previous === undefined) delete process.env.LUNARIA_TV_GATE_KEY_FILE;
    else process.env.LUNARIA_TV_GATE_KEY_FILE = previous;
    if (dir) rmSync(dir, { recursive: true, force: true });
  });
}
