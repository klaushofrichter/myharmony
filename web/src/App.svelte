<script lang="ts">
  import { onMount } from 'svelte';
  import { get, onUnauthorized, Unauthorized, type RemoteInfo } from './lib/api';
  import { route } from './lib/router.svelte';
  import { server } from './lib/shared.svelte';
  import Login from './pages/Login.svelte';
  import Remote from './pages/Remote.svelte';
  import Setup from './pages/Setup.svelte';

  // unknown until the first answer, so the login screen never flashes for a logged-in user
  let status = $state<'checking' | 'login' | 'ok'>('checking');

  async function probe() {
    try {
      const info = await get<RemoteInfo>('/api/remote');
      server.simulate = info.simulate;
      status = 'ok';
    } catch (e) {
      if (!(e instanceof Unauthorized)) status = 'ok'; // server trouble: pages show it
    }
  }

  onMount(() => {
    const off = onUnauthorized(() => { status = 'login'; });
    probe();
    return off;
  });
</script>

{#if status === 'login'}
  <Login onsuccess={probe} />
{:else if status === 'ok'}
  {#if server.simulate}
    <div class="banner" data-testid="simulation-banner">Simulation: nothing is sent to devices</div>
  {/if}
  <nav class="tabs">
    <a href="#/remote" class:active={route.page === 'remote'}>Remote</a>
    <a href="#/setup" class:active={route.page === 'setup'}>Setup</a>
  </nav>
  <main>
    {#if route.page === 'remote'}
      <Remote />
    {:else}
      <Setup />
    {/if}
  </main>
{/if}

<style>
  .tabs {
    display: flex;
    gap: 4px;
    padding: 8px 12px 0;
  }
  .tabs a {
    flex: 1;
    text-align: center;
    padding: 8px;
    border-radius: 10px;
    color: var(--muted);
    text-decoration: none;
  }
  .tabs a.active { background: var(--panel); color: var(--text); }
  main { padding: 12px; max-width: 720px; margin: 0 auto; }
</style>
