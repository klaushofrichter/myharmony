<script lang="ts">
  // An activity's names, and its entries on a remote's screen.
  import { write, type ScreenInfo } from '../lib/api';
  import { appOnly, complete, type ActivityData, type DeviceInfo } from '../lib/edit';
  import { MAX_LABEL } from '../lib/picture';
  import { guard } from '../lib/shared.svelte';
  import Counter from './Counter.svelte';
  import EditorFrame from './EditorFrame.svelte';
  import StepsEditor from './StepsEditor.svelte';

  let { activity, data, devices, screen, revision, infraredOnly, onsaved, reload }: {
    activity: string;
    data: ActivityData;
    devices: DeviceInfo[];
    screen: ScreenInfo | null;
    revision: string;
    infraredOnly: string | null;
    onsaved: () => Promise<void>;
    reload: () => Promise<void>;
  } = $props();

  // The parent makes a new editor for another activity or setup, so these start there.
  // svelte-ignore state_referenced_locally
  let name = $state(data.name);
  // svelte-ignore state_referenced_locally
  let short = $state(data.short_name ?? '');
  // svelte-ignore state_referenced_locally
  let entries = $state.raw(data.screen);

  const dirty = $derived(name !== data.name || short !== (data.short_name ?? '') || entries !== data.screen);
  $effect(() => { guard.dirty = dirty; });
  const good = $derived(name.trim() !== '' && entries.every((e) => e.label.trim() !== '' && complete(e.steps)));

  type Entry = ActivityData['screen'][number];
  const change = (i: number, part: Partial<Entry>) => {
    entries = entries.map((e, n) => (n === i ? { ...e, ...part } : e));
  };
  const remove = (i: number) => { entries = entries.filter((_, n) => n !== i); };
  function up(i: number) {
    const next = [...entries];
    [next[i - 1], next[i]] = [next[i], next[i - 1]];
    entries = next;
  }

  async function save() {
    await write('PATCH', `/api/activities/${activity}`, revision,
                { name: name.trim(), short_name: short.trim() || null, screen: entries });
    await onsaved();
  }
</script>

<EditorFrame title={screen ? 'Name and screen' : 'Name'} canSave={dirty && good} {save} {reload}>
  <label>Name <input aria-label="Name" bind:value={name} /></label>
  <label>Short name <input aria-label="Short name" bind:value={short} maxlength={MAX_LABEL} placeholder={name} />
    <Counter text={short || name} {screen} /></label>

  {#if screen}
    <h3>While this activity runs, the screen shows</h3>
    {#each entries as entry, i (i)}
      <div class="entry" role="group" aria-label="Entry {i + 1}">
        <div class="head">
          <input aria-label="Label" value={entry.label} maxlength={MAX_LABEL} placeholder="Label"
                 oninput={(e) => change(i, { label: e.currentTarget.value })} />
          <Counter text={entry.label} {screen} />
          {#if i > 0}<button aria-label="Move entry {i + 1} up" onclick={() => up(i)}>↑</button>{/if}
          <button aria-label="Remove entry {i + 1}" onclick={() => remove(i)}>×</button>
        </div>
        <StepsEditor steps={entry.steps} {devices} onchange={(steps) => change(i, { steps })} />
        {#if infraredOnly && complete(entry.steps) && appOnly(entry.steps, devices)}
          <p class="muted">Only in this app: the {infraredOnly} cannot send all of it.</p>
        {/if}
      </div>
    {:else}
      <p class="muted">Nothing yet.</p>
    {/each}
    <button class="add" onclick={() => (entries = [...entries, { label: '', steps: [] }])}>Add an entry</button>
  {/if}
</EditorFrame>

<style>
  label { display: grid; grid-template-columns: 84px minmax(0, 1fr); gap: 4px 8px; align-items: center; margin-bottom: 8px; font-size: 14px; color: var(--muted); }
  label :global(.counter) { grid-column: 2; }
  input { min-width: 0; width: 100%; }
  h3 { font-size: 13px; color: var(--muted); margin: 14px 0 8px; font-weight: 600; }
  .entry { border: 1px solid var(--key-active); border-radius: 12px; padding: 10px; margin-bottom: 8px; }
  .head { display: flex; gap: 6px; align-items: center; margin-bottom: 8px; }
  .head input { flex: 1; }
  .head button { min-width: 36px; min-height: 36px; border-radius: 9px; }
  .head :global(.counter) { white-space: nowrap; }
  p { margin: 0 0 8px; }
  .add { padding: 6px 12px; min-height: 38px; font-size: 14px; }
</style>
