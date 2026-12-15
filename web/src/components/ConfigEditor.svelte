<script lang="ts">
  import { onMount } from 'svelte';
  import { ApiError, get, putText } from '../lib/api';

  let { onsaved }: { onsaved: () => void } = $props();
  let text = $state('');
  let error = $state('');
  let saved = $state(false);
  let busy = $state(false);

  async function load() {
    text = await get<string>('/api/config');
  }

  async function save() {
    busy = true; error = ''; saved = false;
    try {
      await putText('/api/config', text);
      saved = true;
      onsaved();
    } catch (e) {
      error = e instanceof ApiError ? e.detail : String(e);
    } finally {
      busy = false;
    }
  }

  onMount(load);
</script>

<p class="muted">The whole setup as YAML. Saving checks it first; if anything is wrong, nothing changes.</p>
<textarea bind:value={text} spellcheck="false" aria-label="Configuration (YAML)"
          oninput={() => (saved = false)}></textarea>
<div class="actions">
  <button class="primary" onclick={save} disabled={busy}>Save</button>
  <button onclick={load} disabled={busy}>Revert</button>
  {#if saved}<span class="ok">Saved</span>{/if}
</div>
{#if error}<p class="error-box" role="alert" data-testid="config-error">{error}</p>{/if}

<style>
  textarea { width: 100%; min-height: 55vh; font-family: ui-monospace, Menlo, monospace; font-size: 13px; }
  .actions { display: flex; gap: 8px; align-items: center; margin: 8px 0; }
  .actions button { padding: 8px 18px; }
  .ok { color: #30a46c; }
  .muted { color: var(--muted); font-size: 13px; }
</style>
