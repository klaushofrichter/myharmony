import { describe, expect, it } from 'vitest';
import { appOnly, complete, withButton, type Step, movedUp } from '../src/lib/edit';

const mute: Step = { kind: 'command', device: 'avr', command: 'Mute' };
const wait: Step = { kind: 'delay', delay_ms: 500 };

describe('withButton', () => {
  const own = { Red: [mute], Blue: [wait] };
  it('adds and replaces, and leaves the others and the original alone', () => {
    expect(withButton(own, 'Menu', [mute])).toEqual({ ...own, Menu: [mute] });
    expect(withButton(own, 'Red', [wait])).toEqual({ Red: [wait], Blue: [wait] });
    expect(own).toEqual({ Red: [mute], Blue: [wait] });
  });
  it('null goes back to the default, an empty list means "does nothing"', () => {
    expect(withButton(own, 'Red', null)).toEqual({ Blue: [wait] });
    expect(withButton(own, 'Red', [])).toEqual({ Red: [], Blue: [wait] });
  });
});

describe('appOnly', () => {
  const devices = [{ id: 'avr', name: 'Denon', commands: ['Mute', 'Net'], ir_commands: ['Mute'] }];
  const cases: [string, Step[], boolean][] = [
    ['infrared with a code', [mute, wait], false],
    ['no infrared code', [mute, { ...mute, command: 'Net' }], true],
    ['a device that is gone', [{ ...mute, device: 'x' }], true],
    ['waiting for a state', [{ kind: 'wait_for', device: 'avr', state: 'power', equals: 'on' }], true],
    ['holding a button', [{ ...mute, hold_ms: 900 }], true],
    ['nothing', [], false]];
  it.each(cases)('%s', (_, steps, want) => expect(appOnly(steps, devices)).toBe(want));
});

it('complete: every step names a command, and waits are sensible', () => {
  expect(complete([mute, wait])).toBe(true);
  expect(complete([{ ...mute, command: '' }])).toBe(false);
  expect(complete([{ kind: 'delay', delay_ms: NaN }])).toBe(false);
  expect(complete([{ kind: 'delay', delay_ms: -1 }])).toBe(false);
  expect(complete([{ kind: 'delay', delay_ms: 60000 }])).toBe(true);
  expect(complete([{ kind: 'delay', delay_ms: 60001 }])).toBe(false);
});

it('moving an entry up leaves the original list alone', () => {
  const list = ['a', 'b', 'c'];
  expect(movedUp(list, 2)).toEqual(['a', 'c', 'b']);
  expect(list).toEqual(['a', 'b', 'c']);
});
