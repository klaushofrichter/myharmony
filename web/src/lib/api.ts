// Talks to the myharmony server. The login cookie rides along (same origin).
// A 401 anywhere means the session is gone: listeners (the app shell) show the login.

export class Unauthorized extends Error {
  constructor() { super('login required'); }
}

export class ApiError extends Error {
  constructor(public status: number, public detail: string) { super(detail); }
}

/** What to show for a failed request: the server's detail, else `prefix` + the error. */
export function errorText(e: unknown, prefix = ''): string {
  if (e instanceof ApiError) return e.detail;
  return prefix + (e instanceof Error ? e.message : String(e));
}

const listeners = new Set<() => void>();

/** Called on every 401. Returns a function that removes the listener. */
export function onUnauthorized(fn: () => void): () => void {
  listeners.add(fn);
  return () => listeners.delete(fn);
}

async function request<T>(method: string, path: string, body?: BodyInit,
                          headers: Record<string, string> = {},
                          onResponse?: (res: Response) => void): Promise<T> {
  const res = await fetch(path, { method, body, credentials: 'same-origin',
                                  headers: { ...headers, 'x-myharmony-source': 'web' } });
  if (res.status === 401) {
    listeners.forEach((fn) => fn());
    throw new Unauthorized();
  }
  if (!res.ok) {
    let detail = res.statusText;
    try { detail = (await res.json()).detail ?? detail; } catch { /* not JSON */ }
    throw new ApiError(res.status, String(detail));
  }
  onResponse?.(res);
  if (res.status === 204) return undefined as T;
  const type = res.headers.get('content-type') ?? '';
  return (type.includes('json') ? await res.json() : await res.text()) as T;
}

export const get = <T>(path: string) => request<T>('GET', path);

export const post = <T>(path: string, body?: unknown) =>
  request<T>('POST', path, body === undefined ? undefined : JSON.stringify(body),
             body === undefined ? {} : { 'content-type': 'application/json' });

/** Text plus the setup revision it belongs to (the server's ETag). */
export async function getVersioned(path: string): Promise<{ text: string; revision: string | null }> {
  let revision: string | null = null;
  const text = await request<string>('GET', path, undefined, {}, (res) => {
    revision = res.headers.get('etag');
  });
  return { text, revision };
}

/** With a revision, the server refuses (409) if the setup changed since it was read. */
export const putText = (path: string, text: string, revision?: string | null) =>
  request<{ revision?: string } | undefined>('PUT', path, text, {
    'content-type': 'text/yaml', ...(revision ? { 'if-match': revision } : {}) });

/** A change to the setup that is refused (409) if it is no longer at `revision`. */
export const write = (method: 'PUT' | 'PATCH' | 'DELETE', path: string, revision: string, body?: unknown) =>
  request<{ revision: string; summary: string; notes: string[] }>(
    method, path, body === undefined ? undefined : JSON.stringify(body),
    { 'content-type': 'application/json', 'if-match': revision });

/** True when the secret was right (the server sets the login cookie). */
export async function login(secret: string): Promise<boolean> {
  try {
    await post('/api/login', { secret });
    return true;
  } catch (e) {
    if (e instanceof Unauthorized) return false;
    throw e;
  }
}

// ---- response shapes (server/src/myharmony/api/app.py) ----

export interface RunResult { ok: boolean; sent: string[]; error: string | null; warnings?: string[] }
export interface ActivityRef { id: string; name: string; short_name: string | null }
export interface RemoteInfo {
  simulate: boolean;
  current: string | null;
  activities: ActivityRef[];
  buttons: Record<string, { does: string; repeats: boolean }>;
  screen: { label: string; does: string }[];
  revision: string;
  loaded_at: string | null; // when a real remote was last loaded with the setup
}
export interface ScreenInfo { columns: number; rows: number; chars: number; keys: string[] }
/** server/src/myharmony/remotes/<id>/remote.json, and which activities it has. */
export interface RemoteDescription {
  id: string;
  name: string;
  notes: string;
  buttons: { key: string; function: string; label: string }[];
  fixed: { key: string; does: 'off' | 'activities' | 'page-back' | 'page-next' | 'none'; label: string }[];
  screen: ScreenInfo | null;
  loader: { kind: string; profile: string } | null;
  /** What is on the real remote; null if it cannot be loaded. */
  load: { status: 'never' | 'current' | 'changed' | 'unknown'; at: string | null; differs: string[] } | null;
  activities: string[];
}
export interface CheckActivity {
  id: string; name: string;
  from_off: string[]; switch_from: Record<string, string[]>; to_off: string[];
  buttons: Record<string, string | null>;
}
export interface CheckData { activities: CheckActivity[]; warnings: string[] }
export interface SendRecord {
  at: string; device: string; command: string; driver: string; ok: boolean; error: string | null;
}
export interface ImportReport { config: { activities: Record<string, { name: string }> }; warnings: string[] }
