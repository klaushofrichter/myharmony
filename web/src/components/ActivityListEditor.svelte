<script lang="ts">
  // Which activities a remote has, and in which order.
  import { write, type RemoteDescription } from '../lib/api';
  import { guard } from '../lib/shared.svelte';
  import EditorFrame from './EditorFrame.svelte';

  let { remote, activities, revision, onsaved, reload }: {
    remote: RemoteDescription;
    activities: { id: string; name: string }[];
    revision: string;
    onsaved: () => Promise<void>;
    reload: () => Promise<void>;
  } = $props();

  // svelte-ignore state_referenced_locally
  const before = remote.activities; // a new editor is made after every change of the setup
  let chosen = $state.raw(before);
  $effect(() => { guard.dirty = chosen !== before; });
  const others = $derived(activities.filter((a) => !chosen.includes(a.id)));
  const nameOf = (id: string) => activities.find((a) => a.id === id)?.name ?? id;

  function up(i: number) {
    const next = [...chosen];
    [next[i - 1], next[i]] = [next[i], next[i - 1]];
    chosen = next;
  }

  async function save(list: string[] | null) {
    await write('PATCH', `/api/remotes/${remote.id}`, revision, { activities: list });
    await onsaved();
  }
</script>

<EditorFrame title="Activities on the {remote.name}" canSave={chosen !== before} save={() => save(chosen)} {reload}>
  <ol>
    {#each chosen as id, i (id)}
      <li>{nameOf(id)}
        <span>
          {#if i > 0}<button aria-label="Move {nameOf(id)} up" onclick={() => up(i)}>↑</button>{/if}
          <button aria-label="Remove {nameOf(id)}" onclick={() => (chosen = chosen.filter((x) => x !== id))}>×</button>
        </span>
      </li>
    {/each}
  </ol>
  {#each others as a (a.id)}
    <button class="other" onclick={() => (chosen = [...chosen, a.id])}>Add {a.name}</button>
  {/each}
  {#snippet more(act: (job: () => Promise<void>) => void)}
    <button title="Also those you add later" onclick={() => act(() => save(null))}>Use all activities</button>
  {/snippet}
</EditorFrame>

<style>
  ol { margin: 0 0 8px; padding: 0; list-style: none; display: grid; gap: 4px; }
  li { display: flex; align-items: center; justify-content: space-between; min-height: 40px; }
  li span { display: flex; gap: 4px; }
  li button { min-width: 36px; min-height: 36px; border-radius: 9px; }
  .other { display: block; padding: 6px 12px; min-height: 38px; margin-bottom: 6px; font-size: 14px; color: var(--muted); }
</style>
