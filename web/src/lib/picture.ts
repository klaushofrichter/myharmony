// Helpers for showing a remote's drawing (server/src/myharmony/remotes/<id>/).

import type { ScreenInfo } from './api';

/** The groups with id="key-<key>", for the keys that the drawing has. */
export function keyElements(svg: SVGElement, keys: string[]): Map<string, SVGGElement> {
  const found = new Map<string, SVGGElement>();
  for (const key of keys) {
    const el = svg.querySelector<SVGGElement>(`[id="key-${key}"]`);
    if (el) found.set(key, el);
  }
  return found;
}

/** Where the drawing's screen is, in percent of the whole drawing. */
export function screenArea(svg: SVGElement): { left: number; top: number; width: number; height: number } | null {
  const rect = svg.querySelector('[id="screen"]');
  const [x0, y0, w, h] = (svg.getAttribute('viewBox') ?? '').split(/[\s,]+/).map(Number);
  if (!rect || !w || !h) return null;
  const at = (name: string) => Number(rect.getAttribute(name) ?? 0);
  return { left: 100 * (at('x') - x0) / w, top: 100 * (at('y') - y0) / h,
           width: 100 * at('width') / w, height: 100 * at('height') / h };
}

/** What the screen shows page by page; there is always one page, even if it is empty. */
export function pages<T>(items: T[], screen: ScreenInfo): T[][] {
  const size = screen.columns * screen.rows;
  const out: T[][] = [];
  for (let i = 0; i < items.length; i += size) out.push(items.slice(i, i + size));
  return out.length ? out : [[]];
}

/** Labels have at most 40 characters in the setup; a screen usually shows fewer. */
export const MAX_LABEL = 40;

export function fits(text: string, screen: ScreenInfo | null): { used: number; max: number; ok: boolean } {
  const used = [...text].length;
  const max = screen?.chars ?? MAX_LABEL;
  return { used, max, ok: used <= max };
}

export function cut(text: string, screen: ScreenInfo): string {
  return fits(text, screen).ok ? text : [...text].slice(0, screen.chars).join('') + '…';
}

const STORED = 'myharmony.remote';

/** Which remote this browser shows: an id, or "simple" for the plain layout. */
export const rememberedRemote = {
  get(known: string[]): string {
    let id: string | null = null;
    try { id = localStorage.getItem(STORED); } catch { /* storage is off: nothing remembered */ }
    return id !== null && known.includes(id) ? id : 'simple';
  },
  set(id: string) {
    try { localStorage.setItem(STORED, id); } catch { /* only remembered until reload */ }
  },
};
