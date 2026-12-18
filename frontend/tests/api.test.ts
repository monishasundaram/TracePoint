import { afterEach, describe, expect, it, vi } from 'vitest';
import { apiRequest, ApiError } from '@/lib/api';

afterEach(() => vi.unstubAllGlobals());

describe('apiRequest', () => {
  it('sends a same-origin request with the in-memory bearer token', async () => {
    const fetchMock = vi.fn().mockResolvedValue(new Response(JSON.stringify({ ok: true }), { status: 200, headers: { 'content-type': 'application/json' } }));
    vi.stubGlobal('fetch', fetchMock);
    await expect(apiRequest<{ok:boolean}>('/users/me', { token: 'access-token' })).resolves.toEqual({ok:true});
    expect(fetchMock).toHaveBeenCalledWith('/api/v1/users/me', expect.objectContaining({ credentials: 'include' }));
    expect(fetchMock.mock.calls[0][1].headers.get('Authorization')).toBe('Bearer access-token');
  });

  it('surfaces the server error envelope', async () => {
    vi.stubGlobal('fetch', vi.fn().mockResolvedValue(new Response(JSON.stringify({ error: { code: 'NOT_FOUND', message: 'Not visible' } }), { status: 404, headers: { 'content-type': 'application/json' } })));
    let received: unknown;
    try { await apiRequest('/restricted'); } catch (error) { received = error; }
    expect(received).toBeInstanceOf(ApiError);
    expect(received).toMatchObject({ status: 404, code: 'NOT_FOUND', message: 'Not visible' });
  });
});
