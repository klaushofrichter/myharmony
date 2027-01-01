# Remotes on Screen Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** A picture of a remote in the web app that works as a remote and edits what its buttons do, with the same setup loadable onto a Harmony 550.

**Architecture:** Remotes are data folders (JSON + SVG) that the server checks and serves; one generic Svelte page shows any of them. Edits go through the existing `ConfigService`. The server exports a self-contained JSON; a loader on the Mac hands it to a separate GPL program that drives Afterglow over USB.

**Tech Stack:** Python 3.14, FastAPI, pydantic 2; Svelte 5/TypeScript, vitest, Playwright; Afterglow at a pinned commit, as a separate program.

**Spec:** `docs/superpowers/specs/2027-01-01-remote-page-design.md`

## Global Constraints

- Branch `feat/remote-page`. No push, PR or merge without the owner's word. Each part ends with a local branch `feat/remote-page-partN` at its last commit, so it can become its own pull request.
- **Nothing is sent to real AV devices** by any task. Writing to the 550 is allowed, only after a backup.
- Public repo: no LAN addresses, hostnames, MACs, USB serials, names from the owner's setup, nothing from `backup/`, no photos, no Logitech artwork, no codes from the archive (tests build their own with `codes.encode`).
- No GPL code outside `tools/afterglow-bridge/`; nothing in `server/` imports it or Afterglow.
- New setup fields are optional; `version` stays 1; existing setups load unchanged.
- Codes never appear in write results, errors, logs, the state file or MCP results. `/api/remotes/{id}/export` is the one answer that carries them.
- Never offered: `In-Start`, `In-Stop`, `ServiceMenu`, `Pair`, `UnPair`, `Reboot`.
- Short names and labels: 1 to 40 characters. Too long for a remote is a warning, never an error.
- Checks: `cd server && .venv/bin/pytest -q && .venv/bin/ruff check .`; `cd web && npm run check && npm test && npm run build && npm run test:e2e`. Run the server and web checks at the same time.

## Review Focus

1. A setup edit arrives while Customize is open (phone and Mac both editing): the save is refused, says so, and nothing typed is lost silently. (Task 8)
2. Switching from Use to Customize, or to another remote, while a volume key is held: the hold ends. (Task 6)
3. The 550 is unplugged, or a second Harmony is plugged in, between backup and write: nothing is written, or the message says what state the remote is in and how to restore. (Task 12)
4. An activity is deleted or renamed while the page shows its screen entries, and a stale tap arrives: nothing wrong is sent. (Tasks 3, 5)
5. A button sequence with one step the 550 cannot do: the 550 gets none of it and it is listed. (Task 9)

---

## Part 1: codes

### Task 1: The server accepts codes as Pronto timings

**Files:** Create `server/src/myharmony/ir/pronto.py`; Modify `server/src/myharmony/api/ir_routes.py`; Test `server/tests/test_ir_pronto.py`, `server/tests/test_ir_api.py`

**Interfaces — Produces:**
```python
def parse(text: str) -> tuple[int, list[int], list[int]]   # carrier Hz, intro, repeat (µs); ValueError
def actions(commands: list[dict]) -> tuple[dict[str, dict], dict[str, str]]
    # [{name, pronto, prontoRepeat?}] -> (usable, unusable), like flipper.parse
REFUSED = frozenset({"In-Start", "In-Stop", "ServiceMenu", "Pair", "UnPair", "Reboot"})
```
`POST /api/devices/{id}/codes` takes exactly one of `file` and `commands`; the rest is unchanged.

