<script lang="ts">
  import { onMount } from 'svelte';
  import { errorText, get, putText } from '../lib/api';
  import { drafts } from '../lib/shared.svelte';

  let { onsaved }: { onsaved: () => void } = $props();
  let error = $state('');
  let saved = $state(false);
  let busy = $state(false);

  async function load() {
    error = '';
    try {
      drafts.config = await get<string>('/api/config');
    } catch (e) {
      error = errorText(e, 'Could not load the config: ');
    }
  }

  async function save() {
    busy = true; error = ''; saved = false;
    try {
      await putText('/api/config', drafts.config ?? '');
      saved = true;
      onsaved();
    } catch (e) {
      error = errorText(e);
    } finally {
      busy = false;
    }
  }

  onMount(() => { if (drafts.config === null) load(); });
</script>

<p class="muted">The whole setup as YAML. Saving checks it first; if anything is wrong, nothing changes.</p>
<textarea bind:value={drafts.config} spellcheck="false" aria-label="Configuration (YAML)"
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
</style>
