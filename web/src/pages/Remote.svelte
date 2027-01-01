<script lang="ts">
  import { onMount } from 'svelte';
  import { errorText, get, post, Unauthorized, type RemoteDescription, type RemoteInfo,
           type RunResult } from '../lib/api';
  import type { ButtonEvent } from '../lib/hold';
  import { rememberedRemote } from '../lib/picture';
  import { orderedSender } from '../lib/sender';
  import { pollWhileVisible } from '../lib/poll';
  import { leave, server } from '../lib/shared.svelte';
  import ActivityChips from '../components/ActivityChips.svelte';
  import AlreadyRunning from '../components/AlreadyRunning.svelte';
  import CustomizeRemote from '../components/CustomizeRemote.svelte';
  import LoadStatus from '../components/LoadStatus.svelte';
  import PictureRemote from '../components/PictureRemote.svelte';
  import ScreenEntries from '../components/ScreenEntries.svelte';
  import Toast from '../components/Toast.svelte';
  import SimpleRemote from './SimpleRemote.svelte';

  let info = $state.raw<RemoteInfo | null>(null);
  let remotes = $state.raw<RemoteDescription[]>([]);
  let remotesAt: string | null = null; // the setup and the last load they were read with
  let drawings = $state.raw<Record<string, string>>({});
  let chosen = $state('simple');
  let mode = $state<'use' | 'customize'>('use'); // always starts with Use
  let busy = $state<string | null>(null); // activity being started
  let toast = $state<{ message: string; bad: boolean } | null>(null);
  let toastTimer: ReturnType<typeof setTimeout> | undefined;

  const remote = $derived(remotes.find((r) => r.id === chosen));

  function show(message: string, bad = false) {
    toast = { message, bad };
    clearTimeout(toastTimer);
    toastTimer = setTimeout(() => (toast = null), bad ? 5000 : 2500);
  }

  async function refresh() {
    try {
      const now = await get<RemoteInfo>('/api/remote');
      server.simulate = now.simulate;
      const at = `${now.revision} ${now.loaded_at}`;
      if (at !== remotesAt) {
        const first = remotesAt === null;
        remotes = (await get<{ remotes: RemoteDescription[] }>('/api/remotes')).remotes;
        remotesAt = at;
        if (first) await choose(rememberedRemote.get(remotes.map((r) => r.id)), false);
      }
      info = now;
    } catch (e) {
      if (!(e instanceof Unauthorized)) show('Server not reachable', true);
    }
  }

  async function choose(id: string, remember = true) {
    if (id !== 'simple' && !(id in drawings)) {
      drawings = { ...drawings, [id]: await get<string>(`/api/remotes/${id}/drawing`) };
    }
    chosen = id;
    if (remember) rememberedRemote.set(id);
  }

  async function run(action: () => Promise<RunResult | null>, okMessage?: string) {
    try {
      const r = await action();
      if (r && !r.ok) show(r.error ?? 'Failed', true);
      else if (r?.warnings?.length) show(r.warnings.join('. '), true);
      else if (okMessage) show(okMessage);
    } catch (e) {
      if (!(e instanceof Unauthorized)) show(errorText(e), true);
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
    if (event === 'hold') postButton(event, name).catch(() => {}); // the next one follows soon
    else run(() => postButton(event, name));
  }

  onMount(() => pollWhileVisible(() => { if (!busy) refresh(); }, 3000));
</script>

{#if info}
  {#if remotes.length}
    <div class="choice" role="radiogroup" aria-label="Show as">
      {#each [{ id: 'simple', name: 'Simple' }, ...remotes] as r (r.id)}
        <button role="radio" aria-checked={chosen === r.id}
                onclick={() => leave(() => { choose(r.id).catch((e) => show(errorText(e), true)); })}>{r.name}</button>
      {/each}
    </div>
  {/if}

  {#if remote}
    <div class="choice mode" role="radiogroup" aria-label="What a click does">
      <button role="radio" aria-checked={mode === 'use'} onclick={() => leave(() => (mode = 'use'))}>Use</button>
      <button role="radio" aria-checked={mode === 'customize'} onclick={() => (mode = 'customize')}>Customize</button>
    </div>
    {#key remote.id}
      <LoadStatus {remote} />
      {#if mode === 'use'}
        <PictureRemote {remote} svg={drawings[remote.id]} {info} {busy} {start} {send} {run} />
      {:else}
        <CustomizeRemote {remote} svg={drawings[remote.id]} {info} {refresh} />
      {/if}
    {/key}
  {:else}
    <ActivityChips {info} activities={info.activities} {busy} {start} />
    <ScreenEntries {info} {run} />
    <SimpleRemote {info} {run} {send} />
  {/if}
  {#if !remote || mode === 'use'}<AlreadyRunning {info} {run} {refresh} />{/if}
{:else}
  <p class="hint">Loading…</p>
{/if}

{#if toast}<Toast message={toast.message} bad={toast.bad} />{/if}

<style>
  .hint { color: var(--muted); text-align: center; }
  .choice { display: flex; gap: 4px; margin-bottom: 16px; padding: 4px; border-radius: 12px; background: var(--panel); }
  .mode { width: min(100%, 260px); margin-inline: auto; }
  .choice button { flex: 1; min-width: 0; overflow-wrap: anywhere; padding: 6px 4px; min-height: 40px; border-radius: 9px; font-size: 14px; color: var(--muted); background: transparent; }
  .choice button[aria-checked='true'] { background: var(--key-active); color: var(--text); }
</style>
