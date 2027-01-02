<script lang="ts">
  import { appOnly, complete, inWords, MAX_WAIT_MS, movedUp, type DeviceInfo, type Step } from '../lib/edit';

  let { steps, devices, infraredOnly, onchange }: {
    steps: Step[];
    devices: DeviceInfo[];
    infraredOnly: string | null; // the name of a remote that is loaded, and has only infrared
    onchange: (steps: Step[]) => void;
  } = $props();

  const replace = (i: number, step: Step) => onchange(steps.map((s, n) => (n === i ? step : s)));
  const remove = (i: number) => onchange(steps.filter((_, n) => n !== i));

  function addCommand() {
    const last = steps.findLast((s) => s.kind === 'command');
    onchange([...steps, { kind: 'command', device: last?.device ?? devices[0]?.id ?? '', command: '' }]);
  }
</script>

<ol>
  {#each steps as step, i (i)}
    <li>
      {#if step.kind === 'command'}
        <select aria-label="Device of step {i + 1}" value={step.device}
                onchange={(e) => replace(i, { kind: 'command', device: e.currentTarget.value, command: '' })}>
          {#each devices as d (d.id)}<option value={d.id}>{d.name}</option>{/each}
        </select>
        <select aria-label="Command of step {i + 1}" value={step.command}
                onchange={(e) => replace(i, { ...step, command: e.currentTarget.value })}>
          <option value="" disabled>Choose…</option>
          {#each devices.find((d) => d.id === step.device)?.commands ?? [] as c (c)}<option>{c}</option>{/each}
        </select>
        {#if step.hold_ms}<span>held {step.hold_ms / 1000} s</span>{/if}
        {#if (step.repeat ?? 1) > 1}<span>×{step.repeat}</span>{/if}
      {:else if step.kind === 'delay'}
        <label>Wait <input type="number" min="0" max={MAX_WAIT_MS / 1000} step="0.1" aria-label="Seconds of step {i + 1}"
                           value={step.delay_ms / 1000}
                           oninput={(e) => replace(i, { kind: 'delay', delay_ms: Math.round(e.currentTarget.valueAsNumber * 1000) })} /> s{#if step.delay_ms > MAX_WAIT_MS}, at most {MAX_WAIT_MS / 1000}{/if}</label>
      {:else}
        <span class="wide">{inWords([step], devices)}</span>
      {/if}
      <span class="tools">
        {#if i > 0}<button aria-label="Move step {i + 1} up" onclick={() => onchange(movedUp(steps, i))}>↑</button>{/if}
        <button aria-label="Remove step {i + 1}" onclick={() => remove(i)}>×</button>
      </span>
    </li>
  {/each}
</ol>
<div class="add">
  <button onclick={addCommand} disabled={!devices.length}>Add a command</button>
  <button onclick={() => onchange([...steps, { kind: 'delay', delay_ms: 500 }])}>Add a wait</button>
</div>
{#if infraredOnly && complete(steps) && appOnly(steps, devices)}
  <p class="muted">Only in this app: the {infraredOnly} cannot send all of it.</p>
{/if}

<style>
  p { margin: 0 0 8px; }
  ol { list-style: none; margin: 0 0 8px; padding: 0; display: grid; grid-template-columns: minmax(0, 1fr); gap: 6px; }
  li { display: flex; gap: 6px; align-items: center; }
  select { flex: 1 1 0; min-width: 0; }
  input { width: 90px; }
  .wide { flex: 1; }
  .tools { display: flex; gap: 4px; margin-left: auto; }
  .tools button { min-width: 36px; min-height: 36px; border-radius: 9px; }
  .add { display: flex; gap: 8px; margin-bottom: 8px; }
  .add button { padding: 6px 12px; min-height: 38px; font-size: 14px; }
</style>
