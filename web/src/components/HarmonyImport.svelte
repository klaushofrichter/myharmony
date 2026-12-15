<script lang="ts">
  import { ApiError, post, type ImportReport } from '../lib/api';

  let { onapplied }: { onapplied: () => void } = $props();
  let hub = $state<unknown>(null);
  let report = $state<ImportReport | null>(null);
  let error = $state('');
  let applied = $state(false);

  async function pick(e: Event) {
    const file = (e.target as HTMLInputElement).files?.[0];
    report = null; error = ''; applied = false;
    if (!file) return;
    try {
      hub = JSON.parse(await file.text());
      report = await post<ImportReport>('/api/import/harmony', hub);
    } catch (err) {
      error = err instanceof ApiError ? err.detail : `Not a Harmony export: ${String(err)}`;
    }
  }

  async function apply() {
    if (!confirm('Replace the current setup with this import?')) return;
    try {
      await post<ImportReport>('/api/import/harmony?apply=true', hub);
      applied = true;
      onapplied();
    } catch (err) {
      error = err instanceof ApiError ? err.detail : String(err);
    }
  }
</script>

<p class="muted">Choose a Harmony Hub configuration export (JSON). You see what it becomes before anything changes.</p>
<input type="file" accept="application/json,.json" onchange={pick} aria-label="Harmony export file" />
{#if error}<p class="error-box" role="alert">{error}</p>{/if}
{#if report}
  <h4>Activities</h4>
  <ul>{#each Object.entries(report.config.activities) as [id, a] (id)}<li>{a.name}</li>{/each}</ul>
  {#if report.warnings.length}
    <h4>Warnings</h4>
    <ul class="warnings">{#each report.warnings as w, i (i)}<li>{w}</li>{/each}</ul>
  {/if}
  {#if applied}
    <p class="ok">Imported. The new setup is active.</p>
  {:else}
    <button class="primary" onclick={apply}>Replace current setup</button>
  {/if}
{/if}

<style>
  .muted { color: var(--muted); font-size: 13px; }
  .warnings { color: var(--warn); }
  .ok { color: #30a46c; }
  button { padding: 8px 18px; }
  h4 { margin: 12px 0 4px; }
</style>
