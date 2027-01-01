<script lang="ts">
  import { onMount } from 'svelte';
  import { get, onUnauthorized, Unauthorized, type RemoteInfo } from './lib/api';
  import { route } from './lib/router.svelte';
  import { guard, leave, server } from './lib/shared.svelte';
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

  function go(e: MouseEvent, hash: string) {
    if (!guard.dirty) return;
    e.preventDefault();
    leave(() => { location.hash = hash; });
  }

  function discard() {
    const next = guard.next;
    guard.dirty = false;
    guard.next = null;
    next?.();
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
    {#each [['remote', 'Remote'], ['setup', 'Setup']] as [page, name] (page)}
      <a href="#/{page}" class:active={route.page === page} onclick={(e) => go(e, `#/${page}`)}>{name}</a>
    {/each}
  </nav>
  <main>
    {#if route.page === 'remote'}
      <Remote />
    {:else}
      <Setup />
    {/if}
  </main>
  {#if guard.next}
    <div class="ask" role="alertdialog" aria-label="Unsaved changes">
      <span>Your changes are not saved.</span>
      <button onclick={() => (guard.next = null)}>Keep editing</button>
      <button class="danger" onclick={discard}>Discard</button>
    </div>
  {/if}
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
  .ask {
    position: fixed; left: 50%; bottom: calc(16px + env(safe-area-inset-bottom)); transform: translateX(-50%); z-index: 20;
    display: flex; flex-wrap: wrap; gap: 8px; align-items: center; width: max-content; max-width: 94vw;
    padding: 12px 14px; border-radius: 12px; background: var(--panel); border: 1px solid var(--warn);
  }
  .ask button { padding: 6px 14px; }
  .ask .danger { color: #ff9b9e; }
  main { padding: 12px; max-width: 720px; margin: 0 auto; }
</style>
