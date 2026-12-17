<script lang="ts">
  import { onMount } from 'svelte';
  import { get, type SendRecord } from '../lib/api';
  import { timeOf } from '../lib/format';
  import { pollWhileVisible } from '../lib/poll';

  let entries = $state<SendRecord[]>([]);

  async function load() {
    try { entries = (await get<{ entries: SendRecord[] }>('/api/log')).entries; } catch { /* shell handles 401 */ }
  }

  const newestFirst = $derived(entries.toReversed());

  onMount(() => pollWhileVisible(load, 3000));
</script>

<p class="muted">The last 200 commands, newest first.</p>
{#if entries.length === 0}
  <p class="muted">Nothing sent yet.</p>
{:else}
  <ol class="log" data-testid="send-log">
    {#each newestFirst as e, i (i)}
      <li class:bad={!e.ok}>
        <span class="t">{timeOf(e.at)}</span>
        <span class="c">{e.device}: {e.command}</span>
        <span class="d">{e.driver}</span>
        {#if e.error}<div class="err">{e.error}</div>{/if}
      </li>
    {/each}
  </ol>
{/if}

<style>
  .log { list-style: none; padding: 0; margin: 0; font-size: 13px; font-family: ui-monospace, Menlo, monospace; }
  .log li { padding: 4px 0; border-bottom: 1px solid var(--panel); display: flex; flex-wrap: wrap; gap: 10px; }
  .t { color: var(--muted); }
  .c { flex: 1; }
  .d { color: var(--muted); }
  .bad .c { color: var(--danger); }
  .err { width: 100%; color: var(--danger); }
</style>
