import { describe, expect, it } from 'vitest';
import { MAIN, extras, label } from '../src/lib/layout';

describe('layout', () => {
  it('extras are mapped buttons not on the main layout, in the order given', () => {
    const b = { does: 'x', repeats: false };
    expect(extras({ Off: b, ActivityTV: b, Red: b, Blue: b, VolumeUp: b })).toEqual(['Red', 'Blue']);
  });

  it('main layout has the D-pad and volume', () => {
    const flat = MAIN.flat();
    for (const name of ['DirectionUp', 'Select', 'VolumeUp', 'Mute', 'Play']) expect(flat).toContain(name);
  });

  it('labels', () => {
    expect(label('DirectionUp')).toBe('▲');
    expect(label('VolumeUp')).toBe('Vol +');
    expect(label('Number7')).toBe('7');
    expect(label('Red')).toBe('Red');
    expect(label('SkipForward')).toBe('⏭');
  });
});
