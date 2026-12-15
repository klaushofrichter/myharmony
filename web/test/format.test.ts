import { describe, expect, it } from 'vitest';
import { stepsText, timeOf } from '../src/lib/format';

describe('format', () => {
  it('empty step list reads as nothing to send', () => {
    expect(stepsText([])).toBe('nothing to send');
    expect(stepsText(['a: B', 'wait 1.0 s'])).toBe('1. a: B\n2. wait 1.0 s');
  });

  it('time of day from an ISO timestamp', () => {
    expect(timeOf('2026-12-15T10:00:05.123Z')).toMatch(/^\d\d:\d\d:\d\d$/);
  });
});
