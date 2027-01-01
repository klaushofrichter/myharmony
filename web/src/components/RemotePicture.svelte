<script lang="ts">
  import type { Snippet } from 'svelte';
  import type { RemoteDescription } from '../lib/api';
  import { bindButton, type ButtonEvent } from '../lib/hold';
  import { keyElements, screenArea } from '../lib/picture';

  let { remote, svg, enabled, repeats, send, selected = null, title, children }: {
    remote: RemoteDescription;
    svg: string; // passed the server's check: plain shapes only
    enabled: (key: string) => boolean;
    repeats: (key: string) => boolean;
    send: (event: ButtonEvent, key: string) => void;
    selected?: string | null;
    title: (key: string) => string;
    children?: Snippet; // on the remote's screen
  } = $props();

  let host: HTMLDivElement;
  let keys = $state.raw(new Map<string, SVGGElement>());
  let area = $state.raw<ReturnType<typeof screenArea>>(null);

  const labels = $derived(new Map([
    ...remote.buttons.map((b) => [b.key, b.label] as const),
    ...remote.fixed.map((f) => [f.key, f.label] as const),
    ...(remote.screen?.keys ?? []).map((k, i) => [k, `Screen entry ${i + 1}`] as const),
  ]));

  $effect(() => {
    host.innerHTML = svg;
    const root = host.querySelector('svg');
    if (!root) return;
    area = screenArea(root);
    // Not read back from `keys`: this effect would then start itself again and again.
    const found = keyElements(root, [...labels.keys()]);
    for (const [key, el] of found) {
      el.setAttribute('role', 'button');
      el.setAttribute('tabindex', '0');
      el.setAttribute('data-key', key);
      el.setAttribute('aria-label', labels.get(key)!);
    }
    keys = found;
  });

  // A string, so that a refresh with the same answer does not bind again and end a hold.
  const repeating = $derived([...keys.keys()].filter(repeats).join(' '));
  $effect(() => {
    const held = new Set(repeating.split(' '));
    const unbind = [...keys].map(([key, el]) =>
      bindButton(el, key, held.has(key), (event, name) => send(event, name)));
    return () => unbind.forEach((off) => off());
  });

  $effect(() => {
    for (const [key, el] of keys) {
      el.setAttribute('aria-disabled', String(!enabled(key)));
      el.classList.toggle('selected', key === selected);
      el.querySelector(':scope > title')?.remove();
      const tip = document.createElementNS('http://www.w3.org/2000/svg', 'title');
      tip.textContent = title(key);
      el.prepend(tip);
    }
  });
</script>

<div class="picture">
  <div class="drawing" bind:this={host}></div>
  {#if area && children}
    <div class="screen" style:left="{area.left}%" style:top="{area.top}%"
         style:width="{area.width}%" style:height="{area.height}%">
      {@render children()}
    </div>
  {/if}
</div>

<style>
  .picture { position: relative; width: min(100%, 340px); margin: 0 auto; container-type: inline-size; }
  .drawing :global(svg) { display: block; width: 100%; height: auto; }
  .drawing :global([data-key]) {
    cursor: pointer;
    outline: none;
    touch-action: manipulation;
    user-select: none;
    -webkit-user-select: none;
    -webkit-touch-callout: none;
    -webkit-tap-highlight-color: transparent;
  }
  .drawing :global([data-key][aria-disabled='true']) { opacity: 0.35; cursor: default; }
  .drawing :global([data-key][aria-disabled='false']:hover) { filter: brightness(1.25); }
  .drawing :global([data-key].pressed),
  .drawing :global([data-key][aria-disabled='false']:active) { filter: brightness(1.7); }
  .drawing :global([data-key]:focus-visible),
  .drawing :global([data-key].selected) { filter: drop-shadow(0 0 5px var(--accent)) drop-shadow(0 0 5px var(--accent)); }
  .screen { position: absolute; overflow: hidden; }
</style>