Conversion, tried on 2027-01-01 with the 206 commands of the owner's three devices (203 decoded, 3 raw): unit = word 2 × 0.241246 µs; the pair counts are words 3 and 4; then `split_frames((intro or repeat) + prontoRepeat's repeat part)`, `decode`, else `raw_action(frames, gaps, carrier)`, then `problem`.

- [ ] **Step 1:** Tests, with a helper that writes a `Signal` as Pronto text:
  - `test_known_code_comes_back`: `nec`, `denon`, `kaseikyo` actions → `encode` → Pronto → `actions` gives the same action.
  - `test_unknown_code_is_raw_with_its_carrier`: odd timings at 40 kHz → `protocol == "raw"`, carrier within 1 % of 40000.
  - `test_bad_entries_are_listed_by_name`: wrong word count, non-hex, `0100` header, missing `pronto`, second equal name → all in `unusable`, and no reason contains a digit group of the input.
  - `test_service_commands_are_dropped`: names in `REFUSED` are in neither result.
  - API: `test_codes_from_an_archive_record` (list without mapping, then mapping stores; the reply's text has no timings), `test_file_and_commands_together_are_refused` (422), and neither (422).
- [ ] **Step 2:** Run both files. Expected: FAIL (no module `pronto`; 422 for the unknown field).
- [ ] **Step 3:** Implement. At most 1000 commands, 8000 characters per Pronto text.
- [ ] **Step 4:** Server checks. Expected: all pass.
- [ ] **Step 5:** Commit `feat: import infrared codes given as Pronto timings`.

### Task 2: Claude finds codes in the archive

**Files:** Create `server/src/myharmony/archive.py`; Modify `server/src/myharmony/mcp_server.py`; Test `server/tests/test_archive.py`, `server/tests/test_mcp_server.py`

**Interfaces — Produces:**
```python
BASE = "https://harmonic-afterglow.github.io/harmony-ir-archive/api/v1/"
class ArchiveError(Exception)
class Archive:
    def __init__(self, client: httpx.AsyncClient)
    async def models(self, manufacturer: str, text: str) -> list[str]        # at most 30, best match first
    async def commands(self, manufacturer: str, model: str) -> list[dict]    # name, pronto, prontoRepeat?
```
MCP: `find_models(manufacturer, text)`; `import_codes(device, path?, manufacturer?, model?, mapping?, replace?)` with either `path` or `manufacturer` + `model`. Nothing but brand and model leaves the Mac, and as part of file names only: no query, no identifying header.

Archive format: `manufacturers.json` = `[{name, slug, devices}]`; `manufacturers/<slug>.json` = `[{id, model, name, type}]`; `devices/<id % 1024 as 3 hex digits>.json.gz` = `{"<id>": {codeset, ...}}`; `codesets/<first 3 of codeset>.json.gz` = `{"<codeset>": [{Name, pronto, prontoRepeat?, ...}]}`. Some codeset files nest this under `codesets`; accept both. `.gz` files may arrive already unpacked: look at the first two bytes.

- [ ] **Step 1:** Tests with `httpx.MockTransport` and made-up records: model found regardless of case and spaces; unknown brand and model name near matches; packed and unpacked answers; offline, 404 and broken JSON → `ArchiveError` in plain words. MCP: list, then import by mapping; the tool result has no timings; path and model together → error.
- [ ] **Step 2:** Run. Expected: FAIL, no module `archive`.
- [ ] **Step 3:** Implement; 20 s timeout, answers limited to 20 MB after unpacking. Update `INSTRUCTIONS`: prefer the archive for known models, offer `test_command` afterwards.
- [ ] **Step 4:** Server checks. Expected: all pass.
- [ ] **Step 5:** Commit `feat: find infrared codes by brand and model`. Create branch `feat/remote-page-part1`.

---

## Part 2: remotes on screen

### Task 3: Setup model

**Files:** Modify `server/src/myharmony/buttons.py`, `config/model.py`, `config/edit.py`, `api/edit_routes.py`, `simulate.py`, `mcp_server.py`, `engine/router.py`; Test `test_config.py`, `test_edit_api.py`, `test_edit.py`, `test_router.py`, `test_simulate.py`, `test_mcp_server.py`

**Interfaces — Produces:**
```python
# buttons.py: BUTTONS ends with "PageUp", "PageDown", "A", "B"; PageUp/PageDown join the navigation role
class ScreenEntry(_Model): label: str; steps: list[Step]
class RemoteSetup(_Model): activities: list[str] | None = None   # None = all
Activity.short_name: str | None;  Activity.screen: list[ScreenEntry] = []
Config.remotes: dict[str, RemoteSetup] = {}
# router.py
class Origin(BaseModel): source: Literal["own", "role", "global", "none"]; role: str | None = None
    steps: list[Step] = []; target: str | None = None; default: list[Step] = []
