<script lang="ts">
  import { get, type CheckData } from '../lib/api';
  import { stepsText } from '../lib/format';

  let { reloadKey = 0 }: { reloadKey?: number } = $props();
  let data = $state<CheckData | null>(null);
  let failed = $state('');

  $effect(() => {
    void reloadKey;
    get<CheckData>('/api/check').then((d) => { data = d; failed = ''; })
      .catch((e) => { failed = String(e?.message ?? e); });
  });

  const nameOf = (id: string) => data?.activities.find((a) => a.id === id)?.name ?? id;
</script>

{#if failed}<p class="error-box">{failed}</p>{/if}
{#if data}
  <h3>Warnings</h3>
  {#if data.warnings.length}
    <ul class="warnings">{#each data.warnings as w, i (i)}<li>{w}</li>{/each}</ul>
  {:else}
    <p class="muted">None.</p>
  {/if}

  {#each data.activities as a (a.id)}
    <details>
      <summary>{a.name} <span class="muted">({a.id})</span></summary>
      <h4>Start from all off</h4>
      <pre>{stepsText(a.from_off)}</pre>
      {#each Object.entries(a.switch_from) as [from, lines] (from)}
        <h4>Switch from {nameOf(from)}</h4>
        <pre>{stepsText(lines)}</pre>
      {/each}
      <h4>Off from here</h4>
      <pre>{stepsText(a.to_off)}</pre>
      <h4>Buttons</h4>
      <table>
        <tbody>
          {#each Object.entries(a.buttons).filter(([, v]) => v) as [b, v] (b)}
            <tr><td>{b}</td><td>{v}</td></tr>
          {/each}
        </tbody>
      </table>
      <p class="muted">Not mapped: {Object.entries(a.buttons).filter(([, v]) => !v).map(([b]) => b).join(', ') || 'none'}</p>
    </details>
  {/each}
{/if}

<style>
  .warnings { padding-left: 18px; color: var(--warn); }
  .warnings li { margin-bottom: 6px; }
  details { background: var(--panel); border-radius: 12px; padding: 10px 14px; margin-bottom: 8px; }
  summary { cursor: pointer; font-weight: 600; }
  h4 { margin: 12px 0 4px; font-size: 13px; color: var(--muted); }
  pre { margin: 0; white-space: pre-wrap; font-size: 13px; }
  table { font-size: 13px; border-collapse: collapse; }
  td { padding: 2px 12px 2px 0; vertical-align: top; }
  .muted { color: var(--muted); font-size: 13px; }
</style>
