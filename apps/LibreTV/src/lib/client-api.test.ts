import { afterEach, describe, expect, it, vi } from 'vitest';
import { api } from './client-api';
import { siteLoginHref } from './tv-path';

const token = 'synthetic-csrf';
const session = () => Response.json({ user: { name: 'fixture' }, csrf: token });

afterEach(() => vi.unstubAllGlobals());

describe('Lunaria TV client', () => {
  it('uses mounted GETs and a fresh site token for JSON POSTs and logout', async () => {
    const fetch = vi.fn(async (path: string) =>
      path === '/api/site/session' ? session() : Response.json({ ok: true })
    );
    vi.stubGlobal('fetch', fetch);
    await api.status();
    await api.testSource('https://fixture.example/api');
    await api.logout();
    expect(fetch.mock.calls.map(([path]) => path)).toEqual([
      '/tv/api/status', '/api/site/session', '/tv/api/source/test', '/api/site/session', '/api/site/logout',
    ]);
    const logout = (fetch.mock.calls as [string, RequestInit?][])[4][1];
    expect(new Headers(logout?.headers).get('Content-Type')).toBe('application/json');
    expect(logout?.body).toBe('{}');
    for (const i of [2, 4]) {
      const [, init] = (fetch.mock.calls as [string, RequestInit?][])[i];
      expect(init?.method).toBe('POST');
      expect(new Headers(init?.headers).get('X-CSRF-Token')).toBe(token);
    }
  });

  it.each([
    ['/tv/api/search?stream=1', () => api.search('fixture', [], false, { onSource: vi.fn() })],
    ['/tv/api/quality?stream=1', () => api.qualityProbeStream([], vi.fn())],
    ['/tv/api/live/probe?stream=1', () => api.liveProbeStream([], vi.fn())],
  ] as const)('mounts %s and includes the CSRF token', async (endpoint, request) => {
    const fetch = vi.fn(async (path: string, init?: RequestInit) => {
      if (path === '/api/site/session') return session();
      expect(init?.method).toBe('POST');
      return new Response('');
    });
    vi.stubGlobal('fetch', fetch);
    await request();
    expect(fetch.mock.calls.map(([path]) => path)).toEqual(['/api/site/session', endpoint]);
    const init = fetch.mock.calls[1][1];
    expect(init?.method).toBe('POST');
    expect(new Headers(init?.headers).get('X-CSRF-Token')).toBe(token);
  });

  it('does not send a TV mutation without a usable site session', async () => {
    const fetch = vi.fn(async () => new Response(null, { status: 401 }));
    vi.stubGlobal('fetch', fetch);
    await expect(api.testSource('https://fixture.example')).rejects.toHaveProperty('status', 401);
    expect(fetch).toHaveBeenCalledTimes(1);
  });

  it('returns to the same TV path and query after account login', () => {
    expect(siteLoginHref('/tv/live', '?url=abc')).toBe('/account/?next=%2Ftv%2Flive%3Furl%3Dabc');
    expect(siteLoginHref('/account/', '?q=fixture')).toBe('/account/?next=%2Ftv%2F');
  });
});
