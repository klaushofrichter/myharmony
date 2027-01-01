<script lang="ts">
  // A loaded remote starts activities by itself, and the server cannot see that.
  import { post, type RemoteInfo, type RunResult } from '../lib/api';

  let { info, run, refresh }: {
    info: RemoteInfo;
    run: (action: () => Promise<RunResult | null>) => Promise<void>;
    refresh: () => Promise<void>;
  } = $props();

  async function assume(id: string) {
    await run(() => post<RunResult>(`/api/activities/${id}/assume`));
    await refresh();
  }
</script>

{#if info.loaded_at}
  <details>
    <summary>Started with the real remote?</summary>
    <p class="muted">Say what is running, so that the buttons here fit. Nothing is sent.</p>
    {#each info.activities.filter((a) => a.id !== info.current) as a (a.id)}
      <button onclick={() => assume(a.id)}>{a.name} is already running</button>
    {/each}
  </details>
{/if}

<style>
  details { margin: 18px auto 0; max-width: 340px; font-size: 14px; }
  summary { cursor: pointer; color: var(--muted); text-align: center; padding: 8px; }
  p { margin: 4px 0 8px; }
  button { display: block; width: 100%; padding: 8px 12px; margin-bottom: 6px; font-size: 14px; }
</style>
