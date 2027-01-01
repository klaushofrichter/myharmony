import { describe, expect, it } from 'vitest';
import { orderedSender } from '../src/lib/sender';

function deferred() {
  let resolve!: () => void;
  const promise = new Promise<void>((r) => { resolve = r; });
  return { promise, resolve };
}

const tick = () => new Promise((r) => setTimeout(r, 0));

describe('orderedSender', () => {
  it('sends a button\'s "up" only after its "down" has been answered', async () => {
    const started: string[] = [];
    const gates: Record<string, ReturnType<typeof deferred>> = {};
    const send = orderedSender(async (event, name) => {
      started.push(`${name}:${event}`);
      gates[`${name}:${event}`] = deferred();
      await gates[`${name}:${event}`].promise;
    });
    send('down', 'VolumeUp');
    send('up', 'VolumeUp');
    await tick();
    expect(started).toEqual(['VolumeUp:down']);
    gates['VolumeUp:down'].resolve();
    await tick();
    expect(started).toEqual(['VolumeUp:down', 'VolumeUp:up']);
  });

  it('different buttons do not wait for each other', async () => {
    const started: string[] = [];
    const send = orderedSender(async (event, name) => {
      started.push(`${name}:${event}`);
      await new Promise(() => {}); // never answers
    });
    send('down', 'VolumeUp');
    send('press', 'Mute');
    await tick();
    expect(started).toEqual(['VolumeUp:down', 'Mute:press']);
  });

  it('a failed request does not block the next one', async () => {
    const started: string[] = [];
    const send = orderedSender(async (event, name) => {
      started.push(`${name}:${event}`);
      if (event === 'down') throw new Error('network');
    });
    send('down', 'VolumeUp').catch(() => {});
    await send('up', 'VolumeUp');
    expect(started).toEqual(['VolumeUp:down', 'VolumeUp:up']);
  });

  it('drops a "hold" while the previous request is unanswered, never the "up"', async () => {
    const started: string[] = [];
    const gate = deferred();
    const send = orderedSender(async (event) => { started.push(event); await gate.promise; });
    send('down', 'VolumeUp');
    send('hold', 'VolumeUp');
    send('hold', 'VolumeUp');
    send('up', 'VolumeUp');
    gate.resolve();
    await tick();
    expect(started).toEqual(['down', 'up']);
  });

  it('sends a "hold" when nothing is waiting', async () => {
    const started: string[] = [];
    const send = orderedSender(async (event) => { started.push(event); });
    await send('down', 'VolumeUp');
    await tick();
    await send('hold', 'VolumeUp');
    expect(started).toEqual(['down', 'hold']);
  });
});
