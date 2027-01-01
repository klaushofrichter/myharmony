<script lang="ts">
  import type { RemoteInfo } from '../lib/api';

  let { info, activities, busy, start }: {
    info: RemoteInfo;
    activities: { id: string; name: string }[];
    busy: string | null; // activity being started
    start: (id: string) => void;
  } = $props();
</script>

<section class="activities" aria-label="Activities">
  {#each activities as a (a.id)}
    <button class="chip" class:current={info.current === a.id} aria-pressed={info.current === a.id}
            disabled={busy !== null} onclick={() => start(a.id)}>
      {busy === a.id ? 'Starting…' : a.name}
    </button>
  {/each}
  <button class="chip off" class:current={info.current === null} disabled={busy !== null}
          onclick={() => start('off')}>
    {busy === 'off' ? 'Turning off…' : 'Off'}
  </button>
</section>

<style>
  section { margin-bottom: 18px; }
  .activities { display: grid; grid-template-columns: 1fr 1fr; gap: 8px; }
  .chip { padding: 12px 10px; font-size: 15px; text-align: center; }
  .chip.current { background: var(--accent); color: white; }
  .chip.off.current { background: var(--key-active); }
  .chip.off:not(.current) { color: #ff9b9e; }
</style>
