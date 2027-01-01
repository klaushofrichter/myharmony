<script lang="ts">
  // How much of a text the chosen remote's screen shows.
  import type { ScreenInfo } from '../lib/api';
  import { fits } from '../lib/picture';

  let { text, screen }: { text: string; screen: ScreenInfo | null } = $props();
  const fit = $derived(fits(text, screen));
</script>

{#if screen}
  <span class="counter" class:warnings={!fit.ok}>{fit.used} of {fit.max}{fit.ok ? '' : ': will be cut'}</span>
{/if}

<style>
  .counter { font-size: 12px; color: var(--muted); }
  .warnings { color: var(--warn); }
</style>
