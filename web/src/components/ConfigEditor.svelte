<script lang="ts">
  import { onMount } from 'svelte';
  import { ApiError, errorText, getVersioned, putText } from '../lib/api';
  import { drafts } from '../lib/shared.svelte';

  let { onsaved }: { onsaved: () => void } = $props();
  let error = $state('');
  let saved = $state(false);
  let busy = $state(false);

  const edited = () => drafts.config !== drafts.loaded;

  async function load(evenIfEdited: boolean) {
    error = '';
    try {
      const { text, revision } = await getVersioned('/api/config');
      if (edited() && !evenIfEdited) return; // typed while it was loading
      drafts.config = drafts.loaded = text;
      drafts.revision = revision;
    } catch (e) {
      error = errorText(e, 'Could not load the config: ');
    }
  }

  async function save() {
    busy = true; error = ''; saved = false;
    const text = drafts.config ?? '';
    try {
      const result = await putText('/api/config', text, drafts.revision);
      drafts.loaded = text;
      if (result?.revision) drafts.revision = result.revision;
      saved = true;
      onsaved();
    } catch (e) {
      error = e instanceof ApiError && e.status === 409
        ? 'The setup was changed elsewhere (for example by Claude) since you opened it, so '
          + 'nothing was saved. Revert loads the current setup; copy your edits first if you '
          + 'want to keep them.'
        : errorText(e);
    } finally {
      busy = false;
    }
  }

  onMount(() => { if (!edited()) load(false); });
</script>

<p class="muted">The whole setup as YAML. Saving checks it first; if anything is wrong, nothing changes.</p>
<textarea bind:value={drafts.config} spellcheck="false" aria-label="Configuration (YAML)"
          oninput={() => (saved = false)}></textarea>
<div class="actions">
  <button class="primary" onclick={save} disabled={busy}>Save</button>
  <button onclick={() => load(true)} disabled={busy}>Revert</button>
  {#if saved}<span class="ok">Saved</span>{/if}
</div>
{#if error}<p class="error-box" role="alert" data-testid="config-error">{error}</p>{/if}

<style>
  textarea { width: 100%; min-height: 55vh; font-family: ui-monospace, Menlo, monospace; font-size: 13px; }
  .actions { display: flex; gap: 8px; align-items: center; margin: 8px 0; }
  .actions button { padding: 8px 18px; }
</style>
