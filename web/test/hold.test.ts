// @vitest-environment jsdom
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { bindButton } from '../src/lib/hold';

function fire(el: EventTarget, type: string) {
  el.dispatchEvent(new Event(type, { bubbles: true }));
}

function setHidden(hidden: boolean) {
  Object.defineProperty(document, 'visibilityState', { value: hidden ? 'hidden' : 'visible', configurable: true });
  document.dispatchEvent(new Event('visibilitychange'));
}

describe('bindButton', () => {
  let el: HTMLButtonElement;
  let sent: string[];
  beforeEach(() => {
    el = document.createElement('button');
    document.body.append(el);
    sent = [];
    setHidden(false);
  });

  it('repeating: down on press, up on pointercancel', () => {
    bindButton(el, 'VolumeUp', true, (e) => sent.push(e));
    fire(el, 'pointerdown');
    fire(el, 'pointercancel');
    expect(sent).toEqual(['down', 'up']);
  });

  it.each([true, false])('only the main mouse button counts (repeating: %s)', (repeats) => {
    bindButton(el, 'VolumeUp', repeats, (e) => sent.push(e));
    for (const button of [1, 2]) {
      el.dispatchEvent(new MouseEvent('pointerdown', { button }));
      el.dispatchEvent(new MouseEvent('pointerup', { button }));
    }
    expect(sent).toEqual([]);
  });

  it('repeating: only one up when leave and up both happen', () => {
    bindButton(el, 'VolumeUp', true, (e) => sent.push(e));
    fire(el, 'pointerdown');
    fire(el, 'pointerleave');
    fire(el, 'pointerup');
    expect(sent).toEqual(['down', 'up']);
  });

  it('repeating: app hidden while holding sends up', () => {
    bindButton(el, 'VolumeUp', true, (e) => sent.push(e));
    fire(el, 'pointerdown');
    setHidden(true);
    expect(sent).toEqual(['down', 'up']);
  });

  it('repeating: hidden without a hold sends nothing', () => {
    bindButton(el, 'VolumeUp', true, (e) => sent.push(e));
    setHidden(true);
    expect(sent).toEqual([]);
  });

  it('non-repeating: a tap is one press', () => {
    bindButton(el, 'Mute', false, (e) => sent.push(e));
    fire(el, 'pointerdown');
    fire(el, 'pointerup');
    expect(sent).toEqual(['press']);
  });

  it('non-repeating: sliding off before release sends nothing', () => {
    bindButton(el, 'Mute', false, (e) => sent.push(e));
    fire(el, 'pointerdown');
    fire(el, 'pointerleave');
    fire(el, 'pointerup');
    expect(sent).toEqual([]);
  });

  describe('while held', () => {
    beforeEach(() => { vi.useFakeTimers(); });
    afterEach(() => { vi.useRealTimers(); });

    it('confirms every second until release', () => {
      bindButton(el, 'VolumeUp', true, (e) => sent.push(e));
      fire(el, 'pointerdown');
      vi.advanceTimersByTime(2500);
      fire(el, 'pointerup');
      vi.advanceTimersByTime(5000);
      expect(sent).toEqual(['down', 'hold', 'hold', 'up']);
    });

    it('stops confirming when the button goes away', () => {
      const off = bindButton(el, 'VolumeUp', true, (e) => sent.push(e));
      fire(el, 'pointerdown');
      off();
      vi.advanceTimersByTime(5000);
      expect(sent).toEqual(['down', 'up']);
    });

    it('a normal button confirms nothing', () => {
      bindButton(el, 'Mute', false, (e) => sent.push(e));
      fire(el, 'pointerdown');
      vi.advanceTimersByTime(5000);
      expect(sent).toEqual([]);
    });
  });

  it('aria-disabled counts as disabled, for keys that are drawings', () => {
    el.setAttribute('aria-disabled', 'true');
    bindButton(el, 'Mute', false, (e) => sent.push(e));
    fire(el, 'pointerdown');
    fire(el, 'pointerup');
    el.dispatchEvent(new KeyboardEvent('keydown', { key: 'Enter' }));
    expect(sent).toEqual([]);
  });

  it.each(['Enter', ' '])('the key "%s" is one press, also when it repeats', (key) => {
    const g = document.createElementNS('http://www.w3.org/2000/svg', 'g');
    bindButton(g, 'VolumeUp', true, (e) => sent.push(e));
    const first = new KeyboardEvent('keydown', { key, cancelable: true });
    g.dispatchEvent(first);
    g.dispatchEvent(new KeyboardEvent('keydown', { key, repeat: true }));
    g.dispatchEvent(new KeyboardEvent('keydown', { key: 'x' }));
    expect(sent).toEqual(['press']);
    expect(first.defaultPrevented).toBe(true); // the space bar must not scroll the page
  });

  it('unbind removes the listeners and releases a running hold', () => {
    const off = bindButton(el, 'VolumeUp', true, (e) => sent.push(e));
    fire(el, 'pointerdown');
    off();
    fire(el, 'pointerdown');
    expect(sent).toEqual(['down', 'up']);
  });
});
