import { afterEach, describe, expect, it, vi } from 'vitest';
import { ApiError, Unauthorized, errorText, get, getVersioned, login, onUnauthorized, post, putText } from '../src/lib/api';

function stubFetch(status: number, body: unknown = null, contentType = 'application/json') {
  const fn = vi.fn(async (_url: string, _init?: RequestInit) => new Response(
    status === 204 ? null : typeof body === 'string' ? body : JSON.stringify(body),
    { status, headers: { 'content-type': contentType } }));
  vi.stubGlobal('fetch', fn);
  return fn;
}

afterEach(() => vi.unstubAllGlobals());

describe('api client', () => {
  it('returns JSON on success and sends cookies', async () => {
    const fn = stubFetch(200, { ok: true });
    expect(await get('/api/remote')).toEqual({ ok: true });
    expect(fn.mock.calls[0][1]).toMatchObject({ credentials: 'same-origin' });
  });

  it('401 throws Unauthorized and notifies listeners', async () => {
    stubFetch(401, { detail: 'login required' });
    const seen = vi.fn();
    const off = onUnauthorized(seen);
    await expect(post('/api/fix')).rejects.toBeInstanceOf(Unauthorized);
    expect(seen).toHaveBeenCalledTimes(1);
    off();
  });

  it('422 throws ApiError with the server detail', async () => {
    stubFetch(422, { detail: "activity 'a': unknown device 'ghost'" });
    const err = await putText('/api/config', 'x').catch((e) => e);
    expect(err).toBeInstanceOf(ApiError);
    expect(err.status).toBe(422);
    expect(err.detail).toBe("activity 'a': unknown device 'ghost'");
  });

  it('every request says it comes from the web app', async () => {
    const fn = stubFetch(200, { ok: true });
    await get('/api/remote');
    await post('/api/fix', { a: 1 });
    await putText('/api/config', 'version: 1');
    for (const call of fn.mock.calls) {
      expect((call[1]?.headers as Record<string, string>)['x-myharmony-source']).toBe('web');
    }
  });

  it('getVersioned returns the text and its revision', async () => {
    const fn = vi.fn(async () => new Response('version: 1\n',
      { status: 200, headers: { 'content-type': 'text/yaml', etag: 'abc123' } }));
    vi.stubGlobal('fetch', fn);
    expect(await getVersioned('/api/config')).toEqual({ text: 'version: 1\n', revision: 'abc123' });
  });

  it('putText sends If-Match when given a revision', async () => {
    const fn = stubFetch(200, { revision: 'new' });
    await putText('/api/config', 'version: 1', 'abc123');
    expect((fn.mock.calls[0][1]?.headers as Record<string, string>)['if-match']).toBe('abc123');
  });

  it('putText sends text/yaml', async () => {
    const fn = stubFetch(204);
    await putText('/api/config', 'version: 1');
    const init = fn.mock.calls[0][1] as RequestInit;
    expect(init.method).toBe('PUT');
    expect(init.body).toBe('version: 1');
    expect((init.headers as Record<string, string>)['content-type']).toBe('text/yaml');
  });

  it('login posts the secret and reports success', async () => {
    const fn = stubFetch(204);
    expect(await login('s')).toBe(true);
    expect(JSON.parse((fn.mock.calls[0][1] as RequestInit).body as string)).toEqual({ secret: 's' });
    stubFetch(401, { detail: 'wrong secret' });
    expect(await login('nope')).toBe(false);
  });
});

describe('errorText', () => {
  it('shows the server detail, an error message, or the value', () => {
    expect(errorText(new ApiError(422, 'bad yaml'))).toBe('bad yaml');
    expect(errorText(new SyntaxError('Unexpected token'), 'Not a Harmony export: '))
      .toBe('Not a Harmony export: Unexpected token');
    expect(errorText(new ApiError(422, 'bad'), 'ignored: ')).toBe('bad');
    expect(errorText('boom')).toBe('boom');
  });
});
