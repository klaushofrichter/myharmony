import { bindButton, type ButtonEvent } from './hold';

export interface HoldParams {
  name: string;
  repeats: boolean;
  send: (event: ButtonEvent, name: string) => void;
}

/** Svelte action: `<button use:holdable={{ name, repeats, send }}>`. */
export function holdable(el: HTMLElement, params: HoldParams) {
  let unbind = bindButton(el, params.name, params.repeats, params.send);
  return {
    update(next: HoldParams) {
      if (next.name === params.name && next.repeats === params.repeats) return;
      unbind();
      params = next;
      unbind = bindButton(el, next.name, next.repeats, next.send);
    },
    destroy() { unbind(); },
  };
}
