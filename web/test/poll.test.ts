import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { pollWhileVisible } from '../src/lib/poll';

let visibility = 'visible';

describe('pollWhileVisible', () => {
  beforeEach(() => {
    vi.useFakeTimers();
    visibility = 'visible';
    vi.spyOn(document, 'visibilityState', 'get').mockImplementation(() => visibility as DocumentVisibilityState);
  });
  afterEach(() => { vi.useRealTimers(); vi.restoreAllMocks(); });

  it('runs at once, then every interval while visible', () => {
    const fn = vi.fn();
    const stop = pollWhileVisible(fn, 1000);
    expect(fn).toHaveBeenCalledTimes(1);
    vi.advanceTimersByTime(2000);
    expect(fn).toHaveBeenCalledTimes(3);
    stop();
  });

  it('skips while hidden and runs as soon as the page is shown again', () => {
    const fn = vi.fn();
    const stop = pollWhileVisible(fn, 1000);
    visibility = 'hidden';
    vi.advanceTimersByTime(3000);
    expect(fn).toHaveBeenCalledTimes(1);
    visibility = 'visible';
    document.dispatchEvent(new Event('visibilitychange'));
    expect(fn).toHaveBeenCalledTimes(2);
    stop();
  });

  it('stops for good when the returned function is called', () => {
    const fn = vi.fn();
    pollWhileVisible(fn, 1000)();
    vi.advanceTimersByTime(3000);
    document.dispatchEvent(new Event('visibilitychange'));
    expect(fn).toHaveBeenCalledTimes(1);
  });
});
