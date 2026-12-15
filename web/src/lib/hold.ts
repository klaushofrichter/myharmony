// Press-and-hold for remote buttons.
// Repeating buttons (volume, arrows, channel): "down" on touch, then exactly one "up" on the
// first of release / cancel / finger leaving / app hidden; the server repeats in between and
// stops by itself after 10 s if every "up" is lost. Other buttons: one "press" per tap,
// sent on release while still on the button.

export type ButtonEvent = 'press' | 'down' | 'up';

export function bindButton(el: HTMLElement, name: string, repeats: boolean,
                           send: (event: ButtonEvent, name: string) => void): () => void {
  let holding = false;
  let armed = false; // non-repeating: touched and not slid off yet

  const disabled = () => (el as HTMLButtonElement).disabled === true;

  const release = () => {
    if (!holding) return;
    holding = false;
    el.classList.remove('pressed');
    send('up', name);
  };

  const onDown = (e: Event) => {
    if (disabled()) return;
    // Touch pointers are captured implicitly, which would hide "finger slid off the button".
    const id = (e as PointerEvent).pointerId;
    if (id !== undefined && el.hasPointerCapture?.(id)) el.releasePointerCapture(id);
    if (repeats) {
      if (holding) return;
      holding = true;
      el.classList.add('pressed');
      send('down', name);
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
    el.removeEventListener('pointerdown', onDown);
    el.removeEventListener('pointerup', onUp);
    el.removeEventListener('pointercancel', onLeave);
    el.removeEventListener('pointerleave', onLeave);
    el.removeEventListener('contextmenu', noMenu);
    document.removeEventListener('visibilitychange', onVisibility);
    window.removeEventListener('blur', onLeave);
  };
}
