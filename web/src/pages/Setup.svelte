<script lang="ts">
  import CheckReport from '../components/CheckReport.svelte';
  import ConfigEditor from '../components/ConfigEditor.svelte';
  import HarmonyImport from '../components/HarmonyImport.svelte';
  import SendLog from '../components/SendLog.svelte';
  import { drafts } from '../lib/shared.svelte';

  const TABS = ['Check', 'Config', 'Import', 'Log'] as const;
  type Tab = (typeof TABS)[number];
  let tab = $state<Tab>('Check');
  let reloadKey = $state(0);
  const changed = () => { reloadKey += 1; };
  const imported = () => { drafts.config = drafts.loaded = null; changed(); }; // the editor shows the new config
</script>

<div class="tabs" role="tablist">
  {#each TABS as t (t)}
    <button role="tab" aria-selected={tab === t} class:active={tab === t} onclick={() => (tab = t)}>{t}</button>
  {/each}
</div>

<section>
  {#if tab === 'Check'}
    <CheckReport {reloadKey} />
  {:else if tab === 'Config'}
    <ConfigEditor onsaved={changed} />
  {:else if tab === 'Import'}
    <HarmonyImport onapplied={imported} />
  {:else}
    <SendLog />
  {/if}
</section>

<style>
  .tabs { display: flex; gap: 6px; margin-bottom: 14px; }
  .tabs button { flex: 1; padding: 8px 4px; font-size: 14px; background: transparent; border: 1px solid var(--key); }
  .tabs button.active { background: var(--key); }
</style>
