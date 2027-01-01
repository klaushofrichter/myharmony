<script lang="ts">
  // A picture of a remote whose keys open what they do. Nothing here sends a command.
  import { onMount, untrack } from 'svelte';
  import { errorText, get, type RemoteDescription, type RemoteInfo } from '../lib/api';
  import type { ActivityData, DeviceInfo, Origin } from '../lib/edit';
  import { pages } from '../lib/picture';
  import { guard, leave } from '../lib/shared.svelte';
  import ActivityListEditor from './ActivityListEditor.svelte';
  import ButtonEditor from './ButtonEditor.svelte';
  import EditorFrame from './EditorFrame.svelte';
  import RemotePicture from './RemotePicture.svelte';
  import RemoteScreen from './RemoteScreen.svelte';
  import ScreenEditor from './ScreenEditor.svelte';

  let { remote, svg, info, refresh }: {
    remote: RemoteDescription;
    svg: string;
    info: RemoteInfo;
    refresh: () => Promise<void>;
  } = $props();

  interface Loaded {
    activity: string;
    data: ActivityData;
    buttons: Record<string, Origin>;
    devices: DeviceInfo[];
    revision: string;
  }

  let activity = $state(untrack(() => info.current ?? info.activities[0]?.id ?? ''));
  let loaded = $state.raw<Loaded | null>(null);
  let selected = $state<string | null>(null); // a key, or 'screen' for names and screen entries
  let page = $state(0);
  let edition = $state(0); // counts saves: each one starts a new editor
  let error = $state('');
  let listRevision = $state(untrack(() => info.revision)); // the setup that the list editor started from

  async function load() {
    const id = activity;
    if (!id) { loaded = null; guard.dirty = false; return; } // only the remote's list of activities
    try {
      const [one, buttons, devices] = await Promise.all([
        get<{ activity: ActivityData; revision: string }>(`/api/activities/${id}`),
        get<{ buttons: Record<string, Origin>; revision: string }>(`/api/activities/${id}/buttons`),
        get<{ devices: DeviceInfo[]; revision: string }>('/api/devices')]);
      if (id !== activity) return;
      if (new Set([one.revision, buttons.revision, devices.revision]).size > 1) return load();
      error = '';
      // Already shown: loading it again must not touch what is being edited.
      if (loaded?.activity === id && loaded.revision === one.revision) return;
      loaded = { activity: id, data: one.activity, buttons: buttons.buttons, devices: devices.devices,
                 revision: one.revision };
      guard.dirty = false;
    } catch (e) { error = errorText(e); }
  }

  async function saved() {
    guard.dirty = false;
    await refresh();
    listRevision = info.revision;
    await load();
    edition += 1;
  }

  const gone = $derived(activity !== '' && !info.activities.some((a) => a.id === activity));

  function discard() {
    guard.dirty = false;
    activity = info.activities[0]?.id ?? '';
    page = 0;
    load();
  }

  // The setup changed elsewhere: show it, unless that would replace what is being edited.
  const revision = $derived(info.revision);
  $effect(() => {
    void revision;
    untrack(() => {
      if (guard.dirty) return;
      listRevision = revision;
      if (gone) activity = info.activities[0]?.id ?? '';
      if (revision !== loaded?.revision) load();
    });
  });
  onMount(() => () => { guard.dirty = false; });

  const button = $derived(remote.buttons.find((b) => b.key === selected));
  const fixed = $derived(remote.fixed.find((f) => f.key === selected));

  const listed = $derived(remote.activities.flatMap((id) => info.activities.find((a) => a.id === id) ?? []));
  const entries = $derived(activity ? loaded?.data.screen.map((e) => e.label) ?? []
                                    : listed.map((a) => a.short_name ?? a.name));
  const all = $derived(remote.screen ? pages(entries, remote.screen) : [[]]);
  const shown = $derived(Math.min(page, all.length - 1));

  function select(key: string) {
    const does = remote.fixed.find((f) => f.key === key)?.does;
    if (does === 'page-back') page = Math.max(0, shown - 1);
    else if (does === 'page-next') page = Math.min(all.length - 1, shown + 1);
    else {
      if (remote.screen?.keys.includes(key)) key = 'screen';
      if (key !== selected) leave(() => { selected = key; });
    }
  }

  function change(id: string) { leave(() => { activity = id; page = 0; load(); }); }

  const title = (key: string) => {
    const b = remote.buttons.find((x) => x.key === key);
    return b ? loaded?.buttons[b.function]?.does ?? 'does nothing' : '';
  };
