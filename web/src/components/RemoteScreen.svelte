<script lang="ts">
  import type { ScreenInfo } from '../lib/api';
  import { cut } from '../lib/picture';

  let { screen, heading, entries, page, pageCount, busy = false, tap, open, turn }: {
    screen: ScreenInfo;
    heading: string;
    entries: string[]; // of this page, in reading order
    page: number;
    pageCount: number;
    busy?: boolean;
    tap?: (index: number) => void; // within the page
    open?: () => void; // a click anywhere on the screen
    turn?: () => void; // to the next page; also for remotes without keys for it
  } = $props();
</script>

<!-- With a keyboard, the entries and the keys beside the screen do the same. -->
<!-- svelte-ignore a11y_click_events_have_key_events, a11y_no_static_element_interactions -->
<div class="lcd" class:clickable={open} data-testid="remote-screen" onclick={open}>
  <p>
    <span>{heading}</span>
    {#if pageCount > 1}
      {#if turn}<button aria-label="Next page" title="Next page" onclick={turn}>{page + 1}/{pageCount}</button>
      {:else}{page + 1}/{pageCount}{/if}
    {/if}
  </p>
  <div class="entries" style:grid-template-columns="repeat({screen.columns}, minmax(0, 1fr))"
       style:grid-template-rows="repeat({screen.rows}, minmax(0, 1fr))">
    {#each entries as text, i (i)}
      <button class:end={i % screen.columns === screen.columns - 1 && screen.columns > 1}
              disabled={busy} title={text} aria-label={text} onclick={() => tap?.(i)}>{cut(text, screen)}</button>
    {/each}
  </div>
</div>

<style>
  .lcd {
    height: 100%;
    display: flex;
    flex-direction: column;
    padding: 1.5cqw;
    color: #1c2417;
    font-family: ui-monospace, Menlo, Consolas, monospace;
    font-size: 4.4cqw;
  }
  .clickable { cursor: pointer; }
  p { display: flex; justify-content: space-between; gap: 2cqw; margin: 0; padding-bottom: 0.6cqw; border-bottom: 1px solid #1c2417; font-size: 3.6cqw; white-space: nowrap; }
  span { overflow: hidden; }
  p button { padding-inline: 2cqw; text-decoration: underline; }
  .entries { flex: 1; display: grid; min-height: 0; }
  button {
    all: unset;
    cursor: pointer;
    display: flex;
    align-items: center;
    white-space: nowrap;
    overflow: hidden;
    user-select: none;
    -webkit-user-select: none;
    touch-action: manipulation;
  }
  button.end { justify-content: flex-end; }
  button:focus-visible { outline: 2px solid #1c2417; outline-offset: -2px; }
  button:disabled { opacity: 0.5; cursor: default; }
</style>
