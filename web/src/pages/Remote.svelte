<script lang="ts">
  import { onMount } from 'svelte';
  import { get, post, Unauthorized, type RemoteInfo, type RunResult } from '../lib/api';
  import { holdable } from '../lib/actions';
  import type { ButtonEvent } from '../lib/hold';
  import { orderedSender } from '../lib/sender';
  import { server } from '../lib/shared.svelte';
  import { CHANNEL, DPAD, NAV_ROW, TRANSPORT, VOLUME, extras, label } from '../lib/layout';
  import Toast from '../components/Toast.svelte';

  let info = $state<RemoteInfo | null>(null);
  let busy = $state<string | null>(null); // activity being started
  let toast = $state<{ message: string; bad: boolean } | null>(null);
  let toastTimer: ReturnType<typeof setTimeout> | undefined;

  function show(message: string, bad = false) {
    toast = { message, bad };
    clearTimeout(toastTimer);
    toastTimer = setTimeout(() => (toast = null), bad ? 5000 : 2500);
  }

  async function refresh() {
    try {
      info = await get<RemoteInfo>('/api/remote');
      server.simulate = info.simulate;
    } catch (e) {
      if (!(e instanceof Unauthorized)) show('Server not reachable', true);
    }
  }

  async function run(action: () => Promise<RunResult>, okMessage?: string) {
    try {
      const r = await action();
      if (!r.ok) show(r.error ?? 'Failed', true);
      else if (okMessage) show(okMessage);
    } catch (e) {
      if (!(e instanceof Unauthorized)) show(String(e instanceof Error ? e.message : e), true);
    }
  }

  async function start(id: string) {
    busy = id;
    await run(() => post<RunResult>(`/api/activities/${id}/start`));
    busy = null;
    await refresh();
  }

  const postButton = orderedSender((event: ButtonEvent, name: string) =>
    post<RunResult>(`/api/buttons/${name}`, { event }));

  function send(event: ButtonEvent, name: string) {
    run(() => postButton(event, name));
  }

  const can = (name: string) => !!info?.buttons[name];
  const repeats = (name: string) => info?.buttons[name]?.repeats ?? false;
  const title = (name: string) => info?.buttons[name]?.does ?? 'does nothing in this activity';

  onMount(() => {
    refresh();
    const timer = setInterval(() => {
      if (document.visibilityState === 'visible' && !busy) refresh();
    }, 3000);
    const onVisible = () => { if (document.visibilityState === 'visible') refresh(); };
    document.addEventListener('visibilitychange', onVisible);
    return () => { clearInterval(timer); document.removeEventListener('visibilitychange', onVisible); };
  });
</script>

{#snippet key(name: string, cls = '')}
  <button class="key {cls}" disabled={!can(name)} title={title(name)} aria-label={name}
          data-button={name} use:holdable={{ name, repeats: repeats(name), send }}>
    {label(name)}
  </button>
{/snippet}

{#if info}
  <section class="activities" aria-label="Activities">
    {#each info.activities as a (a.id)}
      <button class="chip" class:current={info.current === a.id} aria-pressed={info.current === a.id}
              disabled={busy !== null} onclick={() => start(a.id)}>
        {busy === a.id ? 'Starting…' : a.name}
      </button>
    {/each}
    <button class="chip off" class:current={info.current === null} disabled={busy !== null}
            onclick={() => start('off')}>
      {busy === 'off' ? 'Turning off…' : 'Off'}
    </button>
  </section>

  {#if info.activities.length === 0}
    <p class="hint">No activities yet. Add them in Setup.</p>
  {/if}

  <section class="pad" aria-label="Navigation">
    <div class="dpad">
      {@render key(DPAD.up, 'up')}
      {@render key(DPAD.left, 'left')}
      {@render key(DPAD.select, 'select')}
      {@render key(DPAD.right, 'right')}
      {@render key(DPAD.down, 'down')}
    </div>
    <div class="row">
      {#each NAV_ROW as name (name)}{@render key(name)}{/each}
    </div>
  </section>

  <section class="rockers" aria-label="Volume and channel">
    <div class="rocker">{#each VOLUME as name (name)}{@render key(name)}{/each}</div>
    <div class="rocker">{#each CHANNEL as name (name)}{@render key(name)}{/each}</div>
  </section>

  <section class="row transport" aria-label="Playback">
    {#each TRANSPORT as name (name)}{@render key(name, 'small')}{/each}
  </section>

  {#if extras(info.buttons).length}
    <section aria-label="More buttons">
      <h2>More</h2>
      <div class="more">
        {#each extras(info.buttons) as name (name)}{@render key(name, `small ${name.toLowerCase()}`)}{/each}
      </div>
    </section>
  {/if}

  <section class="help">
    <button onclick={() => run(() => post<RunResult>('/api/fix'), 'Resent inputs and power')}>
      Help: something is not right
    </button>
  </section>
{:else}
  <p class="hint">Loading…</p>
{/if}

{#if toast}<Toast message={toast.message} bad={toast.bad} />{/if}

<style>
  section { margin-bottom: 18px; }
  h2 { font-size: 13px; color: var(--muted); font-weight: 600; margin: 0 0 8px; text-transform: uppercase; }
  .hint { color: var(--muted); text-align: center; }

  .activities { display: grid; grid-template-columns: 1fr 1fr; gap: 8px; }
  .chip { padding: 12px 10px; font-size: 15px; text-align: center; }
  .chip.current { background: var(--accent); color: white; }
  .chip.off.current { background: var(--key-active); }
  .chip.off:not(.current) { color: #ff9b9e; }

  .dpad {
    display: grid;
    grid-template-columns: repeat(3, 72px);
    grid-template-rows: repeat(3, 72px);
    gap: 8px;
    justify-content: center;
    margin-bottom: 12px;
  }
  .dpad :global(.up) { grid-area: 1 / 2; }
  .dpad :global(.left) { grid-area: 2 / 1; }
  .dpad :global(.select) { grid-area: 2 / 2; border-radius: 50%; font-weight: 700; }
  .dpad :global(.right) { grid-area: 2 / 3; }
  .dpad :global(.down) { grid-area: 3 / 2; }
  .dpad :global(.key) { font-size: 22px; }

  .row { display: flex; gap: 8px; justify-content: center; }
  .row :global(.key) { flex: 1; max-width: 110px; padding: 10px; }

  .rockers { display: flex; gap: 16px; justify-content: center; }
  .rocker { display: flex; flex-direction: column; gap: 6px; width: 110px; }
  .rocker :global(.key) { padding: 12px; }

  .transport :global(.key) { font-size: 18px; max-width: 56px; padding: 8px 0; }

  .more { display: grid; grid-template-columns: repeat(4, 1fr); gap: 8px; }
  .more :global(.key) { padding: 10px 4px; font-size: 14px; }
  .more :global(.red) { box-shadow: inset 0 -4px 0 #e5484d; }
  .more :global(.green) { box-shadow: inset 0 -4px 0 #30a46c; }
  .more :global(.yellow) { box-shadow: inset 0 -4px 0 #f5d90a; }
  .more :global(.blue) { box-shadow: inset 0 -4px 0 #4f8cff; }

  .help { text-align: center; }
  .help button { padding: 10px 16px; color: var(--muted); background: transparent; border: 1px solid var(--key); }
</style>
