<script lang="ts">
  // The running activity's screen entries, for layouts that have no remote screen.
  import { post, type RemoteInfo, type RunResult } from '../lib/api';

  let { info, run }: {
    info: RemoteInfo;
    run: (action: () => Promise<RunResult | null>) => void;
  } = $props();
</script>

{#if info.screen.length}
  <section aria-label="Extras">
    {#each info.screen as entry, i (i)}
      <button title={entry.does} onclick={() => run(() => post<RunResult>(`/api/screen/${i}`,
              { activity: info.current, label: entry.label }))}>{entry.label}</button>
    {/each}
  </section>
{/if}

<style>
  section { display: flex; flex-wrap: wrap; gap: 8px; margin-bottom: 18px; }
  button { padding: 8px 14px; font-size: 14px; }
</style>