def button_origin(config: Config, activity: str, button: str) -> Origin
```
`default` is what the button would do without its own entry. `save_activity` gets `short_name` and `screen`.

- [ ] **Step 1:** Tests: an old setup dumps without surprises and loads again; label of 0 and 41 characters, unknown device/command in a screen entry, unknown or repeated activity in `remotes` → named problems; deleting an activity removes it from every `remotes` list with the note `removed from remote 'harmony-550'`; a device used only in a screen entry cannot be deleted (named as `activity 'x' screen 'Apps'`); `summarize` names changed remotes; `button_origin` for all four sources, and `own` with a role default behind it; `check` lists screen entries.
- [ ] **Step 2:** Run. Expected: FAIL on the new fields.
- [ ] **Step 3:** Implement. Whether a remote's id has a description is not checked here, so the model stays independent of the folders.
- [ ] **Step 4:** Server checks. Expected: all pass.
- [ ] **Step 5:** Commit `feat: screen entries, short names and a remote's activities in the setup`.

### Task 4: Remote descriptions and their check

**Files:** Create `server/src/myharmony/remotes/{__init__,__main__,check}.py`, `remotes/harmony-550/remote.json`, `remotes/harmony-smart-control/{remote.json,drawing.svg}`, `docs/extending/add-a-remote.md`; Test `server/tests/test_remotes.py`

**Interfaces — Produces:**
```python
class Remote(BaseModel): schema_: Literal[1] (alias "schema"); id; name; buttons: list[Key]; fixed: list[FixedKey]
    screen: Screen | None; loader: Loader | None; notes: str = ""
class Key: key, function, label;  class FixedKey: key, does, label
class Screen: columns, rows, chars: int; keys: list[str]
class Loader: kind: Literal["afterglow"]; profile: str
def load_all() -> dict[str, Remote];  def drawing(remote_id: str) -> str
def check_folder(path: Path) -> list[str]      # [] = good
```
CLI: `python -m myharmony.remotes check [folder]`, exit code 1 with one problem per line.

550 keys, drawing id → function: `stop` Stop, `replay` SkipBackward, `skip` SkipForward, `play` Play, `record` Record, `rewind` Rewind, `forward` FastForward, `pause` Pause, `guide` Guide, `info` Info, `exit` Exit, `menu` Menu, `page-up` PageUp, `page-down` PageDown, `volume-*`, `channel-*`, `up/down/left/right` Direction*, `ok` Select, `mute` Mute, `prev` Back, `0`-`9` Number*, `enter` Enter, `a` A, `b` B. Fixed: `power` off, `activities` activities, `screen-left` page-back, `screen-right` page-next; `none`: `devices`, `help`, `glow`, `sound`, `picture`, `clear`. Screen: 2 columns, 2 rows, 9 characters, keys `screen-1` to `screen-4`.

- [ ] **Step 1:** Tests: every folder in the package passes (parametrized over the folders, so a new one is included); a copied good folder with one change each gives exactly that problem: missing shape, shape without button, unknown function, function used twice, id ≠ folder name, screen without `id="screen"`, a screen key missing, `<script>`, `<image>`, `<style>`, `onclick=`, `href=`, `style=`, `url(` in an attribute, a DOCTYPE, a second root, files missing, broken JSON. The built wheel contains the JSON and SVG files (`pip wheel --no-deps` into a temporary folder, list the zip).
- [ ] **Step 2:** Run. Expected: FAIL, no module.
- [ ] **Step 3:** Implement. Allow-list, not block-list: elements `svg g path rect circle ellipse line polyline polygon text tspan title`; attributes: geometry, `fill`, `stroke*`, `opacity`, `transform`, `font-*`, `text-anchor`, `id`, `viewBox`, `xmlns`, `role`. Refuse any DOCTYPE before parsing.
- [ ] **Step 4:** Draw the Smart Control from the owner's photo in the same style, with `id="key-…"`. Render it and look at it next to the photo. Functions: all of `BUTTONS` up to `Enter` that the remote has; `Off` is the fixed key `off`.
- [ ] **Step 5:** Write the guide as a worked example: photo, drawing rules, `remote.json` table, the check, what a new function name needs. Every command in it is one a reader can run.
- [ ] **Step 6:** Server checks. Expected: all pass. Commit `feat: remotes described in files, with a check`.

### Task 5: API for remotes, screen entries and button origins

