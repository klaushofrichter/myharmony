<script lang="ts">
  // Whether a remote that is loaded by USB has the setup shown here. The page cannot load it.
  import type { RemoteDescription } from '../lib/api';

  let { remote }: { remote: RemoteDescription } = $props();
  const load = $derived(remote.load);
  const command = $derived(`tools/load-remote ${remote.id}`);
  const when = $derived(load?.at ? new Date(load.at).toLocaleString([], { dateStyle: 'medium', timeStyle: 'short' }) : '');
  let copied = $state(false);

  async function copy() {
    await navigator.clipboard.writeText(command);
    copied = true;
    setTimeout(() => (copied = false), 2000);
  }
</script>

{#if load}
  <section aria-label="On the real remote" class:due={load.status !== 'current'}>
    {#if load.status === 'current'}
      <p>The {remote.name} is up to date (loaded {when}).</p>
    {:else}
      <p>
        {#if load.status === 'never'}This setup is not on the {remote.name} yet.
        {:else if load.status === 'changed'}Not on the {remote.name} yet: {load.differs.join(', ')}
        {:else}It is not known which setup is on the {remote.name}.{/if}
      </p>
      <details>
        <summary>How to load it</summary>
        <p>Connect it to the Mac by USB. Then ask Claude to “load my {remote.name}”, or run this in the myharmony folder:</p>
        <code>{command}</code>
        <!-- browsers only allow copying on https and on this computer -->
        {#if navigator.clipboard}<button onclick={copy}>{copied ? 'Copied' : 'Copy'}</button>{/if}
      </details>
    {/if}
  </section>
{/if}

<style>
  section { max-width: 420px; margin: 0 auto 14px; font-size: 13px; color: var(--muted); text-align: center; }
  .due > p { color: var(--warn); }
  p { margin: 0 0 4px; }
  summary { cursor: pointer; padding: 4px; }
  code { user-select: all; -webkit-user-select: all; padding: 4px 8px; border-radius: 6px; background: var(--panel); color: var(--text); }
  button { padding: 4px 10px; min-height: 32px; font-size: 13px; }
</style>
