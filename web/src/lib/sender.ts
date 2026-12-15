import type { ButtonEvent } from './hold';

/**
 * Sends button events so that, per button, each request starts only after the previous
 * one was answered. Without this a quick tap's "up" can reach the server before its
 * "down" (separate connections, a proxy in between), and the hold then runs until the
 * server's 10 s safety limit. Different buttons stay independent.
 */
export function orderedSender<T>(send: (event: ButtonEvent, name: string) => Promise<T>) {
  const tails = new Map<string, Promise<unknown>>();
  return (event: ButtonEvent, name: string): Promise<T> => {
    const previous = tails.get(name) ?? Promise.resolve();
    const next = previous.catch(() => undefined).then(() => send(event, name));
    tails.set(name, next);
    next.finally(() => { if (tails.get(name) === next) tails.delete(name); }).catch(() => {});
    return next;
  };
}