**Files:** Create `server/src/myharmony/api/remote_routes.py`; Modify `api/app.py`, `engine/executor.py`; Test `server/tests/test_remote_api.py`

**Interfaces — Produces:**
- `GET /api/remotes` → `{remotes: [{...description, activities: [ids in order], load: null}]}`
- `GET /api/remotes/{id}/drawing` → `image/svg+xml`, with `Content-Security-Policy: default-src 'none'; style-src 'unsafe-inline'`
- `PATCH /api/remotes/{id}` `{activities: [...] | null}` → `WriteResult`; 404 for an id without a description
- `GET /api/activities/{id}/buttons` → `{buttons: {name: Origin + does}, revision}`
- `GET /api/remote` also returns `screen: [{label, does}]` and, per activity, `short_name`
- `POST /api/screen/{index}` `{activity, label}` → `RunResult`; 409 if that activity is not running, or the entry at `index` has another label
- `Executor.press_screen(activity: str, index: int, label: str) -> RunResult`, which checks and runs under one lock

- [ ] **Step 1:** Tests for each line above, plus: login needed on all; a tap on an entry after the activity changed, was deleted, or its entries were reordered sends nothing (409); a screen entry with several steps and a delay runs in order; the order in `remotes.<id>.activities` is kept.
- [ ] **Step 2:** Run. Expected: FAIL with 404s.
- [ ] **Step 3:** Implement. The label in the body is an addition to the spec: the index alone could hit a moved entry.
- [ ] **Step 4:** Server checks. Expected: all pass. Commit `feat: API for remotes and screen entries`.

### Task 6: The picture as a remote

