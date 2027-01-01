// Press-and-hold for remote buttons.
// Repeating buttons (volume, arrows, channel): "down" on touch, then exactly one "up" on the
// first of release / cancel / finger leaving / app hidden. In between a "hold" every second tells
// the server the finger is still down: it repeats, and stops by itself 2.5 s after the last
// one (phone gone, "up" lost) and after 10 s in any case. Other buttons: one "press" per tap,
// sent on release while still on the button. Enter and Space are one "press" on every button.

export type ButtonEvent = 'press' | 'down' | 'hold' | 'up';

const CONFIRM_MS = 1000;

export function bindButton(el: HTMLElement | SVGElement, name: string, repeats: boolean,
                           send: (event: ButtonEvent, name: string) => void): () => void {
  let holding = false;
  let confirm: ReturnType<typeof setInterval> | undefined;
  let armed = false; // non-repeating: touched and not slid off yet

  const disabled = () => (el as HTMLButtonElement).disabled === true
    || el.getAttribute('aria-disabled') === 'true';

  const release = () => {
    if (!holding) return;
    holding = false;
    clearInterval(confirm);
    el.classList.remove('pressed');
    send('up', name);
  };

  const onDown = (e: Event) => {
    if (disabled() || (e as PointerEvent).button) return; // only the main mouse button
    // Touch pointers are captured implicitly, which would hide "finger slid off the button".
    const id = (e as PointerEvent).pointerId;
    if (id !== undefined && el.hasPointerCapture?.(id)) el.releasePointerCapture(id);
    if (repeats) {
      if (holding) return;
      holding = true;
      el.classList.add('pressed');
      send('down', name);
      confirm = setInterval(() => send('hold', name), CONFIRM_MS);
    } else {
      armed = true;
    }
  };

  const onUp = () => {
    if (repeats) release();
    else if (armed) {
      armed = false;
      if (!disabled()) send('press', name);
    }
  };

  const onLeave = () => {
    if (repeats) release();
    else armed = false;
  };

  const onVisibility = () => {
    if (document.visibilityState === 'hidden') onLeave();
  };

  const onKey = (e: Event) => {
    const { key, repeat } = e as KeyboardEvent;
    if (key !== 'Enter' && key !== ' ') return;
    e.preventDefault(); // the space bar would scroll
    if (!repeat && !disabled()) send('press', name);
  };

  el.addEventListener('keydown', onKey);
  el.addEventListener('pointerdown', onDown);
  el.addEventListener('pointerup', onUp);
  el.addEventListener('pointercancel', onLeave);
  el.addEventListener('pointerleave', onLeave);
  const noMenu = (e: Event) => e.preventDefault();
  el.addEventListener('contextmenu', noMenu);
  document.addEventListener('visibilitychange', onVisibility);
  window.addEventListener('blur', onLeave);

  return () => {
    release();
    el.removeEventListener('keydown', onKey);
    el.removeEventListener('pointerdown', onDown);
    el.removeEventListener('pointerup', onUp);
    el.removeEventListener('pointercancel', onLeave);
    el.removeEventListener('pointerleave', onLeave);
    el.removeEventListener('contextmenu', noMenu);
    document.removeEventListener('visibilitychange', onVisibility);
    window.removeEventListener('blur', onLeave);
  };
}
