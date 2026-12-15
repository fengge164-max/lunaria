import { timingSafeEqual } from 'node:crypto';
import { parseHexKey, readGateKey } from './tv-gate-key.cjs';

export const TV_GATE_HEADER = 'X-Lunaria-TV-Gate';

/** Read the key fresh, so rotation or removal takes effect without a restart. */
export function gateFailureStatus(headers: Headers): 401 | 503 | null {
  const key = readGateKey();
  if (!key) return 503;
  const proof = parseHexKey(headers.get(TV_GATE_HEADER));
  return proof && timingSafeEqual(key, proof) ? null : 401;
}
