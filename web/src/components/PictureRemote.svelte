<script lang="ts">
  // A picture of a remote that works as one: what each key and screen entry does right now.
  import { post, type RemoteDescription, type RemoteInfo, type RunResult } from '../lib/api';
  import type { ButtonEvent } from '../lib/hold';
  import { pages } from '../lib/picture';
  import ActivityChips from './ActivityChips.svelte';
  import RemotePicture from './RemotePicture.svelte';
  import RemoteScreen from './RemoteScreen.svelte';
  import ScreenEntries from './ScreenEntries.svelte';

  let { remote, svg, info, busy, start, send, run }: {
    remote: RemoteDescription;
    svg: string;
    info: RemoteInfo;
    busy: string | null;
    start: (id: string) => void;
    send: (event: ButtonEvent, name: string) => void;
    run: (action: () => Promise<RunResult | null>) => void;
  } = $props();

  let listWanted = $state(false); // the list of activities, although one is running
  let page = $state(0);

  const functions = $derived(new Map(remote.buttons.map((b) => [b.key, b.function])));
  const fixed = $derived(new Map(remote.fixed.map((f) => [f.key, f.does])));
  const activities = $derived(remote.activities.flatMap((id) => info.activities.find((a) => a.id === id) ?? []));
  const running = $derived(info.activities.find((a) => a.id === info.current));
  const showList = $derived(listWanted || info.screen.length === 0);
  const entries = $derived(showList ? activities.map((a) => a.short_name ?? a.name)
                                    : info.screen.map((e) => e.label));
  const all = $derived(remote.screen ? pages(entries, remote.screen) : [[]]);
  const shown = $derived(Math.min(page, all.length - 1)); // the list may have become shorter

  // Another activity: its own entries, from the first page. (Not at every refresh of info.)
  const current = $derived(info.current);
  $effect(() => { void current; listWanted = false; page = 0; });

  function tap(i: number) {
    const index = shown * all[0].length + i;
    if (i >= all[shown].length || busy !== null) return;
    if (showList) {
      const id = activities[index].id;
      if (id === info.current && info.screen.length) listWanted = false;
      else start(id);
      page = 0;
    } else {
      const body = { activity: info.current, label: info.screen[index].label };
      run(() => post<RunResult>(`/api/screen/${index}`, body));
    }
  }

  function enabled(key: string): boolean {
    const name = functions.get(key);
    if (name !== undefined) return !!info.buttons[name];
    const does = fixed.get(key);
    if (does === 'off' || does === 'activities') return busy === null;
    if (does === 'page-back') return shown > 0;
    if (does === 'page-next') return shown < all.length - 1;
    const entry = remote.screen?.keys.indexOf(key) ?? -1;
    return entry >= 0 && entry < all[shown].length && busy === null;
  }

  const repeats = (key: string) => info.buttons[functions.get(key) ?? '']?.repeats ?? false;

  function title(key: string): string {
    const name = functions.get(key);
    if (name !== undefined) return info.buttons[name]?.does ?? 'does nothing in this activity';
    const entry = remote.screen?.keys.indexOf(key) ?? -1;
    if (entry >= 0) return all[shown][entry] ?? '';
    return fixed.get(key) === 'none' ? 'only works on the real remote' : '';
  }

  function onkey(event: ButtonEvent, key: string) {
    const name = functions.get(key);
    if (name !== undefined) return send(event, name);
    const does = fixed.get(key);
    if (does === 'off') start('off');
    else if (does === 'activities') { listWanted = !showList; page = 0; }
    else if (does === 'page-back') page = shown - 1;
    else if (does === 'page-next') page = shown + 1;
    else if (remote.screen) tap(remote.screen.keys.indexOf(key));
  }

  const heading = $derived(busy === 'off' ? 'Turning off…' : busy !== null ? 'Starting…'
    : showList ? 'Choose an activity' : running?.short_name ?? running?.name ?? '');
</script>

{#snippet lcd()}
  {#if remote.screen}
    <RemoteScreen screen={remote.screen} {heading} entries={all[shown]} page={shown}
                  pageCount={all.length} busy={busy !== null} {tap}
                  turn={() => (page = (shown + 1) % all.length)} />
  {/if}
{/snippet}

{#if !remote.screen}
  <ActivityChips {info} {activities} {busy} {start} />
  <ScreenEntries {info} {run} />
{/if}
<RemotePicture {remote} {svg} {enabled} {repeats} {title} send={onkey}
               children={remote.screen ? lcd : undefined} />