</script>

{#snippet lcd()}
  {#if remote.screen}
    <RemoteScreen screen={remote.screen}
                  heading={activity ? loaded?.data.short_name ?? loaded?.data.name ?? '' : 'Choose an activity'}
                  entries={all[shown]} page={shown} pageCount={all.length} open={() => select('screen')} />
  {/if}
{/snippet}

<div class="customize">
  <div class="side">
    <label>Activity
      <select aria-label="Activity" value={activity} onchange={(e) => { const id = e.currentTarget.value; e.currentTarget.value = activity; change(id); }}>
        {#each info.activities as a (a.id)}<option value={a.id}>{a.name}</option>{/each}
        <option value="">None: which ones the remote has</option>
      </select>
    </label>
    {#if activity}
      <button class="names" onclick={() => select('screen')}>{remote.screen ? 'Name and screen' : 'Name'}</button>
    {/if}
    <div class="panel">
      {#if gone && guard.dirty}
        <div class="error-box" role="alert">
          This activity was deleted elsewhere. What you changed cannot be saved.
          <button onclick={discard}>Discard my changes</button>
        </div>
      {/if}
      {#if error}<p class="error-box" role="alert">{error}</p>{/if}
      {#if !activity}
        {#key `${edition} ${listRevision}`}
          <ActivityListEditor {remote} activities={info.activities} revision={listRevision}
                              onsaved={saved} reload={saved} />
        {/key}
      {:else if loaded && loaded.activity !== activity}
        <p class="muted">Loading…</p>
      {:else if loaded && selected === 'screen'}
        {#key `${edition} ${loaded.activity} ${loaded.revision}`}
          <ScreenEditor activity={loaded.activity} data={loaded.data} devices={loaded.devices} screen={remote.screen}
                        revision={loaded.revision} infraredOnly={remote.loader ? remote.name : null}
                        onsaved={saved} reload={saved} />
        {/key}
      {:else if loaded && button}
        {#key `${edition} ${loaded.activity} ${button.function} ${loaded.revision}`}
          <ButtonEditor name={button.function} label={button.label} activity={loaded.activity} own={loaded.data.buttons}
                        origin={loaded.buttons[button.function]} devices={loaded.devices} activities={info.activities}
                        revision={loaded.revision} infraredOnly={remote.loader ? remote.name : null}
                        onsaved={saved} reload={saved} />
        {/key}
      {:else if fixed}
        <EditorFrame title={fixed.label} reload={load}>
          <p>This key cannot be changed.</p>
        </EditorFrame>
      {:else}
        <p class="muted">Click a key to see and change what it does. Nothing is sent to your devices here.</p>
      {/if}
    </div>
  </div>
  <RemotePicture {remote} {svg} enabled={() => true} repeats={() => false} {title} {selected}
                 send={(_, key) => select(key)} children={remote.screen ? lcd : undefined} />
</div>

<style>
  .customize { display: grid; gap: 16px; }
  label { display: flex; gap: 8px; align-items: center; color: var(--muted); font-size: 14px; margin-bottom: 12px; }
  select { flex: 1; min-width: 0; }
  .names { padding: 6px 14px; min-height: 38px; font-size: 14px; margin-bottom: 12px; }
  @media (min-width: 700px) {
    .customize { grid-template-columns: 1fr 1fr; align-items: start; }
    .side { position: sticky; top: 12px; }
  }
  /* On a phone the picture is taller than the screen: the editor stays at the bottom. */
  @media (max-width: 699px) {
    .customize { display: flex; flex-direction: column; }
    .panel { position: sticky; bottom: 0; }
    .side { display: contents; }
    label, .names { order: 0; margin: 0; }
    .customize :global(.picture) { order: 1; }
    .panel { order: 2; z-index: 2; padding-bottom: 8px; background: var(--bg); box-shadow: 0 -12px 18px var(--bg); max-height: 60vh; overflow: auto; }
  }
</style>
