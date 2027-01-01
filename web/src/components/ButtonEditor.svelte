<script lang="ts">
  // What one key does: in the chosen activity, or the same in every activity.
  import { write } from '../lib/api';
  import { appOnly, complete, inWords, withButton, type DeviceInfo, type Origin, type Step } from '../lib/edit';
  import { guard } from '../lib/shared.svelte';
  import EditorFrame from './EditorFrame.svelte';
  import StepsEditor from './StepsEditor.svelte';

  let { name, label, activity, own, origin, devices, activities, revision, infraredOnly, onsaved, reload }: {
    name: string; // the function, such as "Menu"
    label: string;
    activity: string;
    own: Record<string, Step[]>;
    origin: Origin;
    devices: DeviceInfo[];
    activities: { id: string; name: string }[];
    revision: string;
    infraredOnly: string | null; // the name of a remote that is loaded, and has only infrared
    onsaved: () => Promise<void>;
    reload: () => Promise<void>;
  } = $props();

  // The parent makes a new editor for another key, activity or setup, so these start there.
  // svelte-ignore state_referenced_locally
  const before = origin.source === 'global' ? own[name] ?? origin.default : origin.steps;
  // svelte-ignore state_referenced_locally
  const everywhere = origin.target ?? '';
  let steps = $state.raw<Step[]>(before);
  let target = $state(everywhere);
  const changedSteps = $derived(steps !== before);
  const dirty = $derived(changedSteps || target !== everywhere);
  $effect(() => { guard.dirty = dirty; });

  async function save(rev: string) {
    if (target !== everywhere) {
      const path = `/api/global-buttons/${name}`;
      const r = target ? await write('PUT', path, rev, { target }) : await write('DELETE', path, rev);
      rev = r.revision;
    }
    if (changedSteps && !target) {
      await write('PATCH', `/api/activities/${activity}`, rev, { buttons: withButton(own, name, steps) });
    }
    await onsaved();
  }

  async function reset() {
    await write('PATCH', `/api/activities/${activity}`, revision, { buttons: withButton(own, name, null) });
    await onsaved();
  }

  const why = $derived(origin.source === 'own' ? 'set for this activity'
    : origin.source === 'role' ? `from the role “${origin.role}”`
    : origin.source === 'global' ? 'the same in every activity' : '');
</script>

<EditorFrame title={label} canSave={dirty && (target !== '' || complete(steps))} save={() => save(revision)}
             {reload}>
  <p>{origin.does || 'Does nothing'} {#if why}<span class="muted">({why})</span>{/if}</p>
  {#if !target}
    <StepsEditor {steps} {devices} onchange={(next) => (steps = next)} />
    {#if infraredOnly && complete(steps) && appOnly(steps, devices)}
      <p class="muted">Only in this app: the {infraredOnly} cannot send all of it.</p>
    {/if}
  {/if}
  <label class="every">In every activity
    <select bind:value={target}>
      <option value="">nothing special</option>
      <option value="off">turn everything off</option>
      {#each activities as a (a.id)}<option value={a.id}>start {a.name}</option>{/each}
    </select>
  </label>
  {#snippet more(act: (job: () => Promise<void>) => void)}
    {#if origin.source === 'own'}
      <button onclick={() => act(reset)}>Reset to default: {inWords(origin.default, devices)}</button>
    {/if}
  {/snippet}
</EditorFrame>

<style>
  p { margin: 0 0 10px; }
  .every { display: flex; gap: 8px; align-items: center; margin-top: 12px; font-size: 14px; color: var(--muted); }
  select { flex: 1; min-width: 0; }
</style>
