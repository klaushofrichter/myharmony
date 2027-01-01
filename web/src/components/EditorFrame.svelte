<script lang="ts">
  // Title, Save, and what to do when the setup was changed by someone else meanwhile.
  import type { Snippet } from 'svelte';
  import { ApiError, errorText } from '../lib/api';

  let { title, canSave = false, save, reload, children, more }: {
    title: string;
    canSave?: boolean;
    save?: () => Promise<void>;
    reload: () => Promise<void>;
    children: Snippet;
    more?: Snippet<[(job: () => Promise<void>) => void]>;
  } = $props();

  let busy = $state(false);
  let error = $state('');
  let conflict = $state(false);

  async function act(job: () => Promise<void>) {
    busy = true; error = ''; conflict = false;
    try { await job(); } catch (e) {
      conflict = e instanceof ApiError && e.status === 409;
      error = conflict ? 'The setup was changed elsewhere, so nothing was saved.' : errorText(e);
    } finally { busy = false; }
  }
</script>

<section class="editor" data-testid="editor" aria-label="Edit {title}">
  <h2>{title}</h2>
  {@render children()}
  <div class="actions">
    {#if save}<button class="primary" disabled={!canSave || busy} onclick={() => act(save)}>Save</button>{/if}
    {#if !busy}{@render more?.(act)}{/if}
  </div>
  {#if error}
    <div class="error-box" role="alert">
      {error}
      {#if conflict}<button onclick={() => act(reload)}>Load the new version</button>{/if}
    </div>
  {/if}
</section>

<style>
  .editor { background: var(--panel); border-radius: var(--radius); padding: 14px; }
  h2 { font-size: 16px; margin: 0 0 8px; }
  .actions { display: flex; flex-wrap: wrap; gap: 8px; margin-top: 14px; }
  .actions :global(button) { padding: 8px 16px; font-size: 14px; }
  .error-box { margin-top: 12px; }
  .error-box button { display: block; margin-top: 8px; padding: 6px 12px; }
</style>
