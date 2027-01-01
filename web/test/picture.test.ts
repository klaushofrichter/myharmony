// @vitest-environment jsdom
import { beforeEach, describe, expect, it } from 'vitest';
import { cut, fits, keyElements, pages, rememberedRemote, screenArea } from '../src/lib/picture';

const screen = { columns: 2, rows: 2, chars: 9, keys: ['s1', 's2', 's3', 's4'] };

describe('pages', () => {
  it.each([[0, 1], [1, 1], [4, 1], [5, 2], [9, 3]])('%i entries need %i page(s)', (n, want) => {
    expect(pages(Array.from({ length: n }, (_, i) => i), screen)).toHaveLength(want);
  });
  it('keeps the order', () => {
    expect(pages([1, 2, 3, 4, 5], screen)).toEqual([[1, 2, 3, 4], [5]]);
  });
});

describe('fits', () => {
  it.each([['12345678', true], ['123456789', true], ['1234567890', false]])('%s: %s', (text, ok) => {
    expect(fits(text, screen)).toEqual({ used: text.length, max: 9, ok });
  });
  it('counts letters as people do', () => expect(fits('Fernsehén', screen).used).toBe(9));
  it('a remote without a screen has room for everything', () => {
    expect(fits('x'.repeat(40), null)).toEqual({ used: 40, max: 40, ok: true });
  });
  it('cut shows that something is missing', () => {
    expect(cut('PlayStation 5', screen)).toBe('PlayStati…');
    expect(cut('PS5', screen)).toBe('PS5');
  });
});

describe('rememberedRemote', () => {
  beforeEach(() => localStorage.clear());
  it('is simple at first, then what was chosen', () => {
    expect(rememberedRemote.get(['harmony-550'])).toBe('simple');
    rememberedRemote.set('harmony-550');
    expect(rememberedRemote.get(['harmony-550'])).toBe('harmony-550');
  });
  it('is simple when the remote is gone', () => {
    rememberedRemote.set('old');
    expect(rememberedRemote.get(['harmony-550'])).toBe('simple');
  });
});

describe('the drawing', () => {
  const host = document.createElement('div');
  host.innerHTML = `<svg viewBox="0 0 200 400"><rect id="screen" x="20" y="40" width="100" height="80"/>
    <g id="key-mute"></g><g id="key-s1"></g></svg>`;
  const svg = host.querySelector('svg')!;
  it('finds its keys', () => {
    expect([...keyElements(svg, ['mute', 's1', 'nope']).keys()]).toEqual(['mute', 's1']);
  });
  it('knows where the screen is, in percent', () => {
    expect(screenArea(svg)).toEqual({ left: 10, top: 10, width: 50, height: 20 });
  });
});
