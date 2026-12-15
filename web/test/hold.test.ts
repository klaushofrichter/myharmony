// @vitest-environment jsdom
import { beforeEach, describe, expect, it } from 'vitest';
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

  it('unbind removes the listeners and releases a running hold', () => {
    const off = bindButton(el, 'VolumeUp', true, (e) => sent.push(e));
    fire(el, 'pointerdown');
    off();
    fire(el, 'pointerdown');
    expect(sent).toEqual(['down', 'up']);
  });
});
