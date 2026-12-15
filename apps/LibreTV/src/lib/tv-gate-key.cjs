// Shared by next.config.ts, the server-only request guard and standalone startup.
/* eslint-disable @typescript-eslint/no-require-imports -- also executed directly by Node as CommonJS */
const { readFileSync, statSync } = require('node:fs');
const path = require('node:path');

/** @param {string | null} value */
function parseHexKey(value) {
  const hex = value?.trim();
  if (!hex || hex.length !== 64 || !/^[\da-f]+$/i.test(hex)) return null;
  return Buffer.from(hex, 'hex');
}

function readGateKey() {
  const file = process.env.LUNARIA_TV_GATE_KEY_FILE;
  if (!file || !path.isAbsolute(file)) return null;
  try {
    const stat = statSync(file);
    if (!stat.isFile() || stat.size > 128) return null;
    return parseHexKey(readFileSync(file, 'utf8'));
  } catch {
    return null;
  }
}

function assertGateConfigured() {
  if (!readGateKey()) {
    throw new Error('LibreTV requires LUNARIA_TV_GATE_KEY_FILE to name an absolute file with a 32-byte hex key');
  }
}

module.exports = { parseHexKey, readGateKey, assertGateConfigured };
if (require.main === module) assertGateConfigured();
