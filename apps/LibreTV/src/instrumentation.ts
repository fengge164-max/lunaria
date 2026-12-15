export async function register() {
  // The standalone bundle can start without re-evaluating next.config.ts.
  if (process.env.NEXT_RUNTIME === 'nodejs' && process.env.NEXT_PHASE !== 'phase-production-build') {
    const { assertGateConfigured } = await import('./lib/tv-gate-key.cjs');
    assertGateConfigured();
  }
}