**Files:** Create `web/src/lib/picture.ts`, `web/src/components/{RemotePicture,RemoteScreen}.svelte`, `web/src/pages/SimpleRemote.svelte` (today's layout, moved); Modify `web/src/pages/Remote.svelte`, `web/src/lib/{api,hold}.ts`; Test `web/test/{picture,hold}.test.ts`, `web/e2e/picture.spec.ts`

**Interfaces — Produces:**
```ts
// picture.ts
export type Mode = 'use' | 'customize'
export function keyElements(svg: SVGElement, remote: RemoteDescription): Map<string, SVGGElement>
export function pages<T>(items: T[], screen: ScreenInfo): T[][]
export function fits(text: string, screen: ScreenInfo | null): { used: number; max: number; ok: boolean }
export const rememberedRemote: { get(): string; set(id: string): void }   // localStorage, falls back to 'simple'
```
`RemotePicture` props: `remote, svg, mode, enabled(name), repeats(name), send, onselect(key), selected`. It puts `role="button"`, `tabindex`, `aria-label` (the description's label) and `data-key` on each key.

- [ ] **Step 1:** Unit tests: `pages` with 0, 4 and 5 entries; `fits` at, below and above 9 and with no screen; a remembered remote that no longer exists → simple. `hold.test.ts`: `aria-disabled="true"` counts as disabled; Enter and Space give one `press`, key repeat gives none, and the page does not scroll.
- [ ] **Step 2:** Playwright, phone and desktop, **both** remotes: choose a remote, reload, still chosen; a click on Mute sends `avr: Mute` once; holding Vol + repeats and stops on release; keys without a function are dimmed and send nothing; the fixed `power` key turns everything off; on the 550 the screen lists activities, starts one with its silver key, shows its entries, turns pages, and `activities` returns to the list; switching to Customize or another remote during a hold ends it (log stops growing); no horizontal scrolling at 390 px.
  The e2e fixture gets one activity with five screen entries, added in `e2e/server.sh` so the server's own fixture stays as it is.
- [ ] **Step 3:** Run. Expected: FAIL, nothing to choose.
- [ ] **Step 4:** Implement. The drawing is put in with `{@html}`: it comes only from our own server and has passed the allow-list. Keys are bound with `bindButton`. Remotes without a screen show the activity chips above the picture. Each activity's "already running" comes with Task 10.
- [ ] **Step 5:** All checks. Look at screenshots of both remotes in both sizes. Commit `feat: use a picture of the remote as a remote`. Create branch `feat/remote-page-part2`.

---

## Part 3: customize

### Task 7: Change what a button does

**Files:** Create `web/src/components/{ButtonEditor,StepsEditor}.svelte`, `web/src/lib/edit.ts`; Modify `web/src/pages/Remote.svelte`, `web/src/lib/api.ts`; Test `web/test/edit.test.ts`, `web/e2e/customize.spec.ts`

**Interfaces — Produces:**
```ts
// edit.ts
export type Step = { kind: 'command'; device: string; command: string; repeat?: number }
                 | { kind: 'delay'; delay_ms: number } | { kind: 'wait_for'; [k: string]: unknown }
export function withButton(own: Record<string, Step[]>, name: string, steps: Step[] | null): Record<string, Step[]>
export function appOnly(steps: Step[], devices: DeviceInfo[]): boolean   // a step without an IR code, or wait_for
// api.ts
export const patchJson = <T>(path: string, body: unknown, revision: string) => Promise<T>   // If-Match
```
`StepsEditor` props: `steps, devices, onchange`. It keeps `wait_for` steps as they are and shows them read-only.

- [ ] **Step 1:** Unit tests: `withButton` adds, replaces, removes, leaves others alone; an empty list means "does nothing" and differs from `null`, the default.
- [ ] **Step 2:** Playwright: Customize starts with the running activity, or the first; clicking Menu shows what it does and "own", "from role navigation", "everywhere" or "nothing"; choosing device and command and saving changes it, and Use then sends it; two steps with a wait are kept in order; "Reset to default" names the default and brings it back; a global key says it applies everywhere and edits the global button; **no click in Customize sends anything** (log unchanged); History in Setup shows the change and undo works.
- [ ] **Step 3:** Run. Expected: FAIL.
- [ ] **Step 4:** Implement with the existing `PATCH /api/activities/{id}` and global-button endpoints. "app only" is shown for remotes with a loader.
- [ ] **Step 5:** All checks. Commit `feat: change a button by clicking on it`.

### Task 8: Change the screen, names and the remote's activities

**Files:** Create `web/src/components/{ScreenEditor,ActivityListEditor}.svelte`; Modify `web/src/pages/Remote.svelte`; Test `web/e2e/customize.spec.ts`

- [ ] **Step 1:** Playwright: clicking the 550's screen edits the short name and entries: add, rename, reorder, delete, steps; the counter reads `11 of 9: will be cut` and still saves; with "no activity" chosen, pick and order the remote's activities, and the picture follows; the Smart Control shows no screen editor but edits the names in the same place. **Conflict:** another client saves in between → "The setup was changed elsewhere", the typed text stays visible, "Load the new version" replaces it. Leaving with unsaved changes asks inside the page, not with a browser dialog.
- [ ] **Step 2:** Run. Expected: FAIL.
- [ ] **Step 3:** Implement. Up/down buttons for order; no dragging.
- [ ] **Step 4:** All checks; look at screenshots in both sizes. Commit `feat: edit the remote's screen and activities`. Create branch `feat/remote-page-part3`.

---

## Part 4: loading the 550

### Task 9: Export and load status

**Files:** Create `server/src/myharmony/export.py`; Modify `api/remote_routes.py`, `engine/state.py`; Test `server/tests/test_export.py`, `test_state.py`, `test_remote_api.py`

**Interfaces — Produces:**
```python
def export(config: Config, remote: Remote) -> dict
```
```
{schema: 1, remote, profile, fingerprint, parts: {"activity:<id>": hash, "device:<id>": hash, "order": hash},
 names: {"activity:<id>": name, "device:<id>": name},
 activities: [{id, label, devices: {<id>: {input}}, on_start: [steps], buttons: {<key>: [steps]}, screen: [{label, steps}]}],
 devices: [{id, name, power: {...}, inputs: {name: command}, commands: {<name>: {action, carrier, intro, repeat}}}],
 left_out: [{where, reason}]}
```
`buttons` uses the drawing's key names and holds resolved steps. Only commands in use are included. State: `StateStore.loaded: dict[str, Loaded]`, `Loaded(fingerprint: str | None, parts: dict[str, str], names: dict[str, str], at: str)`. Load status in `GET /api/remotes`: `{status: never|current|changed|unknown, at, differs: [names]}`, `null` without a loader.
`POST /api/remotes/{id}/loaded {fingerprint, parts, names}`; `fingerprint: null` records `unknown`.

- [ ] **Step 1:** Tests: role defaults appear as steps; a sequence with one step that is not infrared, has no code, or is `wait_for` → the whole button is absent and listed by activity and label; the same step in `on_start` → only it is missing, and listed; a device whose power or input command has no code is listed; global buttons and `off_steps` are always listed; the fingerprint is equal for equal content in another order, and unchanged by an edit to an activity the remote does not have; `changed` names "PS5", and a removed activity by its old name; the state file contains no timings; an old state file loads.
- [ ] **Step 2:** Run. Expected: FAIL. **Step 3:** Implement. **Step 4:** Server checks pass.
- [ ] **Step 5:** Commit `feat: export a setup for a remote, and know whether it was loaded`.

### Task 10: The server does not trust its memory after a load

**Files:** Modify `engine/planner.py`, `engine/executor.py`, `api/app.py`, `web/src/pages/Remote.svelte`; Test `test_planner.py`, `test_executor.py`, `test_api.py`, `web/e2e/picture.spec.ts`

**Interfaces — Produces:** `plan_switch(config, states, target, include_extras=True, resend=False)`; `toggle_only(config, target) -> list[str]` (device names left alone); `Executor.assume(activity) -> RunResult`; `POST /api/activities/{id}/assume`. `resend` is on when `state.loaded` is not empty.

- [ ] **Step 1:** Tests, with a remote marked as loaded: starting the activity believed to be running sends every power-on, the warm-up, every input, the other devices' power-offs and `on_start`; "Off" sends all power-offs and `off_steps`; a toggle-only device gets nothing and the result warns `LG TV was left alone: it has only a power toggle`; without a load, everything is as before. `assume` sends nothing, ends holds, sets the activity and its devices' power and input; unknown activity → 404. Page: "already running" on each activity only when a loader remote was loaded.
- [ ] **Step 2:** Run. Expected: FAIL. **Step 3:** Implement with `_build(force=True)` plus extras. **Step 4:** All checks pass.
- [ ] **Step 5:** Commit `feat: resend everything once a remote can act on its own`.

### Task 11: The Afterglow bridge

**Files:** Create `tools/afterglow-bridge/{bridge.py,README.md,LICENSE,test_bridge.py}` (GPL-3.0)

**Interfaces — Produces:** `python bridge.py <command>`, one JSON object on stdout, progress on stderr, exit 0 or 1 with `{"error": "..."}`:

| Command | Answer |
|---|---|
| `setup` | `{ready: true}`; fetches what is missing |
| `identify` | `{remotes: [{model, skin, firmware}]}` |
| `build EXPORT OUT` | `{bytes, limit}` |
| `describe FILE` | `{activities: [{label, screen: [labels], buttons: {key: [[device, command]]}}], devices: [names]}` |
| `backup OUT`, `write FILE` | `{sha256, bytes}`; `write` also `{verified}` |
| `same A B` | `{same}`, comparing the setup part of two files |

- [ ] **Step 1:** Tests, run on the Mac: a made-up export builds, and `describe` gives back its activities, labels, buttons and order; a sequence with a wait survives; a 12-character label is cut, not refused; more than 327680 bytes → error naming the size; an export with an unknown `schema` → error.
- [ ] **Step 2:** Run. Expected: FAIL.
- [ ] **Step 3:** Implement, in `~/.local/share/myharmony/afterglow/`. Afterglow: `git fetch` of commit `42db55a08f0ff6289358ca06e686da09374101ff`, then compare `git rev-parse HEAD` (the commit id is the checksum). USB library: the 0.3.2 macOS arm64 zip, SHA-256 `87694d00f6e942cc160a9a7f571b6f19587039065154aac36cce99553dc1e24f`, checked before unpacking. Afterglow needs no Python packages. Other systems than macOS on arm64: a clear "not supported yet".
  Protocol mapping: use timings for every code unless Afterglow's own protocol object is byte-for-byte the same when read back; correctness first, size second.
- [ ] **Step 4:** Tests pass. With the 550 connected: `identify`, and `backup` twice → equal files. No write yet.
- [ ] **Step 5:** Commit `feat: bridge to Afterglow as a separate GPL program`.

### Task 12: Load, restore, and the page's reminder

**Files:** Create `server/src/myharmony/loader.py`, `tools/load-remote`, `server/tests/fake_bridge.py`; Modify `server/pyproject.toml` (script `myharmony-load`, `httpx` stays in the `mcp` extra), `mcp_server.py`, `web/src/pages/Remote.svelte`; Test `server/tests/test_loader.py`, `test_mcp_server.py`, `web/e2e/picture.spec.ts`

**Interfaces — Produces:** `load(api, remote_id, bridge: list[str], backups: Path, dry_run=False, say=print) -> bool`; `restore(api, remote_id, file, bridge, backups, say=print) -> bool`. MCP `load_remote(id, dry_run=False)`, annotated like `press_button`; it returns only the printed lines. Backups: `<remote>-<UTC time>.ezhex` plus `.json` with fingerprint, parts and names, folder mode 0700.

- [ ] **Step 1:** Tests against the stand-in, whose behaviour is set per test: the normal order is export, build, describe, identify, backup, write, backup again, same, report; `--dry-run` stops after describe and never touches USB; a description that differs → stop before USB, naming the difference; no remote, two remotes, another model → nothing written; backup fails, is empty or differs on a second read → nothing written; write fails or the read-back differs → not reported, and the message names the backup and the exact restore command; server unreachable after a good write → says the remote is fine and only the status is missing; restore with a note reports its parts, without one reports `unknown`; no output contains timings.
- [ ] **Step 2:** Run. Expected: FAIL. **Step 3:** Implement; the bridge gets 15 minutes per command, and Ctrl-C during `write` says to leave the remote connected.
- [ ] **Step 4:** Page: for remotes with a loader, `Not on the 550 yet: PS5, LG TV` with the command to run and a copy button; "up to date" with the time; `unknown` in words. Playwright for all four.
- [ ] **Step 5:** All checks. Then on the Mac: load the owner's setup onto the 550, compare, restore the previous one, compare, load again. Nothing is sent to AV devices.
- [ ] **Step 6:** Commit `feat: load the setup onto a Harmony 550`. Create branch `feat/remote-page-part4`.

### Task 13: Off order (only if the owner's test shows that it helps the PS5)

**Files:** Modify `config/model.py` (`PowerSpec.off_delay_ms: int = 0`, at most 60000), `engine/planner.py`, `export.py`, `tools/afterglow-bridge/bridge.py`; Test the matching files

- [ ] **Step 1:** Tests: power-offs sorted by delay, one delay step per difference, equal delays keep the setup's order; nothing is waited for when the delayed device is already off; `order` in the export changes with it; the bridge's built file holds the wait.
- [ ] **Step 2:** FAIL, implement, all checks pass. The bridge replaces Afterglow's `device_state_records` while it runs; the download stays unchanged, and a test fails clearly if that function is missing.
- [ ] **Step 3:** Commit `feat: turn a device off later than the others`. Otherwise: remove the field from the spec and skip this task.

---

## Part 5: guides

### Task 14: Guidance for other agents

**Files:** Create `AGENTS.md`, `docs/extending/{add-a-device,add-a-driver}.md`; Modify `README.md`; Test `server/tests/test_guides.py`

- [ ] **Step 1:** Test: every relative link and every repository path in backticks in these files and `add-a-remote.md` exists; every command line that starts with `python -m myharmony` in a code block runs with exit code 0; every name in `BUTTONS` mentioned exists.
- [ ] **Step 2:** Run. Expected: FAIL, files missing. **Step 3:** Write them as the spec lists; the driver guide uses `drivers/esp_ir.py` and `tests/fake_board.py` as its example.
- [ ] **Step 4:** Try the remote guide for real: a fresh agent without this conversation adds a made-up remote in a temporary copy, using only the guide. Fix what it stumbles over.
- [ ] **Step 5:** All checks. Commit `docs: guides for adding remotes, devices and drivers`. Create branch `feat/remote-page-part5`.

---

## With the owner, afterwards

1. Enter their devices and activities through the existing tools, with codes from the archive. The setup stays out of the repository.
2. The 550's LG and Denon signals, recorded by the T-Embed, match the setup's codes.
3. The T-Embed controls LG, Denon and Apple TV, at a time the owner picks.
4. A button changed in the page works on the 550 after loading.
